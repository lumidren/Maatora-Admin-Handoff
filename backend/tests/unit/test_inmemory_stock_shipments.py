"""Unit tests for the in-memory stock, installation, alert and shipment repositories.

No PostgreSQL: every test builds its own ``InMemoryStore`` and inserts prerequisite rows
(admins, companies, trucks, drivers, stored files) straight into the store tables.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.core.errors import (
    AlreadyBookedError,
    AlreadyExistsError,
    DeviceInstalledError,
    EditConflictError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.inmemory.alert import InMemoryAlertRepository
from app.repositories.inmemory.installation import InMemoryInstallationRepository
from app.repositories.inmemory.shipment import InMemoryShipmentRepository
from app.repositories.inmemory.stock import InMemoryStockRepository
from app.repositories.inmemory.store import (
    AdminUserRow,
    CompanyRow,
    DriverRow,
    InMemoryStore,
    InMemoryUnitOfWork,
    StoredFileRow,
    TruckRow,
)
from app.repositories.protocols import (
    AlertRepository,
    InstallationRepository,
    ShipmentRepository,
    StockRepository,
)
from app.schemas.installation_schemas import InstallationRecord
from app.schemas.stock_schemas import PurchaseRecord

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


# -- fixtures and row builders ---------------------------------------------------------


@pytest.fixture
def store() -> InMemoryStore:
    return InMemoryStore()


@pytest.fixture
def stock(store: InMemoryStore) -> InMemoryStockRepository:
    return InMemoryStockRepository(store)


@pytest.fixture
def installs(store: InMemoryStore) -> InMemoryInstallationRepository:
    return InMemoryInstallationRepository(store)


@pytest.fixture
def alerts(store: InMemoryStore) -> InMemoryAlertRepository:
    return InMemoryAlertRepository(store)


@pytest.fixture
def shipments(store: InMemoryStore) -> InMemoryShipmentRepository:
    return InMemoryShipmentRepository(store)


def add_admin(store: InMemoryStore, name: str = "Omar Admin") -> int:
    admin_id = store.next_id("admin_users")
    store.admin_users[admin_id] = AdminUserRow(
        id=admin_id,
        full_name=name,
        email=f"admin{admin_id}@example.com",
        password_hash="x",
        created_at=T0,
        updated_at=T0,
    )
    return admin_id


def add_company(store: InMemoryStore, name: str, *, is_active: bool = True) -> int:
    company_id = store.next_id("companies")
    store.companies[company_id] = CompanyRow(
        id=company_id,
        name=name,
        contract_signed_on=date(2026, 1, 1),
        contract_starts_on=date(2026, 1, 1),
        contact_name="Contact",
        contact_phone="+201000000000",
        contact_email="c@example.com",
        contact_address="Cairo",
        created_at=T0,
        updated_at=T0,
        is_active=is_active,
    )
    return company_id


def add_truck(store: InMemoryStore, company_id: int, plate: str) -> int:
    truck_id = store.next_id("trucks")
    store.trucks[truck_id] = TruckRow(
        id=truck_id,
        company_id=company_id,
        plate=plate,
        model=None,
        note=None,
        created_at=T0,
        updated_at=T0,
    )
    return truck_id


def add_driver(store: InMemoryStore, company_id: int, full_name: str) -> int:
    driver_id = store.next_id("drivers")
    store.drivers[driver_id] = DriverRow(
        id=driver_id,
        company_id=company_id,
        full_name=full_name,
        phone="+201111111111",
        created_at=T0,
        updated_at=T0,
    )
    return driver_id


def add_stored_file(store: InMemoryStore, uploaded_by: int) -> UUID:
    file_id = uuid4()
    store.stored_files[file_id] = StoredFileRow(
        id=file_id,
        original_name="receipt.pdf",
        content_type="application/pdf",
        size_bytes=1234,
        uploaded_by=uploaded_by,
        uploaded_at=T0,
    )
    return file_id


def make_purchase(
    stock: InMemoryStockRepository,
    *,
    purchased_on: date = date(2026, 11, 1),
    model: str = "TempTrack T1",
    quantity: int = 5,
    supplier: str | None = "Acme",
    receipt_file_id: UUID | None = None,
) -> PurchaseRecord:
    return stock.create_purchase(
        purchased_on=purchased_on,
        model=model,
        quantity=quantity,
        bought_by="Mona",
        received_by="Karim",
        supplier=supplier,
        total_cost=Decimal("100.00"),
        receipt_file_id=receipt_file_id,
        receipt_original_name="receipt.pdf" if receipt_file_id else None,
        receipt_size_bytes=1234 if receipt_file_id else None,
    )


def install(
    installs: InMemoryInstallationRepository,
    *,
    company_id: int,
    truck_id: int,
    device_id: int,
    installed_on: date = date(2026, 11, 10),
) -> InstallationRecord:
    return installs.create_installation(
        company_id=company_id,
        truck_id=truck_id,
        device_id=device_id,
        installer_name="Installer",
        installer_phone="+201234567890",
        installed_on=installed_on,
    )


# -- contracts --------------------------------------------------------------------------


def test_repositories_satisfy_their_protocols(store: InMemoryStore) -> None:
    assert isinstance(InMemoryStockRepository(store), StockRepository)
    assert isinstance(InMemoryInstallationRepository(store), InstallationRepository)
    assert isinstance(InMemoryAlertRepository(store), AlertRepository)
    assert isinstance(InMemoryShipmentRepository(store), ShipmentRepository)


# -- purchases --------------------------------------------------------------------------


def test_create_and_get_purchase(stock: InMemoryStockRepository) -> None:
    created = make_purchase(stock)
    assert created.id == 1
    assert created.version == 1
    assert created.currency == "EGP"
    assert created.registered_count == 0
    fetched = stock.get_purchase_by_id(created.id)
    assert fetched == created
    assert stock.lock_purchase_for_update(created.id) == created
    assert stock.get_purchase_by_id(999) is None
    assert stock.lock_purchase_for_update(999) is None


def test_list_purchases_orders_newest_first_and_paginates(stock: InMemoryStockRepository) -> None:
    a = make_purchase(stock, purchased_on=date(2026, 10, 1))
    b = make_purchase(stock, purchased_on=date(2026, 11, 1))
    c = make_purchase(stock, purchased_on=date(2026, 11, 1))
    items, total = stock.list_purchases()
    assert total == 3
    assert [p.id for p in items] == [c.id, b.id, a.id]
    page2, total2 = stock.list_purchases(page=2, page_size=2)
    assert total2 == 3
    assert [p.id for p in page2] == [a.id]


def test_list_purchases_search_is_case_insensitive_and_literal(
    stock: InMemoryStockRepository,
) -> None:
    make_purchase(stock, model="TempTrack T1", supplier="Acme")
    make_purchase(stock, model="ColdBox 100%", supplier=None)
    items, total = stock.list_purchases(search="  acme ")
    assert total == 1
    assert items[0].supplier == "Acme"
    items, total = stock.list_purchases(search="100%")
    assert total == 1
    assert items[0].model == "ColdBox 100%"
    # A literal % matches nothing else (no wildcard semantics).
    assert stock.list_purchases(search="%")[1] == 1
    assert stock.list_purchases(search="   ")[1] == 2


def test_purchase_receipt_metadata_and_duplicate_receipt(store: InMemoryStore) -> None:
    stock = InMemoryStockRepository(store)
    admin_id = add_admin(store)
    file_id = add_stored_file(store, admin_id)
    purchase = make_purchase(stock, receipt_file_id=file_id)
    assert purchase.receipt_original_name == "receipt.pdf"
    receipt = stock.get_purchase_receipt_file(purchase.id)
    assert receipt is not None and receipt.id == file_id
    listed, _ = stock.list_purchases()
    assert listed[0].receipt_size_bytes == 1234
    assert stock.get_purchase_receipt_file(make_purchase(stock).id) is None
    with pytest.raises(ValueError, match="duplicate key"):
        make_purchase(stock, receipt_file_id=file_id)
    with pytest.raises(ValidationFailedError) as fk:
        make_purchase(stock, receipt_file_id=uuid4())
    assert fk.value.details == {"constraint": "purchases_receipt_file_id_fkey"}


def test_update_purchase_with_version(stock: InMemoryStockRepository) -> None:
    purchase = make_purchase(stock)
    now = T0 + timedelta(days=1)
    updated = stock.update_purchase_with_version(
        purchase_id=purchase.id, expected_version=1, updates={"quantity": 9}, now=now
    )
    assert updated.quantity == 9
    assert updated.version == 2
    assert updated.updated_at == now
    with pytest.raises(EditConflictError):
        stock.update_purchase_with_version(
            purchase_id=purchase.id, expected_version=1, updates={"quantity": 3}, now=now
        )
    with pytest.raises(NotFoundError, match="Purchase not found"):
        stock.update_purchase_with_version(
            purchase_id=404, expected_version=1, updates={"quantity": 3}, now=now
        )
    with pytest.raises(ValidationFailedError) as exc:
        stock.update_purchase_with_version(
            purchase_id=purchase.id, expected_version=2, updates={"quantity": 0}, now=now
        )
    assert exc.value.details == {"constraint": "purchases_quantity_check"}
    # The failed UPDATE changed nothing.
    after = stock.get_purchase_by_id(purchase.id)
    assert after is not None and after.quantity == 9 and after.version == 2


# -- devices ----------------------------------------------------------------------------


def test_create_device_and_unique_code_and_serial(stock: InMemoryStockRepository) -> None:
    purchase = make_purchase(stock)
    device = stock.create_device(purchase_id=purchase.id, code="D-1", serial_number="SN-1")
    assert device.status == "in_stock"
    assert device.model == "TempTrack T1"
    assert device.company_id is None
    assert stock.count_registered_devices(purchase.id) == 1
    refreshed = stock.get_purchase_by_id(purchase.id)
    assert refreshed is not None and refreshed.registered_count == 1

    with pytest.raises(AlreadyExistsError) as dup_code:
        stock.create_device(purchase_id=purchase.id, code="D-1", serial_number="SN-2")
    assert dup_code.value.message == "A device with this Device ID already exists"
    assert dup_code.value.details == {"field": "code"}
    with pytest.raises(AlreadyExistsError) as dup_serial:
        stock.create_device(purchase_id=purchase.id, code="D-2", serial_number="SN-1")
    assert dup_serial.value.details == {"field": "serial_number"}
    with pytest.raises(ValidationFailedError) as fk:
        stock.create_device(purchase_id=999, code="D-3", serial_number="SN-3")
    assert fk.value.details == {"constraint": "devices_purchase_id_fkey"}
    assert stock.count_registered_devices(purchase.id) == 1


def test_list_devices_filters_search_order_and_enrichment(store: InMemoryStore) -> None:
    stock = InMemoryStockRepository(store)
    installs = InMemoryInstallationRepository(store)
    admin_id = add_admin(store)
    company_id = add_company(store, "Nile Foods")
    truck_id = add_truck(store, company_id, "ابت1234")
    purchase = make_purchase(stock, model="TempTrack T1")
    other = make_purchase(stock, model="ColdBox")
    d_b = stock.create_device(purchase_id=purchase.id, code="B-2", serial_number="S2")
    d_a = stock.create_device(purchase_id=purchase.id, code="A-1", serial_number="S1")
    d_c = stock.create_device(purchase_id=other.id, code="C-3", serial_number="S3")
    install(installs, company_id=company_id, truck_id=truck_id, device_id=d_b.id)
    stock.update_device_status(
        device_id=d_b.id,
        status="installed",
        fault_on=None,
        fault_note=None,
        archived_at=None,
        archived_by=None,
        now=T0,
    )
    stock.update_device_status(
        device_id=d_c.id,
        status="archived",
        fault_on=None,
        fault_note=None,
        archived_at=T0,
        archived_by=admin_id,
        now=T0,
    )

    items, total = stock.list_devices()
    assert total == 2
    assert [d.code for d in items] == ["A-1", "B-2"]
    installed = items[1]
    assert installed.company_name == "Nile Foods"
    assert installed.truck_plate == "ابت1234"
    assert installed.truck_id == truck_id

    assert stock.list_devices(show_archived=True)[1] == 3
    archived, _ = stock.list_devices(status="archived")
    assert [d.id for d in archived] == [d_c.id]
    by_model, total = stock.list_devices(search="temptrack")
    assert total == 2 and {d.id for d in by_model} == {d_a.id, d_b.id}
    assert stock.list_devices(search="coldbox", show_archived=True)[1] == 1
    page, total = stock.list_devices(page=2, page_size=1)
    assert total == 2 and [d.id for d in page] == [d_b.id]

    locked = stock.lock_device_for_update(d_b.id)
    assert locked is not None and locked.company_id is None  # no installation join
    enriched = stock.get_device_by_id(d_b.id)
    assert enriched is not None and enriched.company_id == company_id
    assert stock.get_device_by_id(999) is None
    assert stock.lock_device_for_update(999) is None


def test_update_device_with_version_and_status(stock: InMemoryStockRepository) -> None:
    purchase = make_purchase(stock)
    device = stock.create_device(purchase_id=purchase.id, code="D-1", serial_number="SN-1")
    stock.create_device(purchase_id=purchase.id, code="D-2", serial_number="SN-2")
    now = T0 + timedelta(hours=1)
    updated = stock.update_device_with_version(
        device_id=device.id, expected_version=1, updates={"code": "D-9"}, now=now
    )
    assert (updated.code, updated.version, updated.updated_at) == ("D-9", 2, now)
    with pytest.raises(EditConflictError):
        stock.update_device_with_version(
            device_id=device.id, expected_version=1, updates={"code": "D-8"}, now=now
        )
    with pytest.raises(NotFoundError, match="Device not found"):
        stock.update_device_with_version(
            device_id=999, expected_version=1, updates={"code": "D-8"}, now=now
        )
    with pytest.raises(AlreadyExistsError):
        stock.update_device_with_version(
            device_id=device.id, expected_version=2, updates={"code": "D-2"}, now=now
        )

    faulted = stock.update_device_status(
        device_id=device.id,
        status="fault",
        fault_on=date(2026, 11, 20),
        fault_note="Sensor dead",
        archived_at=None,
        archived_by=None,
        now=now,
    )
    assert faulted.status == "fault" and faulted.version == 3
    assert stock.get_earliest_device_fault_on(purchase.id) == date(2026, 11, 20)
    with pytest.raises(ValidationFailedError) as exc:
        stock.update_device_status(
            device_id=device.id,
            status="fault",
            fault_on=None,
            fault_note=None,
            archived_at=None,
            archived_by=None,
            now=now,
        )
    assert exc.value.details == {"constraint": "devices_fault_fields"}
    with pytest.raises(NotFoundError):
        stock.update_device_status(
            device_id=999,
            status="in_stock",
            fault_on=None,
            fault_note=None,
            archived_at=None,
            archived_by=None,
            now=now,
        )


# -- installations ----------------------------------------------------------------------


def test_installation_lifecycle_and_partial_unique_indexes(store: InMemoryStore) -> None:
    stock = InMemoryStockRepository(store)
    installs = InMemoryInstallationRepository(store)
    company_id = add_company(store, "Nile Foods")
    other_company = add_company(store, "Delta Dairy")
    truck_1 = add_truck(store, company_id, "ابت1")
    truck_2 = add_truck(store, company_id, "ابت2")
    foreign_truck = add_truck(store, other_company, "ابت3")
    purchase = make_purchase(stock)
    dev_1 = stock.create_device(purchase_id=purchase.id, code="D-1", serial_number="S1")
    dev_2 = stock.create_device(purchase_id=purchase.id, code="D-2", serial_number="S2")

    inst = install(installs, company_id=company_id, truck_id=truck_1, device_id=dev_1.id)
    assert inst.removed_on is None
    assert installs.get_active_by_device(dev_1.id) == inst
    assert installs.lock_active_by_device(dev_1.id) == inst
    assert installs.get_active_by_truck(truck_1) == inst
    assert stock.get_earliest_installed_on_for_purchase(purchase.id) == date(2026, 11, 10)

    with pytest.raises(DeviceInstalledError, match="This device is already installed in a truck"):
        install(installs, company_id=company_id, truck_id=truck_2, device_id=dev_1.id)
    with pytest.raises(DeviceInstalledError, match="This truck already has an installed device"):
        install(installs, company_id=company_id, truck_id=truck_1, device_id=dev_2.id)
    with pytest.raises(ValidationFailedError) as fk:
        install(installs, company_id=company_id, truck_id=foreign_truck, device_id=dev_2.id)
    assert fk.value.details == {"constraint": "device_installations_truck_same_company"}
    with pytest.raises(ValidationFailedError) as chk:
        installs.create_installation(
            company_id=company_id,
            truck_id=truck_2,
            device_id=dev_2.id,
            installer_name="Installer",
            installer_phone="0123",
            installed_on=date(2026, 11, 10),
        )
    assert chk.value.details == {"constraint": "device_installations_installer_phone_check"}

    with pytest.raises(ValidationFailedError) as order:
        installs.close_installation(
            installation_id=inst.id,
            end_reason="removed",
            removed_on=date(2026, 11, 1),
            removed_by_name="Tech",
            removed_by_phone="+201234567890",
            now=T0,
        )
    assert order.value.details == {"constraint": "device_installations_dates_in_order"}

    closed = installs.close_installation(
        installation_id=inst.id,
        end_reason="removed",
        removed_on=date(2026, 11, 15),
        removed_by_name="Tech",
        removed_by_phone="+201234567890",
        now=T0,
    )
    assert closed.end_reason == "removed"
    assert closed.removed_at == T0 and closed.updated_at == T0
    assert installs.get_active_by_device(dev_1.id) is None
    assert installs.get_active_by_truck(truck_1) is None
    assert installs.get_latest_removed_on(dev_1.id) == date(2026, 11, 15)
    assert installs.get_latest_removed_on(dev_2.id) is None
    with pytest.raises(NotFoundError, match="Active device installation not found"):
        installs.close_installation(
            installation_id=inst.id,
            end_reason="removed",
            removed_on=date(2026, 11, 16),
            removed_by_name="Tech",
            removed_by_phone="+201234567890",
            now=T0,
        )
    # The truck and device are free again.
    install(installs, company_id=company_id, truck_id=truck_1, device_id=dev_2.id)


def test_list_company_installations_active_first(store: InMemoryStore) -> None:
    stock = InMemoryStockRepository(store)
    installs = InMemoryInstallationRepository(store)
    company_id = add_company(store, "Nile Foods")
    other_company = add_company(store, "Delta Dairy")
    truck = add_truck(store, company_id, "ابت1")
    other_truck = add_truck(store, other_company, "ابت2")
    purchase = make_purchase(stock)
    dev_1 = stock.create_device(purchase_id=purchase.id, code="D-1", serial_number="S1")
    dev_2 = stock.create_device(purchase_id=purchase.id, code="D-2", serial_number="S2")
    dev_3 = stock.create_device(purchase_id=purchase.id, code="D-3", serial_number="S3")

    old = install(
        installs,
        company_id=company_id,
        truck_id=truck,
        device_id=dev_1.id,
        installed_on=date(2026, 11, 1),
    )
    installs.close_installation(
        installation_id=old.id,
        end_reason="fault",
        removed_on=date(2026, 11, 5),
        removed_by_name="Tech",
        removed_by_phone="+201234567890",
        now=T0,
    )
    newer_closed = install(
        installs,
        company_id=company_id,
        truck_id=truck,
        device_id=dev_2.id,
        installed_on=date(2026, 11, 6),
    )
    installs.close_installation(
        installation_id=newer_closed.id,
        end_reason="removed",
        removed_on=date(2026, 11, 7),
        removed_by_name="Tech",
        removed_by_phone="+201234567890",
        now=T0,
    )
    active = install(
        installs,
        company_id=company_id,
        truck_id=truck,
        device_id=dev_3.id,
        installed_on=date(2026, 10, 1),
    )
    install(installs, company_id=other_company, truck_id=other_truck, device_id=dev_1.id)

    items, total = installs.list_company_installations(company_id=company_id)
    assert total == 3
    assert [i.id for i in items] == [active.id, newer_closed.id, old.id]
    assert items[0].truck_plate == "ابت1"
    assert items[0].device_code == "D-3"
    assert items[0].device_model == "TempTrack T1"
    page, total = installs.list_company_installations(company_id=company_id, page=2, page_size=2)
    assert total == 3 and [i.id for i in page] == [old.id]
    enriched = installs.get_company_installation_by_id(installation_id=old.id)
    assert enriched is not None and enriched.end_reason == "fault"
    assert installs.get_company_installation_by_id(installation_id=999) is None


# -- alerts -----------------------------------------------------------------------------


def _alert_setup(store: InMemoryStore) -> tuple[int, int, int, int]:
    """Return ``(company_id, device_id, installation_id, admin_id)``."""
    stock = InMemoryStockRepository(store)
    installs = InMemoryInstallationRepository(store)
    admin_id = add_admin(store, "Sara Admin")
    company_id = add_company(store, "Nile Foods")
    truck = add_truck(store, company_id, "ابت1")
    purchase = make_purchase(stock)
    device = stock.create_device(purchase_id=purchase.id, code="D-1", serial_number="S1")
    inst = install(installs, company_id=company_id, truck_id=truck, device_id=device.id)
    return company_id, device.id, inst.id, admin_id


def test_alert_create_list_acknowledge_resolve(store: InMemoryStore) -> None:
    alerts = InMemoryAlertRepository(store)
    installs = InMemoryInstallationRepository(store)
    company_id, device_id, inst_id, admin_id = _alert_setup(store)

    alert_id = alerts.create_alert(
        company_id=company_id, installation_id=inst_id, fault_on=date(2026, 11, 20), fault_note="X"
    )
    record = alerts.get_alert_by_id(alert_id)
    assert record is not None
    assert (record.device_code, record.truck_plate, record.device_id) == ("D-1", "ابت1", device_id)
    assert record.acknowledged_by is None and record.resolved_at is None
    assert alerts.lock_alert_for_update(alert_id) == record
    assert alerts.lock_alert_for_update(999) is None

    with pytest.raises(ValueError, match="duplicate key"):
        alerts.create_alert(
            company_id=company_id,
            installation_id=inst_id,
            fault_on=date(2026, 11, 21),
            fault_note="dup",
        )
    with pytest.raises(ValidationFailedError) as fk:
        alerts.create_alert(
            company_id=company_id + 1,
            installation_id=inst_id + 1,
            fault_on=date(2026, 11, 21),
            fault_note="nope",
        )
    assert fk.value.details == {"constraint": "alerts_installation_same_company"}

    now = T0 + timedelta(days=3)
    acked = alerts.acknowledge_alert(alert_id=alert_id, admin_id=admin_id, now=now)
    assert acked.acknowledged_by == admin_id
    assert acked.acknowledged_by_name == "Sara Admin"
    assert acked.acknowledged_at == now and acked.updated_at == now
    with pytest.raises(NotFoundError, match="Alert not found"):
        alerts.acknowledge_alert(alert_id=999, admin_id=admin_id, now=now)

    assert [a.id for a in alerts.list_company_alerts(company_id=company_id)[0]] == [alert_id]
    assert alerts.list_company_alerts(company_id=company_id, status="resolved") == ([], 0)

    # A second, newer alert on a later installation of the same device.
    installs.close_installation(
        installation_id=inst_id,
        end_reason="fault",
        removed_on=date(2026, 11, 20),
        removed_by_name="Tech",
        removed_by_phone="+201234567890",
        now=now,
    )
    truck_id = store.installations[inst_id].truck_id
    inst_2 = install(
        installs,
        company_id=company_id,
        truck_id=truck_id,
        device_id=device_id,
        installed_on=date(2026, 11, 22),
    )
    alert_2 = alerts.create_alert(
        company_id=company_id,
        installation_id=inst_2.id,
        fault_on=date(2026, 11, 25),
        fault_note="Y",
    )
    items, total = alerts.list_company_alerts(company_id=company_id, status="all")
    assert total == 2 and [a.id for a in items] == [alert_2, alert_id]
    page, total = alerts.list_company_alerts(company_id=company_id, page=2, page_size=1)
    assert total == 2 and [a.id for a in page] == [alert_id]

    resolved_at = now + timedelta(days=1)
    assert alerts.resolve_open_alerts_for_device(device_id=device_id, now=resolved_at) == 2
    assert alerts.resolve_open_alerts_for_device(device_id=device_id, now=resolved_at) == 0
    assert alerts.list_company_alerts(company_id=company_id) == ([], 0)
    resolved, total = alerts.list_company_alerts(company_id=company_id, status="resolved")
    assert total == 2
    assert all(a.resolved_at == resolved_at and a.updated_at == resolved_at for a in resolved)


# -- shipments --------------------------------------------------------------------------

PLANNED_START = datetime(2026, 12, 25, 6, 0, tzinfo=UTC)
PLANNED_END = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)


def plan(
    shipments: InMemoryShipmentRepository,
    *,
    company_id: int,
    truck_id: int,
    driver_id: int,
) -> str:
    created = shipments.create_shipment(
        status="planned",
        company_id=company_id,
        truck_id=truck_id,
        driver_id=driver_id,
        origin="Cairo",
        destination="Alexandria",
        temp_min_c=Decimal("2.0"),
        temp_max_c=Decimal("8.0"),
        planned_start=PLANNED_START,
        planned_end=PLANNED_END,
    )
    return created.code


def _draft(shipments: InMemoryShipmentRepository, company_id: int | None = None) -> int:
    return shipments.create_shipment(
        status="draft",
        company_id=company_id,
        truck_id=None,
        driver_id=None,
        origin=None,
        destination=None,
        temp_min_c=None,
        temp_max_c=None,
        planned_start=None,
        planned_end=None,
    ).id


def test_create_shipment_codes_and_enrichment(store: InMemoryStore) -> None:
    stock = InMemoryStockRepository(store)
    installs = InMemoryInstallationRepository(store)
    shipments = InMemoryShipmentRepository(store)
    company_id = add_company(store, "Nile Foods", is_active=False)
    truck_id = add_truck(store, company_id, "ابت1234")
    driver_id = add_driver(store, company_id, "Hassan Ali")
    purchase = make_purchase(stock)
    device = stock.create_device(purchase_id=purchase.id, code="D-1", serial_number="S1")
    install(installs, company_id=company_id, truck_id=truck_id, device_id=device.id)

    draft = shipments.get_shipment_by_id(_draft(shipments))
    assert draft is not None
    assert draft.code == "S-101" and draft.status == "draft" and draft.version == 1
    assert draft.company_name is None and draft.truck_archived is None
    assert draft.driver_archived is None and draft.device_id is None

    code = plan(shipments, company_id=company_id, truck_id=truck_id, driver_id=driver_id)
    assert code == "S-102"
    planned = shipments.get_shipment_by_id(2)
    assert planned is not None
    assert planned.company_name == "Nile Foods" and planned.company_is_active is False
    assert planned.truck_plate == "ابت1234" and planned.truck_archived is False
    assert planned.driver_name == "Hassan Ali" and planned.driver_archived is False
    assert (planned.device_id, planned.device_code) == (device.id, "D-1")
    assert shipments.lock_shipment_for_update(2) == planned
    assert shipments.get_shipment_by_id(999) is None
    assert shipments.lock_shipment_for_update(999) is None


def test_double_booking_truck_and_driver(store: InMemoryStore) -> None:
    shipments = InMemoryShipmentRepository(store)
    company_id = add_company(store, "Nile Foods")
    truck_1 = add_truck(store, company_id, "ابت1")
    truck_2 = add_truck(store, company_id, "ابت2")
    driver_1 = add_driver(store, company_id, "Hassan")
    driver_2 = add_driver(store, company_id, "Mahmoud")
    code = plan(shipments, company_id=company_id, truck_id=truck_1, driver_id=driver_1)

    with pytest.raises(AlreadyBookedError) as truck_err:
        plan(shipments, company_id=company_id, truck_id=truck_1, driver_id=driver_2)
    assert truck_err.value.message == (
        f"This truck is already on shipment {code} (Planned). Choose another truck."
    )
    assert truck_err.value.details == {
        "field": "truck_id",
        "shipment_code": code,
        "shipment_status": "planned",
    }
    with pytest.raises(AlreadyBookedError) as driver_err:
        plan(shipments, company_id=company_id, truck_id=truck_2, driver_id=driver_1)
    assert driver_err.value.message == (
        f"This driver is already on shipment {code} (Planned). Choose another driver."
    )
    assert driver_err.value.details is not None
    assert driver_err.value.details["field"] == "driver_id"

    # Drafts never hold a truck or driver.
    shipments.create_shipment(
        status="draft",
        company_id=company_id,
        truck_id=truck_1,
        driver_id=driver_1,
        origin=None,
        destination=None,
        temp_min_c=None,
        temp_max_c=None,
        planned_start=None,
        planned_end=None,
    )

    open_truck = shipments.find_open_shipment_for_truck(truck_1)
    assert open_truck is not None and (open_truck.code, open_truck.status) == (code, "planned")
    open_driver = shipments.find_open_shipment_for_driver(driver_1)
    assert open_driver is not None and open_driver.code == code
    assert shipments.find_open_shipment_for_truck(truck_2) is None
    assert shipments.find_open_shipment_for_driver(driver_2) is None


def test_update_shipment_version_booking_and_cancel(store: InMemoryStore) -> None:
    shipments = InMemoryShipmentRepository(store)
    admin_id = add_admin(store, "Sara Admin")
    company_id = add_company(store, "Nile Foods")
    truck_1 = add_truck(store, company_id, "ابت1")
    driver_1 = add_driver(store, company_id, "Hassan")
    driver_2 = add_driver(store, company_id, "Mahmoud")
    plan(shipments, company_id=company_id, truck_id=truck_1, driver_id=driver_1)
    draft_id = shipments.create_shipment(
        status="draft",
        company_id=company_id,
        truck_id=truck_1,
        driver_id=driver_2,
        origin="Giza",
        destination="Suez",
        temp_min_c=Decimal("-18.0"),
        temp_max_c=Decimal("-15.5"),
        planned_start=PLANNED_START,
        planned_end=PLANNED_END,
    ).id
    now = T0 + timedelta(days=2)

    with pytest.raises(NotFoundError, match="Shipment not found"):
        shipments.update_shipment_with_version(
            shipment_id=999,
            expected_version=1,
            updates={"origin": "Tanta"},
            now=now,
            effective_truck_id=None,
            effective_driver_id=None,
        )
    with pytest.raises(EditConflictError):
        shipments.update_shipment_with_version(
            shipment_id=draft_id,
            expected_version=7,
            updates={"origin": "Tanta"},
            now=now,
            effective_truck_id=truck_1,
            effective_driver_id=driver_2,
        )
    with pytest.raises(AlreadyBookedError) as booked:
        shipments.update_shipment_with_version(
            shipment_id=draft_id,
            expected_version=1,
            updates={"status": "planned"},
            now=now,
            effective_truck_id=truck_1,
            effective_driver_id=driver_2,
        )
    assert booked.value.details is not None
    assert booked.value.details["shipment_code"] == "S-101"
    unchanged = shipments.get_shipment_by_id(draft_id)
    assert unchanged is not None and unchanged.status == "draft" and unchanged.version == 1

    cancelled = shipments.update_shipment_with_version(
        shipment_id=1,
        expected_version=1,
        updates={
            "status": "cancelled",
            "cancel_reason": "Client called",
            "cancelled_by": admin_id,
            "cancelled_at": now,
        },
        now=now,
        effective_truck_id=truck_1,
        effective_driver_id=driver_1,
    )
    assert cancelled.status == "cancelled" and cancelled.version == 2
    assert cancelled.cancelled_by_name == "Sara Admin" and cancelled.updated_at == now
    assert shipments.find_open_shipment_for_truck(truck_1) is None

    promoted = shipments.update_shipment_with_version(
        shipment_id=draft_id,
        expected_version=1,
        updates={"status": "planned"},
        now=now,
        effective_truck_id=truck_1,
        effective_driver_id=driver_2,
    )
    assert promoted.status == "planned" and promoted.version == 2


def test_shipment_check_and_company_isolation(store: InMemoryStore) -> None:
    shipments = InMemoryShipmentRepository(store)
    company_id = add_company(store, "Nile Foods")
    other_company = add_company(store, "Delta Dairy")
    driver = add_driver(store, company_id, "Hassan")
    foreign_truck = add_truck(store, other_company, "ابت9")
    with pytest.raises(ValidationFailedError) as chk:
        shipments.create_shipment(
            status="planned",
            company_id=company_id,
            truck_id=None,
            driver_id=None,
            origin=None,
            destination=None,
            temp_min_c=None,
            temp_max_c=None,
            planned_start=None,
            planned_end=None,
        )
    assert chk.value.details == {"constraint": "shipments_planned_fields_required"}
    with pytest.raises(ValidationFailedError) as fk:
        plan(shipments, company_id=company_id, truck_id=foreign_truck, driver_id=driver)
    assert fk.value.details == {"constraint": "shipments_truck_same_company"}
    assert shipments.list_shipments() == ([], 0)


def test_list_shipments_filters_search_and_order(store: InMemoryStore) -> None:
    shipments = InMemoryShipmentRepository(store)
    nile = add_company(store, "Nile Foods")
    delta = add_company(store, "Delta Dairy")
    nile_truck = add_truck(store, nile, "ابت1234")
    nile_driver = add_driver(store, nile, "Hassan Ali")
    delta_truck = add_truck(store, delta, "سص55")
    delta_driver = add_driver(store, delta, "Mahmoud Saad")
    plan(shipments, company_id=nile, truck_id=nile_truck, driver_id=nile_driver)  # id 1
    plan(shipments, company_id=delta, truck_id=delta_truck, driver_id=delta_driver)  # id 2
    _draft(shipments)  # id 3, no company
    _draft(shipments, company_id=nile)  # id 4

    items, total = shipments.list_shipments()
    assert total == 4 and [s.id for s in items] == [4, 3, 2, 1]
    assert [s.id for s in shipments.list_shipments(company_id=nile)[0]] == [4, 1]
    assert [s.id for s in shipments.list_shipments(status="draft")[0]] == [4, 3]
    assert [s.id for s in shipments.list_shipments(search="s-102")[0]] == [2]
    assert [s.id for s in shipments.list_shipments(search="nile")[0]] == [4, 1]
    assert [s.id for s in shipments.list_shipments(search="SAAD")[0]] == [2]
    # Plate search is normalised: spaces and Arabic-Indic digits still match.
    assert [s.id for s in shipments.list_shipments(search="ا ب ت ١٢٣")[0]] == [1]
    assert shipments.list_shipments(search="nothing-like-this") == ([], 0)
    page, total = shipments.list_shipments(page=2, page_size=3)
    assert total == 4 and [s.id for s in page] == [1]


def test_tables_are_reached_at_call_time_after_rollback(store: InMemoryStore) -> None:
    stock = InMemoryStockRepository(store)
    uow = InMemoryUnitOfWork(store)
    make_purchase(stock)
    uow.commit()
    make_purchase(stock)
    uow.rollback()
    assert stock.list_purchases()[1] == 1
    make_purchase(stock)
    assert stock.list_purchases()[1] == 2
