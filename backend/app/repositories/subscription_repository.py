"""Layer-4 repository for auto-managed per-device monthly subscriptions (P004)."""

from datetime import date, datetime

from sqlalchemy import case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.installation import DeviceInstallation, Subscription
from app.models.stock import Device, Purchase
from app.models.truck import Truck
from app.repositories.query_utils import translate_integrity_error
from app.schemas.company_schemas import SubscriptionResponse


def create_subscription(
    session: Session,
    *,
    company_id: int,
    installation_id: int,
    starts_on: date,
) -> int:
    """Create a 1:1 monthly subscription linked to ``(company_id, installation_id)``."""
    row = Subscription(
        company_id=company_id,
        installation_id=installation_id,
        starts_on=starts_on,
        ends_on=None,
        monthly_amount=None,
        currency="EGP",
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError as exc:
        translate_integrity_error(exc)
    return row.id


def close_subscription_by_installation(
    session: Session,
    *,
    installation_id: int,
    ends_on: date,
    now: datetime,
) -> None:
    """End the active subscription for ``installation_id`` on ``ends_on``."""
    stmt = (
        update(Subscription)
        .where(
            Subscription.installation_id == installation_id,
            Subscription.ends_on.is_(None),
        )
        .values(
            ends_on=ends_on,
            updated_at=now,
        )
    )
    try:
        session.execute(stmt)
        session.flush()
    except IntegrityError as exc:
        translate_integrity_error(exc)


def list_company_subscriptions(
    session: Session,
    *,
    company_id: int,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[SubscriptionResponse], int]:
    """List read-only subscriptions for ``company_id``: active first, then newest."""
    total = int(
        session.execute(
            select(func.count(Subscription.id)).where(Subscription.company_id == company_id)
        ).scalar_one()
    )
    offset = (page - 1) * page_size
    is_ended = case((Subscription.ends_on.is_not(None), 1), else_=0)
    rows = session.execute(
        select(
            Subscription,
            DeviceInstallation.device_id,
            Device.code,
            Purchase.model,
            DeviceInstallation.truck_id,
            Truck.plate,
        )
        .join(DeviceInstallation, Subscription.installation_id == DeviceInstallation.id)
        .join(Device, DeviceInstallation.device_id == Device.id)
        .join(Purchase, Device.purchase_id == Purchase.id)
        .join(Truck, DeviceInstallation.truck_id == Truck.id)
        .where(Subscription.company_id == company_id)
        .order_by(is_ended.asc(), Subscription.starts_on.desc(), Subscription.id.desc())
        .offset(offset)
        .limit(page_size)
    ).all()

    items = [
        SubscriptionResponse(
            id=sub.id,
            company_id=sub.company_id,
            installation_id=sub.installation_id,
            device_id=device_id,
            device_code=device_code,
            device_model=device_model,
            truck_id=truck_id,
            truck_plate=truck_plate,
            starts_on=sub.starts_on,
            ends_on=sub.ends_on,
            monthly_amount=sub.monthly_amount,
            currency=sub.currency,
        )
        for sub, device_id, device_code, device_model, truck_id, truck_plate in rows
    ]
    return items, total
