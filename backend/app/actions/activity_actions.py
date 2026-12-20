"""Layer-2 strictly read-only HTTP route for the Activity log page (P013, T008)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.actions.auth_actions import require_admin
from app.core.database import get_db
from app.core.errors import ValidationFailedError
from app.schemas.activity_schemas import ActivityLogListResponse, ActivityLogQuery
from app.schemas.auth_schemas import VerifiedSession
from app.schemas.base import MAX_BIGINT
from app.services import activity_service

router = APIRouter(prefix="/api/v1/activity-log", tags=["activity-log"])


@router.get("", response_model=ActivityLogListResponse)
def list_activity_log(
    _verified: Annotated[VerifiedSession, Depends(require_admin(refresh_sliding=True))],
    db: Annotated[Session, Depends(get_db)],
    admin_id: Annotated[int | None, Query(ge=1, le=MAX_BIGINT)] = None,
    action: Annotated[str | None, Query(max_length=100)] = None,
    company_id: Annotated[int | None, Query(ge=1, le=MAX_BIGINT)] = None,
    from_param: Annotated[str | None, Query(alias="from")] = None,
    to_param: Annotated[str | None, Query(alias="to")] = None,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ActivityLogListResponse:
    """Return newest-first paginated activity log entries with complete filter dropdown options.

    Strictly read-only: no POST, PATCH, or DELETE routes exist on ``/api/v1/activity-log``.
    """
    try:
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
    except ValidationError as exc:
        sanitized = [
            {
                "loc": ["query", *err["loc"]],
                "msg": err["msg"],
                "type": err["type"],
            }
            for err in exc.errors()
        ]
        raise ValidationFailedError("Validation failed", details=sanitized) from exc

    return activity_service.list_activity_log(db, query=query)
