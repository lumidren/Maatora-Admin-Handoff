"""Layer-3 service for company device fault alerts (P014)."""

from datetime import UTC, datetime

from app.core.errors import InvalidTransitionError, NotFoundError
from app.repositories.protocols import AlertRepository, CompanyRepository, UnitOfWork
from app.schemas.activity_schemas import ActivityEntryCreate
from app.schemas.alert_schemas import AlertRecord, AlertResponse, AlertStatus, AlertStatusFilter
from app.schemas.base import PaginatedResponse
from app.services.activity_service import ActivityService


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


class AlertService:
    """Business rules for company device alerts (P014)."""

    def __init__(
        self,
        *,
        uow: UnitOfWork,
        alerts: AlertRepository,
        companies: CompanyRepository,
        activity: ActivityService,
    ) -> None:
        self._uow = uow
        self._alerts = alerts
        self._companies = companies
        self._activity = activity

    def list_company_alerts(
        self,
        *,
        company_id: int,
        status: AlertStatusFilter = "open",
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[AlertResponse]:
        """List one company's fault alerts filtered by open/resolved/all."""
        if self._companies.get_company_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        records, total = self._alerts.list_company_alerts(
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
        self,
        *,
        alert_id: int,
        admin_id: int,
        company_id: int | None = None,
    ) -> AlertResponse:
        """Acknowledge an open, unacknowledged alert under ``FOR UPDATE`` row lock."""
        try:
            current = self._alerts.lock_alert_for_update(alert_id)
            if current is None:
                raise NotFoundError("Alert not found")
            if company_id is not None and current.company_id != company_id:
                raise NotFoundError("Alert not found")

            if current.resolved_at is not None:
                raise InvalidTransitionError("Resolved alerts cannot be acknowledged")
            if current.acknowledged_at is not None:
                raise InvalidTransitionError("Alert has already been acknowledged")

            now = datetime.now(UTC)
            updated = self._alerts.acknowledge_alert(
                alert_id=alert_id,
                admin_id=admin_id,
                now=now,
            )
            self._activity.record_activity(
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
            self._uow.commit()
        except Exception:
            self._uow.rollback()
            raise
        return _to_alert_response(updated)
