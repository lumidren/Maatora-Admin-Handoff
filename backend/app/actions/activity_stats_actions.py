"""Layer-2 HTTP route for company last-7-days activity stats (P010, T014)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from app.actions.auth_actions import require_admin
from app.core.database import get_db
from app.schemas.activity_stats_schemas import ActivityStatsResponse
from app.schemas.auth_schemas import VerifiedSession
from app.services import activity_stats_service

router = APIRouter(prefix="/api/v1/companies", tags=["company-activity"])

_MAX_BIGINT = 9_223_372_036_854_775_807


@router.get("/{company_id}/activity", response_model=ActivityStatsResponse)
def get_company_activity(
    company_id: Annotated[int, Path(ge=1, le=_MAX_BIGINT)],
    _session_info: Annotated[VerifiedSession, Depends(require_admin())],
    db: Annotated[Session, Depends(get_db)],
) -> ActivityStatsResponse:
    """Return 7-day Cairo-calendar activity stats for one company (manual Refresh only)."""
    return activity_stats_service.get_company_activity_stats(db, company_id=company_id)
