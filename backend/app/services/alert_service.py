"""Layer-3 service for company device fault alerts (P014)."""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.errors import InvalidTransitionError, NotFoundError
from app.repositories import alert_repository, company_repository
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.alert_schemas import AlertRecord, AlertResponse, AlertStatus, AlertStatusFilter
from app.schemas.base import PaginatedResponse
from app.services import activity_service


def _to_alert_response(record: AlertRecord) -> AlertResponse:
    computed_status: AlertStatus = "resolved" if record.resolved_at is not None else "open"
    return AlertResponse(
        id=record.id,
        company_id=record.company_id,
        installation_id=record.installation_id,
        device_id=record.device_id,
        device_code=record.device_code,
        truck_id=record.truck_id,
        truck_plate=record.truck_plate,
        fault_on=record.fault_on,
        fault_note=record.fault_note,
        status=computed_status,
        acknowledged_by=record.acknowledged_by,
        acknowledged_by_name=record.acknowledged_by_name,
        acknowledged_at=record.acknowledged_at,
        resolved_at=record.resolved_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def list_company_alerts(
    session: Session,
    *,
    company_id: int,
    status: AlertStatusFilter = "open",
    page: int = 1,
    page_size: int = 25,
) -> PaginatedResponse[AlertResponse]:
    """List one company's fault alerts filtered by open/resolved/all."""
    if company_repository.get_company_by_id(session, company_id) is None:
        raise NotFoundError("Company not found")
    records, total = alert_repository.list_company_alerts(
        session,
        company_id=company_id,
        status=status,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse[AlertResponse](
        items=[_to_alert_response(row) for row in records],
        total=total,
        page=page,
        page_size=page_size,
    )


def acknowledge_alert(
    session: Session,
    *,
    alert_id: int,
    admin_id: int,
    company_id: int | None = None,
) -> AlertResponse:
    """Acknowledge an open, unacknowledged alert under ``FOR UPDATE`` row lock."""
    try:
        current = alert_repository.lock_alert_for_update(session, alert_id)
        if current is None:
            raise NotFoundError("Alert not found")
        if company_id is not None and current.company_id != company_id:
            raise NotFoundError("Alert not found")

        if current.resolved_at is not None:
            raise InvalidTransitionError("Resolved alerts cannot be acknowledged")
        if current.acknowledged_at is not None:
            raise InvalidTransitionError("Alert has already been acknowledged")

        now = datetime.now(UTC)
        updated = alert_repository.acknowledge_alert(
            session,
            alert_id=alert_id,
            admin_id=admin_id,
            now=now,
        )
        activity_service.record_activity(
            session,
            ActivityEntryCreate(
                action="alert.acknowledged",
                record_type="alert",
                record_id=str(updated.id),
                admin_id=admin_id,
                company_id=updated.company_id,
                details={
                    "device_id": updated.device_id,
                    "device_code": updated.device_code,
                    "truck_id": updated.truck_id,
                    "truck_plate": updated.truck_plate,
                },
            ),
            occurred_at=now,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return _to_alert_response(updated)
