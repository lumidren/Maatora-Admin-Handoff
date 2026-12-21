"""In-memory ``SubscriptionRepository``: auto-managed per-device monthly subscriptions (P004).

Mirrors ``app.repositories.postgres.subscription``, including the CHECK, UNIQUE and
FOREIGN KEY rules on ``subscriptions`` from
``alembic/versions/0007_installations_subscriptions_alerts.py`` (CHECKs in name order,
then UNIQUE, then the composite company-isolation FOREIGN KEY).
"""

import dataclasses
from collections.abc import Callable
from datetime import date, datetime

from app.core.errors import ValidationFailedError
from app.repositories.inmemory._helpers import paginate, utc_now
from app.repositories.inmemory.store import InMemoryStore, SubscriptionRow
from app.schemas.company_schemas import SubscriptionResponse

_SUBSCRIPTION_CHECKS: tuple[tuple[str, Callable[[SubscriptionRow], bool]], ...] = (
    ("subscriptions_currency_check", lambda r: r.currency == "EGP"),
    ("subscriptions_dates_in_order", lambda r: r.ends_on is None or r.ends_on >= r.starts_on),
    (
        "subscriptions_monthly_amount_check",
        lambda r: r.monthly_amount is None or r.monthly_amount >= 0,
    ),
)


def _enforce_checks(row: SubscriptionRow) -> None:
    """Raise what ``translate_integrity_error`` raises for the first failing CHECK."""
    for constraint, passes in _SUBSCRIPTION_CHECKS:
        if not passes(row):
            raise ValidationFailedError(
                "Database validation constraint failed", details={"constraint": constraint}
            )


class InMemorySubscriptionRepository:
    """In-memory implementation of ``SubscriptionRepository`` for company subscriptions."""

    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    def create_subscription(self, *, company_id: int, installation_id: int, starts_on: date) -> int:
        """Create a 1:1 monthly subscription linked to ``(company_id, installation_id)``."""
        now = utc_now()
        row = SubscriptionRow(
            id=self._store.next_id("subscriptions"),
            company_id=company_id,
            installation_id=installation_id,
            starts_on=starts_on,
            created_at=now,
            updated_at=now,
            ends_on=None,
            monthly_amount=None,
            currency="EGP",
        )
        _enforce_checks(row)
        if any(
            other.installation_id == installation_id for other in self._store.subscriptions.values()
        ):
            # ``subscriptions_installation_key`` is not in any unique map: PostgreSQL's
            # IntegrityError is re-raised untranslated (HTTP 500).
            raise ValueError(
                'duplicate key value violates unique constraint "subscriptions_installation_key"'
            )
        installation = self._store.installations.get(installation_id)
        if installation is None or installation.company_id != company_id:
            raise ValidationFailedError(
                "Referenced record does not exist or violates company isolation",
                details={"constraint": "subscriptions_installation_same_company"},
            )
        self._store.subscriptions[row.id] = row
        return row.id

    def close_subscription_by_installation(
        self, *, installation_id: int, ends_on: date, now: datetime
    ) -> None:
        """End the active subscription for ``installation_id`` on ``ends_on``."""
        closed = [
            dataclasses.replace(row, ends_on=ends_on, updated_at=now)
            for row in self._store.subscriptions.values()
            if row.installation_id == installation_id and row.ends_on is None
        ]
        # One UPDATE statement: every row passes its CHECKs or nothing changes.
        for row in closed:
            _enforce_checks(row)
        for row in closed:
            self._store.subscriptions[row.id] = row

    def list_company_subscriptions(
        self, *, company_id: int, page: int = 1, page_size: int = 25
    ) -> tuple[list[SubscriptionResponse], int]:
        """List read-only subscriptions for ``company_id``: active first, then newest."""
        subscriptions = [
            row for row in self._store.subscriptions.values() if row.company_id == company_id
        ]
        total = len(subscriptions)

        # INNER JOIN device_installations, devices, purchases, trucks.
        items: list[SubscriptionResponse] = []
        for sub in subscriptions:
            installation = self._store.installations.get(sub.installation_id)
            if installation is None:
                continue
            device = self._store.devices.get(installation.device_id)
            if device is None:
                continue
            purchase = self._store.purchases.get(device.purchase_id)
            truck = self._store.trucks.get(installation.truck_id)
            if purchase is None or truck is None:
                continue
            items.append(
                SubscriptionResponse(
                    id=sub.id,
                    company_id=sub.company_id,
                    installation_id=sub.installation_id,
                    device_id=installation.device_id,
                    device_code=device.code,
                    device_model=purchase.model,
                    truck_id=installation.truck_id,
                    truck_plate=truck.plate,
                    starts_on=sub.starts_on,
                    ends_on=sub.ends_on,
                    monthly_amount=sub.monthly_amount,
                    currency=sub.currency,
                )
            )

        # ORDER BY (ends_on IS NOT NULL) ASC, starts_on DESC, id DESC
        items.sort(key=lambda item: item.id, reverse=True)
        items.sort(key=lambda item: item.starts_on, reverse=True)
        items.sort(key=lambda item: item.ends_on is not None)
        return paginate(items, page=page, page_size=page_size), total
