"""Layer-2 HTTP routes for company device fault alerts (P014)."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query

from app.actions.auth_actions import require_admin
from app.actions.deps import get_services
from app.schemas.alert_schemas import AlertAcknowledgeRequest, AlertResponse, AlertStatusFilter
from app.schemas.auth_schemas import VerifiedSession
from app.schemas.base import MAX_BIGINT, PaginatedResponse
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1", tags=["alerts"])


@router.get(
    "/companies/{company_id}/alerts",
    response_model=PaginatedResponse[AlertResponse],
)
def list_company_alerts(
    company_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    status: Annotated[AlertStatusFilter, Query()] = "open",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PaginatedResponse[AlertResponse]:
    """List one company's fault alerts filtered by open, resolved, or all."""
    return services.alerts.list_company_alerts(
        company_id=company_id,
        status=status,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/alerts/{alert_id}/acknowledge",
    response_model=AlertResponse,
)
def acknowledge_alert(
    alert_id: Annotated[int, Path(ge=1, le=MAX_BIGINT)],
    session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
    payload: Annotated[AlertAcknowledgeRequest | None, Body()] = None,
) -> AlertResponse:
    """Acknowledge an open fault alert (accepts empty body or optional ``company_id``)."""
    return services.alerts.acknowledge_alert(
        alert_id=alert_id,
        admin_id=session_info.admin.id,
        company_id=payload.company_id if payload is not None else None,
    )
