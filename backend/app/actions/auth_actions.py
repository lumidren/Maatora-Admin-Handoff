"""Layer-2 HTTP routes and reusable ``require_admin`` dependency for admin authentication."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.actions.deps import get_services
from app.core.errors import UnauthenticatedError
from app.core.settings import get_settings
from app.schemas.auth_schemas import AdminProfileResponse, LoginRequest, VerifiedSession
from app.services.container import ServiceContainer

AUTH_COOKIE_NAME = "maatora_access_token"
_NON_SAME_ORIGIN_FETCH_SITES = frozenset({"cross-site", "same-site"})

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def set_auth_cookie(response: Response, token: str) -> None:
    """Attach the HttpOnly SameSite=Lax ``maatora_access_token`` cookie onto ``response``.

    ``max_age`` exceeds the 12-hour hard cap so browsers still present expired tokens,
    allowing ``auth_service.verify_session`` to return ``401 SESSION_EXPIRED`` (P002 rule 6).
    """
    settings = get_settings()
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=settings.jwt_max_session_hours * 3600 + 86_400,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def apply_verified_session_cookie(response: Response, verified: VerifiedSession) -> None:
    """Attach a refreshed sliding cookie onto a custom ``Response`` (e.g. ``FileResponse``)."""
    if verified.refreshed_token is not None:
        set_auth_cookie(response, verified.refreshed_token)


def _clear_auth_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def extract_raw_token(request: Request) -> tuple[str | None, bool]:
    """Return ``(token, from_cookie)`` from the request cookie or opt-in Bearer header."""
    cookie_token = request.cookies.get(AUTH_COOKIE_NAME)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip(), True

    if get_settings().allow_bearer_auth:
        auth_header = request.headers.get("authorization")
        if auth_header:
            parts = auth_header.strip().split(" ", 1)
            if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
                return parts[1].strip(), False
    return None, False


def require_admin(*, refresh_sliding: bool = True) -> Callable[..., VerifiedSession]:
    """Build a FastAPI dependency that verifies an active admin session.

    - Sets ``Cache-Control: no-store`` on every authenticated response.
    - Refreshes the sliding ``maatora_access_token`` cookie when ``refresh_sliding=True``
      and authenticated via cookie, except on ``GET`` requests carrying ``Sec-Fetch-Site``
      of ``cross-site`` or ``same-site``.
    """

    def _dependency(
        request: Request,
        response: Response,
        services: Annotated[ServiceContainer, Depends(get_services)],
    ) -> VerifiedSession:
        raw_token, from_cookie = extract_raw_token(request)
        if raw_token is None:
            raise UnauthenticatedError()

        should_refresh = refresh_sliding and from_cookie
        if should_refresh and request.method == "GET":
            sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
            if sec_fetch_site in _NON_SAME_ORIGIN_FETCH_SITES:
                should_refresh = False

        verified = services.auth.verify_session(
            token=raw_token,
            refresh_sliding=should_refresh,
        )
        request.state.admin_id = verified.admin.id
        response.headers["Cache-Control"] = "no-store"
        if verified.refreshed_token is not None:
            set_auth_cookie(response, verified.refreshed_token)
        return verified

    return _dependency


@router.post("/login", response_model=AdminProfileResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> AdminProfileResponse:
    """Authenticate an admin and issue an HttpOnly SameSite=Lax JWT cookie."""
    result = services.auth.login(email=payload.email, password=payload.password)
    request.state.admin_id = result.admin.id
    response.headers["Cache-Control"] = "no-store"
    set_auth_cookie(response, result.token)
    return result.admin


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=False))],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> None:
    """Revoke the current session until its 12-hour hard cap and clear the auth cookie."""
    services.auth.logout(verified=verified)
    response.headers["Cache-Control"] = "no-store"
    _clear_auth_cookie(response)


@router.get("/me", response_model=AdminProfileResponse)
def get_me(
    verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
) -> AdminProfileResponse:
    """Return the currently signed-in admin's profile."""
    return verified.admin
