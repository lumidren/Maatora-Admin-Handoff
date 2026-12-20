"""Pydantic response schemas for company 7-day activity stats (P010, T014)."""

from datetime import date

from pydantic import BaseModel, ConfigDict


class ShipmentStatusCounts(BaseModel):
    """Total shipments per status inside the 7-day Cairo calendar window."""

    model_config = ConfigDict(frozen=True)

    draft: int = 0
    planned: int = 0
    in_progress: int = 0
    completed: int = 0
    cancelled: int = 0


class DailyShipmentStats(BaseModel):
    """Per-day shipment counts split by status for the 7-bar chart."""

    model_config = ConfigDict(frozen=True)

    date: date
    draft: int = 0
    planned: int = 0
    in_progress: int = 0
    completed: int = 0
    cancelled: int = 0


class ActivityStatsResponse(BaseModel):
    """GET /api/v1/companies/{company_id}/activity response payload (P010)."""

    model_config = ConfigDict(frozen=True)

    window_start: date
    window_end: date
    shipments_by_status: ShipmentStatusCounts
    readings_out_of_limits: int
    trucks_with_data: int
    devices_online: int
    devices_offline: int
    daily: list[DailyShipmentStats]
