"""Pydantic schemas and DTOs for company device fault alerts (P014)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base import MAX_BIGINT, BaseInputSchema

type AlertStatus = Literal["open", "resolved"]
type AlertStatusFilter = Literal["open", "resolved", "all"]


class AlertAcknowledgeRequest(BaseInputSchema):
    """Optional POST /api/v1/alerts/{alert_id}/acknowledge payload for company-tab guard."""

    company_id: int | None = Field(default=None, ge=1, le=MAX_BIGINT)


class AlertResponse(BaseModel):
    """Company Alerts tab item (P014 rules 1-6)."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    installation_id: int
    device_id: int
    device_code: str
    truck_id: int
    truck_plate: str
    fault_on: date
    fault_note: str
    status: AlertStatus
    acknowledged_by: int | None
    acknowledged_by_name: str | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AlertRecord(BaseModel):
    """Repository DTO joining ``alerts`` with installation, device, truck, and admin name."""

    model_config = ConfigDict(frozen=True)

    id: int
    company_id: int
    installation_id: int
    device_id: int
    device_code: str
    truck_id: int
    truck_plate: str
    fault_on: date
    fault_note: str
    acknowledged_by: int | None
    acknowledged_by_name: str | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
