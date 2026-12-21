"""Layer-4 repository for company device fault alerts (P014)."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models.auth import AdminUser
from app.models.installation import Alert, DeviceInstallation
from app.models.stock import Device
from app.models.truck import Truck
from app.repositories.query_utils import translate_integrity_error
from app.schemas.alert_schemas import AlertRecord, AlertStatusFilter


def _to_alert_record(
    alert: Alert,
    *,
    device_id: int,
    device_code: str,
    truck_id: int,
    truck_plate: str,
    acknowledged_by_name: str | None,
) -> AlertRecord:
    return AlertRecord(
        id=alert.id,
        company_id=alert.company_id,
        installation_id=alert.installation_id,
        device_id=device_id,
        device_code=device_code,
        truck_id=truck_id,
        truck_plate=truck_plate,
        fault_on=alert.fault_on,
        fault_note=alert.fault_note,
        acknowledged_by=alert.acknowledged_by,
        acknowledged_by_name=acknowledged_by_name,
        acknowledged_at=alert.acknowledged_at,
        resolved_at=alert.resolved_at,
        created_at=alert.created_at,
        updated_at=alert.updated_at,
    )


class PostgresAlertRepository:
    """PostgreSQL implementation of ``AlertRepository`` for company device alerts."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_alert(
        self,
        *,
        company_id: int,
        installation_id: int,
        fault_on: date,
        fault_note: str,
    ) -> int:
        """Create an open fault alert linked to ``(company_id, installation_id)``."""
        row = Alert(
            company_id=company_id,
            installation_id=installation_id,
            fault_on=fault_on,
            fault_note=fault_note,
        )
        self._session.add(row)
        try:
            self._session.flush()
        except IntegrityError as exc:
            translate_integrity_error(exc)
        return row.id

    def list_company_alerts(
        self,
        *,
        company_id: int,
        status: AlertStatusFilter = "open",
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[AlertRecord], int]:
        """List company fault alerts filtered by open/resolved/all, newest first."""
        filters: list[Any] = [Alert.company_id == company_id]
        if status == "open":
            filters.append(Alert.resolved_at.is_(None))
        elif status == "resolved":
            filters.append(Alert.resolved_at.is_not(None))

        total = int(
            self._session.execute(select(func.count(Alert.id)).where(*filters)).scalar_one()
        )
        offset = (page - 1) * page_size
        rows = self._session.execute(
            select(
                Alert,
                DeviceInstallation.device_id,
                Device.code,
                DeviceInstallation.truck_id,
                Truck.plate,
                AdminUser.full_name,
            )
            .join(DeviceInstallation, Alert.installation_id == DeviceInstallation.id)
            .join(Device, DeviceInstallation.device_id == Device.id)
            .join(Truck, DeviceInstallation.truck_id == Truck.id)
            .outerjoin(AdminUser, Alert.acknowledged_by == AdminUser.id)
            .where(*filters)
            .order_by(Alert.fault_on.desc(), Alert.id.desc())
            .offset(offset)
            .limit(page_size)
        ).all()

        items = [
            _to_alert_record(
                alert,
                device_id=device_id,
                device_code=device_code,
                truck_id=truck_id,
                truck_plate=truck_plate,
                acknowledged_by_name=ack_name,
            )
            for alert, device_id, device_code, truck_id, truck_plate, ack_name in rows
        ]
        return items, total

    def get_alert_by_id(self, alert_id: int) -> AlertRecord | None:
        """Lookup one enriched alert by ID."""
        row = self._session.execute(
            select(
                Alert,
                DeviceInstallation.device_id,
                Device.code,
                DeviceInstallation.truck_id,
                Truck.plate,
                AdminUser.full_name,
            )
            .join(DeviceInstallation, Alert.installation_id == DeviceInstallation.id)
            .join(Device, DeviceInstallation.device_id == Device.id)
            .join(Truck, DeviceInstallation.truck_id == Truck.id)
            .outerjoin(AdminUser, Alert.acknowledged_by == AdminUser.id)
            .where(Alert.id == alert_id)
        ).one_or_none()
        if row is None:
            return None
        alert, device_id, device_code, truck_id, truck_plate, ack_name = row
        return _to_alert_record(
            alert,
            device_id=device_id,
            device_code=device_code,
            truck_id=truck_id,
            truck_plate=truck_plate,
            acknowledged_by_name=ack_name,
        )

    def lock_alert_for_update(self, alert_id: int) -> AlertRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on an alert row before acknowledging."""
        locked = self._session.execute(
            select(Alert.id).where(Alert.id == alert_id).with_for_update()
        ).scalar_one_or_none()
        if locked is None:
            return None
        return self.get_alert_by_id(alert_id)

    def acknowledge_alert(
        self,
        *,
        alert_id: int,
        admin_id: int,
        now: datetime,
    ) -> AlertRecord:
        """Record ``acknowledged_by`` and ``acknowledged_at`` on an alert."""
        stmt = (
            update(Alert)
            .where(Alert.id == alert_id)
            .values(
                acknowledged_by=admin_id,
                acknowledged_at=now,
                updated_at=now,
            )
            .returning(Alert.id)
        )
        updated_id = self._session.execute(stmt).scalar_one_or_none()
        if updated_id is None:
            raise NotFoundError("Alert not found")
        refreshed = self.get_alert_by_id(alert_id)
        assert refreshed is not None
        return refreshed

    def resolve_open_alerts_for_device(
        self,
        *,
        device_id: int,
        now: datetime,
    ) -> int:
        """Resolve all open alerts for ``device_id`` when the device is repaired or archived."""
        installation_ids = select(DeviceInstallation.id).where(
            DeviceInstallation.device_id == device_id
        )
        stmt = (
            update(Alert)
            .where(
                Alert.installation_id.in_(installation_ids),
                Alert.resolved_at.is_(None),
            )
            .values(
                resolved_at=now,
                updated_at=now,
            )
            .returning(Alert.id)
        )
        resolved_ids = self._session.execute(stmt).scalars().all()
        return len(resolved_ids)
