"""Layer-3 service for company last-7-days activity stats (P010, T014)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.errors import NotFoundError
from app.core.settings import get_settings
from app.repositories.protocols import ActivityStatsRepository, CompanyRepository
from app.schemas.activity_stats_schemas import (
    ActivityStatsResponse,
    DailyShipmentStats,
    ShipmentStatusCounts,
)

_CAIRO_TZ = ZoneInfo("Africa/Cairo")
_WINDOW_DAYS = 7


class ActivityStatsService:
    """Business rules for a company's 7-day activity stats (P012)."""

    def __init__(
        self,
        *,
        activity_stats: ActivityStatsRepository,
        companies: CompanyRepository,
    ) -> None:
        self._activity_stats = activity_stats
        self._companies = companies

    def get_company_activity_stats(
        self,
        *,
        company_id: int,
        now: datetime | None = None,
    ) -> ActivityStatsResponse:
        """Compute the 7-day Cairo-calendar activity stats for ``company_id``."""
        if self._companies.get_company_by_id(company_id) is None:
            raise NotFoundError("Company not found")

        if now is None:
            current_utc = datetime.now(UTC)
        elif now.tzinfo is None:
            current_utc = now.replace(tzinfo=UTC)
        else:
            current_utc = now.astimezone(UTC)
        today_cairo = current_utc.astimezone(_CAIRO_TZ).date()
        window_start = today_cairo - timedelta(days=_WINDOW_DAYS - 1)
        window_end = today_cairo
        tomorrow_cairo = today_cairo + timedelta(days=1)

        window_start_utc = datetime(
            window_start.year, window_start.month, window_start.day, tzinfo=_CAIRO_TZ
        ).astimezone(UTC)
        window_end_utc = datetime(
            tomorrow_cairo.year, tomorrow_cairo.month, tomorrow_cairo.day, tzinfo=_CAIRO_TZ
        ).astimezone(UTC)
        online_since_utc = current_utc - timedelta(minutes=get_settings().device_offline_minutes)

        grouped = self._activity_stats.count_shipments_by_cairo_day_and_status(
            company_id=company_id,
            window_start_utc=window_start_utc,
            window_end_utc=window_end_utc,
        )
        readings_out_of_limits = self._activity_stats.count_readings_out_of_limits(
            company_id=company_id,
            window_start_utc=window_start_utc,
            window_end_utc=window_end_utc,
            now=current_utc,
        )
        trucks_with_data = self._activity_stats.count_trucks_with_data(
            company_id=company_id,
            window_start_utc=window_start_utc,
            window_end_utc=window_end_utc,
        )
        devices_online, devices_offline = self._activity_stats.count_devices_online_offline(
            company_id=company_id,
            online_since_utc=online_since_utc,
        )

        per_day: dict[date, dict[str, int]] = {
            window_start + timedelta(days=offset): {
                "draft": 0,
                "planned": 0,
                "in_progress": 0,
                "completed": 0,
                "cancelled": 0,
            }
            for offset in range(_WINDOW_DAYS)
        }
        totals: dict[str, int] = {
            "draft": 0,
            "planned": 0,
            "in_progress": 0,
            "completed": 0,
            "cancelled": 0,
        }
        for cairo_day, status_val, count_val in grouped:
            if cairo_day in per_day and status_val in totals:
                per_day[cairo_day][status_val] += count_val
                totals[status_val] += count_val

        daily = [
            DailyShipmentStats(
                date=day,
                draft=counts["draft"],
                planned=counts["planned"],
                in_progress=counts["in_progress"],
                completed=counts["completed"],
                cancelled=counts["cancelled"],
            )
            for day, counts in per_day.items()
        ]

        return ActivityStatsResponse(
            window_start=window_start,
            window_end=window_end,
            shipments_by_status=ShipmentStatusCounts(
                draft=totals["draft"],
                planned=totals["planned"],
                in_progress=totals["in_progress"],
                completed=totals["completed"],
                cancelled=totals["cancelled"],
            ),
            readings_out_of_limits=readings_out_of_limits,
            trucks_with_data=trucks_with_data,
            devices_online=devices_online,
            devices_offline=devices_offline,
            daily=daily,
        )
