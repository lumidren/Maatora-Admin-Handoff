"""Layer-2 HTTP route and hardened session dependency for live data tracking (P011, T005)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.actions.auth_actions import extract_raw_token, set_auth_cookie
from app.actions.deps import get_services
from app.core.errors import BadOriginError, UnauthenticatedError
from app.schemas.auth_schemas import VerifiedSession
from app.schemas.live_schemas import LiveReadingResponse
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1/shipments", tags=["live"])

_MAX_BIGINT = 9_223_372_036_854_775_807


def _single_header(request: Request, name: str) -> str:
    values = request.headers.getlist(name)
    if len(values) > 1:
        raise BadOriginError(f"Duplicate {name} header rejected")
    return values[0].strip().lower() if values else ""


def require_admin_live(
    request: Request,
    response: Response,
    services: Annotated[ServiceContainer, Depends(get_services)],
    opened: Annotated[bool, Query()] = False,
) -> VerifiedSession:
    """Verify admin session for ``GET /live`` with GET CSRF guard and no-refresh polls."""
    sec_fetch_site = _single_header(request, "sec-fetch-site")
    if sec_fetch_site and sec_fetch_site != "same-origin":
        raise BadOriginError("Cross-origin live data request blocked")

    sec_fetch_mode = _single_header(request, "sec-fetch-mode")
    if sec_fetch_mode == "navigate":
        raise BadOriginError("Direct navigation to live data endpoint is not allowed")

    raw_token, from_cookie = extract_raw_token(request)
    if raw_token is None:
        raise UnauthenticatedError()

    if from_cookie:
        requested_with = _single_header(request, "x-requested-with")
        if requested_with != "fetch":
            raise BadOriginError("Missing X-Requested-With: fetch header")

    verified = services.auth.verify_session(
        token=raw_token,
        refresh_sliding=(opened and from_cookie),
    )
    request.state.admin_id = verified.admin.id
    response.headers["Cache-Control"] = "no-store"
    if verified.refreshed_token is not None:
        set_auth_cookie(response, verified.refreshed_token)
    return verified


@router.get("/{shipment_id}/live", response_model=LiveReadingResponse)
def get_shipment_live(
    shipment_id: Annotated[int, Path(ge=1, le=_MAX_BIGINT)],
    verified: Annotated[VerifiedSession, Depends(require_admin_live)],
    services: Annotated[ServiceContainer, Depends(get_services)],
    opened: Annotated[bool, Query()] = False,
) -> LiveReadingResponse:
    """Return latest live telemetry for an In Progress shipment (30s polling, P011)."""
    return services.live.get_shipment_live_data(
        shipment_id=shipment_id,
        admin_id=verified.admin.id,
        session_jti=verified.jti,
        opened=opened,
    )
