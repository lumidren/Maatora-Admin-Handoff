"""Company device fault alerts service with constructor DI (P014)."""

from datetime import UTC, datetime

from app.core.errors import InvalidTransitionError, NotFoundError
from app.repositories.protocols import AlertRepository, CompanyRepository
from app.schemas.alert_schemas import AlertRecord, AlertResponse, AlertStatus, AlertStatusFilter
from app.schemas.base import PaginatedResponse
from app.services.activity_service import ActivityService


def _to_response(rec: AlertRecord) -> AlertResponse:
    status: AlertStatus = "resolved" if rec.resolved_at is not None else "open"
    return AlertResponse(
        id=rec.id,
        company_id=rec.company_id,
        installation_id=rec.installation_id,
        device_id=rec.device_id,
        device_code=rec.device_code,
        truck_id=rec.truck_id,
        truck_plate=rec.truck_plate,
        fault_on=rec.fault_on,
        fault_note=rec.fault_note,
        status=status,
        acknowledged_by=rec.acknowledged_by,
        acknowledged_by_name=rec.acknowledged_by_name,
        acknowledged_at=rec.acknowledged_at,
        resolved_at=rec.resolved_at,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


class AlertService:
    """Service layer for company fault alerts."""

    def __init__(
        self,
        alert_repo: AlertRepository,
        company_repo: CompanyRepository,
        activity_service: ActivityService,
    ) -> None:
        self._alert_repo = alert_repo
        self._company_repo = company_repo
        self._activity = activity_service

    def list_company_alerts(
        self,
        *,
        company_id: int,
        status: AlertStatusFilter = "open",
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[AlertResponse]:
        if self._company_repo.get_by_id(company_id) is None:
            raise NotFoundError("Company not found")
        rows, total = self._alert_repo.list_company_alerts(
            company_id=company_id,
            status=status,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse(
            items=[_to_response(r) for r in rows],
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
        existing = self._alert_repo.get_by_id(alert_id)
        if existing is None:
            raise NotFoundError("Alert not found")
        if company_id is not None and existing.company_id != company_id:
            raise NotFoundError("Alert not found")
        if existing.resolved_at is not None:
            raise InvalidTransitionError("Cannot acknowledge a resolved alert")
        now = datetime.now(UTC)
        updated = self._alert_repo.acknowledge_alert(
            alert_id=alert_id,
            admin_id=admin_id,
            now=now,
        )
        if existing.acknowledged_at is None:
            self._activity.log(
                action="alert.acknowledged",
                record_type="alert",
                record_id=updated.id,
                admin_id=admin_id,
                company_id=updated.company_id,
                details={"device_code": updated.device_code},
                occurred_at=now,
            )
        return _to_response(updated)
