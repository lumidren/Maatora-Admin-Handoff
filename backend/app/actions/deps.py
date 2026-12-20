"""FastAPI Dependency Injection providers for ServiceContainer and admin auth."""

from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Request, Response

from app.core.database import get_session_factory
from app.core.errors import UnauthenticatedError
from app.core.settings import get_settings
from app.schemas.auth_schemas import VerifiedSession
from app.services.container import ServiceContainer, get_default_inmemory_store

AUTH_COOKIE_NAME = "maatora_access_token"


def get_container() -> Generator[ServiceContainer]:
    """Resolve the active ServiceContainer from ``REPO_BACKEND`` (inmemory | postgres)."""
    settings = get_settings()
    if settings.repo_backend == "inmemory":
        yield ServiceContainer.in_memory(get_default_inmemory_store())
        return
    session = get_session_factory()()
    try:
        yield ServiceContainer.postgres(session)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


ContainerDep = Annotated[ServiceContainer, Depends(get_container)]


def set_auth_cookie(response: Response, token: str) -> None:
    """Attach the HttpOnly SameSite=Lax JWT cookie."""
    settings = get_settings()
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
        max_age=settings.jwt_expire_minutes * 60,
    )


def clear_auth_cookie(response: Response) -> None:
    """Clear the auth cookie on logout or invalidated session."""
    settings = get_settings()
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def _extract_token(request: Request) -> str:
    cookie_token = request.cookies.get(AUTH_COOKIE_NAME)
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()
    settings = get_settings()
    if settings.allow_bearer_auth:
        auth_header = request.headers.get("authorization", "")
        parts = auth_header.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
    raise UnauthenticatedError("Authentication required")


def _verify_request(
    request: Request,
    response: Response,
    container: ServiceContainer,
    *,
    refresh: bool,
) -> VerifiedSession:
    token = _extract_token(request)
    session = container.auth.verify_session(token=token, refresh=refresh)
    request.state.admin_id = session.admin.id
    if refresh and session.refreshed_token is not None:
        set_auth_cookie(response, session.refreshed_token)
    return session


def require_admin(
    request: Request,
    response: Response,
    container: ContainerDep,
) -> VerifiedSession:
    """Authenticate an admin and issue a sliding-refresh cookie."""
    return _verify_request(request, response, container, refresh=True)


def require_admin_no_refresh(
    request: Request,
    response: Response,
    container: ContainerDep,
) -> VerifiedSession:
    """Authenticate an admin without extending idle sliding expiry (used by 30s /live polls)."""
    return _verify_request(request, response, container, refresh=False)


CurrentAdminDep = Annotated[VerifiedSession, Depends(require_admin)]
CurrentAdminNoRefreshDep = Annotated[VerifiedSession, Depends(require_admin_no_refresh)]


def validate_search_query(search: str | None) -> str | None:
    """Reject NUL bytes in search query parameters before hitting repositories."""
    if search is not None and "\x00" in search:
        from app.core.errors import ValidationFailedError

        raise ValidationFailedError("NUL bytes are not allowed in search query")
    return search
