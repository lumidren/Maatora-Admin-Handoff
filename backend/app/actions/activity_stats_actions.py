"""Layer-2 HTTP route for company last-7-days activity stats (P010, T014)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path

from app.actions.auth_actions import require_admin
from app.actions.deps import get_services
from app.schemas.activity_stats_schemas import ActivityStatsResponse
from app.schemas.auth_schemas import VerifiedSession
from app.services.container import ServiceContainer

router = APIRouter(prefix="/api/v1/companies", tags=["company-activity"])

_MAX_BIGINT = 9_223_372_036_854_775_807


@router.get("/{company_id}/activity", response_model=ActivityStatsResponse)
def get_company_activity(
    company_id: Annotated[int, Path(ge=1, le=_MAX_BIGINT)],
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    services: Annotated[ServiceContainer, Depends(get_services)],
) -> ActivityStatsResponse:
    """Return 7-day Cairo-calendar activity stats for one company (manual Refresh only)."""
    return services.activity_stats.get_company_activity_stats(company_id=company_id)
