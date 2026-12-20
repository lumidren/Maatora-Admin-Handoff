"""Activity log HTTP endpoints (P013, T008)."""

from fastapi import APIRouter, Query

from app.actions.deps import ContainerDep, CurrentAdminDep
from app.schemas.activity_schemas import (
    ActivityLogListResponse,
    ActivityLogQuery,
    ChainCheckResult,
)
from app.schemas.base import MAX_BIGINT

router = APIRouter(prefix="/api/v1/activity-log", tags=["activity-log"])


@router.get("", response_model=ActivityLogListResponse)
def list_activity_log(
    _current: CurrentAdminDep,
    container: ContainerDep,
    admin_id: int | None = Query(default=None, ge=1, le=MAX_BIGINT),
    action: str | None = Query(default=None, max_length=100),
    company_id: int | None = Query(default=None, ge=1, le=MAX_BIGINT),
    from_param: str | None = Query(default=None, alias="from"),
    to_param: str | None = Query(default=None, alias="to"),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=25, ge=1, le=100),
) -> ActivityLogListResponse:
    query = ActivityLogQuery.model_validate(
        {
            "admin_id": admin_id,
            "action": action,
            "company_id": company_id,
            "from": from_param,
            "to": to_param,
            "page": page,
            "page_size": page_size,
        }
    )
    return container.activity.list_activity_log(query)


@router.get("/verify", response_model=ChainCheckResult)
def verify_activity_log(
    _current: CurrentAdminDep,
    container: ContainerDep,
) -> ChainCheckResult:
    return container.activity.verify_log_chain()
