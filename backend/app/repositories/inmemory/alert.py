"""In-memory ``AlertRepository``: company device fault alerts (P014) without PostgreSQL.

Mirrors ``app.repositories.postgres.alert``: totals count the filtered ``alerts`` rows,
items INNER JOIN the installation, device and truck and LEFT JOIN the acknowledging admin,
ordered ``fault_on DESC, id DESC``.
"""

import dataclasses
from collections.abc import Callable, Sequence
from datetime import date, datetime

from app.core.errors import NotFoundError, ValidationFailedError
from app.repositories.inmemory._helpers import paginate, utc_now
from app.repositories.inmemory.store import AlertRow, InMemoryStore
from app.schemas.alert_schemas import AlertRecord, AlertStatusFilter

_ALERT_CHECKS: list[tuple[str, Callable[[AlertRow], bool]]] = sorted(
    [
        (
            "alerts_fault_note_check",
            lambda r: r.fault_note is None or 1 <= len(r.fault_note) <= 500,
        ),
        (
            "alerts_acknowledged_pair",
            lambda r: (r.acknowledged_by is None) == (r.acknowledged_at is None),
        ),
    ],
    key=lambda check: check[0],
)


def _enforce_checks[R](row: R, checks: Sequence[tuple[str, Callable[[R], bool]]]) -> None:
    """Raise what ``translate_integrity_error`` raises for the first failing CHECK (name order)."""
    for name, passes in checks:
        if not passes(row):
            raise ValidationFailedError(
                "Database validation constraint failed", details={"constraint": name}
            )


def _raise_fk_violation(constraint: str) -> None:
    raise ValidationFailedError(
        "Referenced record does not exist or violates company isolation",
        details={"constraint": constraint},
    )


class InMemoryAlertRepository:
    """In-memory implementation of ``AlertRepository`` for company device alerts."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _enriched(self, alert: AlertRow) -> AlertRecord | None:
        inst = self._store.installations.get(alert.installation_id)
        if inst is None:
            return None
        device = self._store.devices.get(inst.device_id)
        truck = self._store.trucks.get(inst.truck_id)
        if device is None or truck is None:
            return None
        admin = (
            self._store.admin_users.get(alert.acknowledged_by)
            if alert.acknowledged_by is not None
            else None
        )
        return AlertRecord(
            id=alert.id,
            company_id=alert.company_id,
            installation_id=alert.installation_id,
            device_id=inst.device_id,
            device_code=device.code,
            truck_id=inst.truck_id,
            truck_plate=truck.plate,
            fault_on=alert.fault_on,
            fault_note=alert.fault_note,
            acknowledged_by=alert.acknowledged_by,
            acknowledged_by_name=admin.full_name if admin is not None else None,
            acknowledged_at=alert.acknowledged_at,
            resolved_at=alert.resolved_at,
            created_at=alert.created_at,
            updated_at=alert.updated_at,
        )

    def _validate_insert(self, row: AlertRow) -> None:
        """CHECKs (name order), then the UNIQUE index, then FOREIGN KEYs, like PostgreSQL."""
        _enforce_checks(row, _ALERT_CHECKS)
        if any(a.installation_id == row.installation_id for a in self._store.alerts.values()):
            # No domain mapping in PostgreSQL either: the untranslated error surfaces (500).
            raise ValueError(
                'duplicate key value violates unique constraint "alerts_installation_key"'
            )
        inst = self._store.installations.get(row.installation_id)
        if inst is None or inst.company_id != row.company_id:
            _raise_fk_violation("alerts_installation_same_company")

    def create_alert(
        self,
        *,
        company_id: int,
        installation_id: int,
        fault_on: date,
        fault_note: str,
    ) -> int:
        """Create an open fault alert linked to ``(company_id, installation_id)``."""
        now = utc_now()
        row = AlertRow(
            id=self._store.next_id("alerts"),
            company_id=company_id,
            installation_id=installation_id,
            fault_on=fault_on,
            fault_note=fault_note,
            created_at=now,
            updated_at=now,
        )
        self._validate_insert(row)
        self._store.alerts[row.id] = row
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
        rows = [a for a in self._store.alerts.values() if a.company_id == company_id]
        if status == "open":
            rows = [a for a in rows if a.resolved_at is None]
        elif status == "resolved":
            rows = [a for a in rows if a.resolved_at is not None]
        total = len(rows)
        joined = [record for record in (self._enriched(a) for a in rows) if record is not None]
        joined.sort(key=lambda r: (r.fault_on, r.id), reverse=True)
        return paginate(joined, page=page, page_size=page_size), total

    def get_alert_by_id(self, alert_id: int) -> AlertRecord | None:
        """Lookup one enriched alert by ID."""
        alert = self._store.alerts.get(alert_id)
        if alert is None:
            return None
        return self._enriched(alert)

    def lock_alert_for_update(self, alert_id: int) -> AlertRecord | None:
        """Acquire ``SELECT ... FOR UPDATE`` on an alert row before acknowledging."""
        return self.get_alert_by_id(alert_id)

    def acknowledge_alert(
        self,
        *,
        alert_id: int,
        admin_id: int,
        now: datetime,
    ) -> AlertRecord:
        """Record ``acknowledged_by`` and ``acknowledged_at`` on an alert."""
        current = self._store.alerts.get(alert_id)
        if current is None:
            raise NotFoundError("Alert not found")
        if admin_id not in self._store.admin_users:
            # The PostgreSQL UPDATE is not wrapped in translate_integrity_error (500).
            raise ValueError(
                'insert or update on table "alerts" violates foreign key constraint '
                '"alerts_acknowledged_by_fkey"'
            )
        self._store.alerts[alert_id] = dataclasses.replace(
            current, acknowledged_by=admin_id, acknowledged_at=now, updated_at=now
        )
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
        installation_ids = {
            inst.id for inst in self._store.installations.values() if inst.device_id == device_id
        }
        alerts = self._store.alerts
        to_resolve = [
            alert_id
            for alert_id, alert in alerts.items()
            if alert.installation_id in installation_ids and alert.resolved_at is None
        ]
        for alert_id in to_resolve:
            alerts[alert_id] = dataclasses.replace(
                alerts[alert_id], resolved_at=now, updated_at=now
            )
        return len(to_resolve)
