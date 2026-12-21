"""In-memory ``ActivityStatsRepository``: the 7-day company activity counters in RAM.

Each method is a plain-Python translation of the SQL in
``app.repositories.postgres.activity_stats`` (same joins, NULL handling and boundaries).
"""

from collections import Counter
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.repositories.inmemory.store import InMemoryStore, InstallationRow, TelemetryReadingRow

CAIRO_TZ = ZoneInfo("Africa/Cairo")


def _in_installation(reading: TelemetryReadingRow, inst: InstallationRow) -> bool:
    """``tr.recorded_at >= di.created_at AND (di.removed_at IS NULL OR tr < di.removed_at)``."""
    if reading.recorded_at < inst.created_at:
        return False
    return inst.removed_at is None or reading.recorded_at < inst.removed_at


class InMemoryActivityStatsRepository:
    """In-memory implementation of ``ActivityStatsRepository``."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def _window_readings(
        self, window_start_utc: datetime, window_end_utc: datetime
    ) -> list[TelemetryReadingRow]:
        return [
            r
            for r in self._store.telemetry_readings.values()
            if window_start_utc <= r.recorded_at < window_end_utc
        ]

    def _company_installations(self, company_id: int) -> list[InstallationRow]:
        return [i for i in self._store.installations.values() if i.company_id == company_id]

    def count_shipments_by_cairo_day_and_status(
        self, *, company_id: int, window_start_utc: datetime, window_end_utc: datetime
    ) -> list[tuple[date, str, int]]:
        """``GROUP BY (planned_start AT TIME ZONE 'Africa/Cairo')::date, status``.

        PostgreSQL returns the groups in no fixed order; here they come sorted by day, status.
        """
        counts: Counter[tuple[date, str]] = Counter()
        for s in self._store.shipments.values():
            if s.company_id != company_id or s.planned_start is None:
                continue
            if not window_start_utc <= s.planned_start < window_end_utc:
                continue
            counts[(s.planned_start.astimezone(CAIRO_TZ).date(), s.status)] += 1
        return [(day, status, n) for (day, status), n in sorted(counts.items())]

    def count_readings_out_of_limits(
        self,
        *,
        company_id: int,
        window_start_utc: datetime,
        window_end_utc: datetime,
        now: datetime,
    ) -> int:
        """``COUNT(DISTINCT tr.id)`` of in-window readings outside a running shipment's limits."""
        installations = self._company_installations(company_id)
        shipments = [
            s
            for s in self._store.shipments.values()
            if s.company_id == company_id and s.truck_id is not None and s.actual_start is not None
        ]
        hits: set[int] = set()
        for reading in self._window_readings(window_start_utc, window_end_utc):
            for inst in installations:
                if inst.device_id != reading.device_id or not _in_installation(reading, inst):
                    continue
                for s in shipments:
                    if s.truck_id != inst.truck_id or s.actual_start is None:
                        continue
                    end = s.actual_end or s.cancelled_at or now
                    if not s.actual_start <= reading.recorded_at <= end:
                        continue
                    too_cold = s.temp_min_c is not None and reading.temperature_c < s.temp_min_c
                    too_hot = s.temp_max_c is not None and reading.temperature_c > s.temp_max_c
                    if too_cold or too_hot:
                        hits.add(reading.id)
        return len(hits)

    def count_trucks_with_data(
        self, *, company_id: int, window_start_utc: datetime, window_end_utc: datetime
    ) -> int:
        """``COUNT(DISTINCT di.truck_id)`` with >= 1 in-window reading during the installation."""
        installations = self._company_installations(company_id)
        trucks: set[int] = set()
        for reading in self._window_readings(window_start_utc, window_end_utc):
            for inst in installations:
                if inst.device_id == reading.device_id and _in_installation(reading, inst):
                    trucks.add(inst.truck_id)
        return len(trucks)

    def count_devices_online_offline(
        self, *, company_id: int, online_since_utc: datetime
    ) -> tuple[int, int]:
        """``(online, offline)`` over active installations by their latest reading since install.

        Online means the latest reading is strictly after ``online_since_utc``; no reading or an
        older one is offline.
        """
        online = offline = 0
        for inst in self._company_installations(company_id):
            if inst.removed_on is not None:
                continue
            latest = max(
                (
                    r.recorded_at
                    for r in self._store.telemetry_readings.values()
                    if r.device_id == inst.device_id and r.recorded_at >= inst.created_at
                ),
                default=None,
            )
            if latest is not None and latest > online_since_utc:
                online += 1
            else:
                offline += 1
        return online, offline
