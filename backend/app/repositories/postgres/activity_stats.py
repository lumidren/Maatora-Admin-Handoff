"""Layer-4 read-only repository for company 7-day activity stats (P010, T014)."""

from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session


class PostgresActivityStatsRepository:
    """PostgreSQL implementation of ``ActivityStatsRepository`` for the 7-day company activity
    counters."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def count_shipments_by_cairo_day_and_status(
        self,
        *,
        company_id: int,
        window_start_utc: datetime,
        window_end_utc: datetime,
    ) -> list[tuple[date, str, int]]:
        """Count a company's shipments with ``planned_start`` in the 7-day Cairo window."""
        rows = self._session.execute(
            text(
                """
                SELECT
                  (planned_start AT TIME ZONE 'Africa/Cairo')::date AS cairo_day,
                  status,
                  COUNT(*)::int AS cnt
                FROM shipments
                WHERE company_id = :company_id
                  AND planned_start IS NOT NULL
                  AND planned_start >= :window_start_utc
                  AND planned_start < :window_end_utc
                GROUP BY 1, 2
                """
            ),
            {
                "company_id": company_id,
                "window_start_utc": window_start_utc,
                "window_end_utc": window_end_utc,
            },
        ).all()
        return [(row[0], str(row[1]), int(row[2])) for row in rows]

    def count_readings_out_of_limits(
        self,
        *,
        company_id: int,
        window_start_utc: datetime,
        window_end_utc: datetime,
        now: datetime,
    ) -> int:
        """Count in-window telemetry readings outside the truck's active shipment temperature
        limits."""
        result = self._session.execute(
            text(
                """
                SELECT COUNT(DISTINCT tr.id)::int
                FROM telemetry_readings tr
                JOIN device_installations di
                  ON di.device_id = tr.device_id
                 AND di.company_id = :company_id
                 AND tr.recorded_at >= di.created_at
                 AND (di.removed_at IS NULL OR tr.recorded_at < di.removed_at)
                JOIN shipments s
                  ON s.company_id = :company_id
                 AND s.truck_id = di.truck_id
                 AND s.actual_start IS NOT NULL
                 AND tr.recorded_at >= s.actual_start
                 AND tr.recorded_at <= COALESCE(s.actual_end, s.cancelled_at, :now)
                WHERE tr.recorded_at >= :window_start_utc
                  AND tr.recorded_at < :window_end_utc
                  AND (tr.temperature_c < s.temp_min_c OR tr.temperature_c > s.temp_max_c)
                """
            ),
            {
                "company_id": company_id,
                "window_start_utc": window_start_utc,
                "window_end_utc": window_end_utc,
                "now": now,
            },
        ).scalar_one()
        return int(result)

    def count_trucks_with_data(
        self,
        *,
        company_id: int,
        window_start_utc: datetime,
        window_end_utc: datetime,
    ) -> int:
        """Count distinct company trucks with >= 1 reading during their installation interval."""
        result = self._session.execute(
            text(
                """
                SELECT COUNT(DISTINCT di.truck_id)::int
                FROM telemetry_readings tr
                JOIN device_installations di
                  ON di.device_id = tr.device_id
                 AND di.company_id = :company_id
                 AND tr.recorded_at >= di.created_at
                 AND (di.removed_at IS NULL OR tr.recorded_at < di.removed_at)
                WHERE tr.recorded_at >= :window_start_utc
                  AND tr.recorded_at < :window_end_utc
                """
            ),
            {
                "company_id": company_id,
                "window_start_utc": window_start_utc,
                "window_end_utc": window_end_utc,
            },
        ).scalar_one()
        return int(result)

    def count_devices_online_offline(
        self,
        *,
        company_id: int,
        online_since_utc: datetime,
    ) -> tuple[int, int]:
        """Return ``(online_count, offline_count)`` for the company's currently installed
        devices."""
        row = self._session.execute(
            text(
                """
                SELECT
                  COALESCE(
                    SUM(CASE WHEN latest.last_recorded_at > :online_since_utc THEN 1 ELSE 0 END),
                    0
                  )::int AS online_cnt,
                  COALESCE(
                    SUM(
                      CASE
                        WHEN latest.last_recorded_at IS NULL
                          OR latest.last_recorded_at <= :online_since_utc
                        THEN 1 ELSE 0
                      END
                    ),
                    0
                  )::int AS offline_cnt
                FROM device_installations di
                LEFT JOIN LATERAL (
                  SELECT tr.recorded_at AS last_recorded_at
                  FROM telemetry_readings tr
                  WHERE tr.device_id = di.device_id
                    AND tr.recorded_at >= di.created_at
                  ORDER BY tr.recorded_at DESC, tr.id DESC
                  LIMIT 1
                ) latest ON TRUE
                WHERE di.company_id = :company_id
                  AND di.removed_on IS NULL
                """
            ),
            {
                "company_id": company_id,
                "online_since_utc": online_since_utc,
            },
        ).one()
        return int(row[0]), int(row[1])
