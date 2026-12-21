"""Unit tests for the in-memory company, subscription, truck and driver repositories.

No database: every test builds its own ``InMemoryStore`` and inserts rows from other
domains (admins, purchases, devices, installations, shipments) straight into its tables.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from app.core.errors import (
    AlreadyExistsError,
    EditConflictError,
    NotFoundError,
    ValidationFailedError,
)
from app.repositories.inmemory.company import InMemoryCompanyRepository
from app.repositories.inmemory.driver import InMemoryDriverRepository
from app.repositories.inmemory.store import (
    AdminUserRow,
    DeviceRow,
    InMemoryStore,
    InMemoryUnitOfWork,
    InstallationRow,
    PurchaseRow,
    ShipmentRow,
)
from app.repositories.inmemory.subscription import InMemorySubscriptionRepository
from app.repositories.inmemory.truck import InMemoryTruckRepository
from app.repositories.protocols import (
    CompanyRepository,
    DriverRepository,
    SubscriptionRepository,
    TruckRepository,
)
from app.schemas.company_schemas import CompanyRecord

T0 = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
PLATE_A = "ابج123"
PLATE_B = "بت45"
PLATE_C = "دذ7"


# -- fixtures and row builders ------------------------------------------------------------


@pytest.fixture
def store() -> InMemoryStore:
    return InMemoryStore()


@pytest.fixture
def companies(store: InMemoryStore) -> InMemoryCompanyRepository:
    return InMemoryCompanyRepository(store)


@pytest.fixture
def trucks(store: InMemoryStore) -> InMemoryTruckRepository:
    return InMemoryTruckRepository(store)


@pytest.fixture
def drivers(store: InMemoryStore) -> InMemoryDriverRepository:
    return InMemoryDriverRepository(store)


@pytest.fixture
def subscriptions(store: InMemoryStore) -> InMemorySubscriptionRepository:
    return InMemorySubscriptionRepository(store)


def add_admin(store: InMemoryStore) -> int:
    admin_id = store.next_id("admin_users")
    store.admin_users[admin_id] = AdminUserRow(
        id=admin_id,
        full_name="Admin",
        email=f"admin{admin_id}@example.com",
        password_hash="hash",
        created_at=T0,
        updated_at=T0,
    )
    return admin_id


def make_company(
    repo: InMemoryCompanyRepository,
    name: str,
    *,
    is_active: bool = True,
    contact_name: str = "Contact Person",
    contact_email: str = "ops@example.com",
    contact_phone: str = "+201001234567",
    contact_address: str = "Cairo",
) -> CompanyRecord:
    return repo.create_company(
        name=name,
        contract_signed_on=date(2026, 1, 1),
        contract_starts_on=date(2026, 1, 2),
        contact_name=contact_name,
        contact_phone=contact_phone,
        contact_email=contact_email,
        contact_address=contact_address,
        is_active=is_active,
    )


def add_device(store: InMemoryStore, *, code: str = "D-1", model: str = "TX-9") -> int:
    purchase_id = store.next_id("purchases")
    store.purchases[purchase_id] = PurchaseRow(
        id=purchase_id,
        purchased_on=date(2026, 1, 1),
        model=model,
        quantity=5,
        bought_by="Buyer",
        received_by="Receiver",
        supplier=None,
        total_cost=None,
        receipt_file_id=None,
        created_at=T0,
        updated_at=T0,
    )
    device_id = store.next_id("devices")
    store.devices[device_id] = DeviceRow(
        id=device_id,
        code=code,
        serial_number=f"SN-{device_id}",
        purchase_id=purchase_id,
        created_at=T0,
        updated_at=T0,
        status="installed",
    )
    return device_id


def add_installation(
    store: InMemoryStore,
    *,
    company_id: int,
    truck_id: int,
    device_id: int,
    removed_on: date | None = None,
) -> int:
    installation_id = store.next_id("installations")
    store.installations[installation_id] = InstallationRow(
        id=installation_id,
        company_id=company_id,
        truck_id=truck_id,
        device_id=device_id,
        installer_name="Installer",
        installer_phone="+201000000000",
        installed_on=date(2026, 1, 5),
        created_at=T0,
        updated_at=T0,
        removed_on=removed_on,
    )
    return installation_id


def add_shipment(
    store: InMemoryStore,
    *,
    company_id: int | None,
    status: str,
    truck_id: int | None = None,
    driver_id: int | None = None,
) -> int:
    shipment_id = store.next_id("shipments")
    store.shipments[shipment_id] = ShipmentRow(
        id=shipment_id,
        code=store.next_shipment_code(),
        company_id=company_id,
        truck_id=truck_id,
        driver_id=driver_id,
        origin=None,
        destination=None,
        temp_min_c=None,
        temp_max_c=None,
        planned_start=None,
        planned_end=None,
        created_at=T0,
        updated_at=T0,
        status=status,
    )
    return shipment_id


def add_contract(
    store: InMemoryStore,
    repo: InMemoryCompanyRepository,
    *,
    company_id: int,
    number: str,
    signed_on: date = date(2026, 1, 1),
    contractor_name: str = "Nile Contractors",
    ends_on: date | None = None,
    file_id: UUID | None = None,
) -> int:
    admin_id = next(iter(store.admin_users), None) or add_admin(store)
    pdf_id = file_id or uuid4()
    if pdf_id not in store.stored_files:
        repo.create_stored_file(
            file_id=pdf_id,
            original_name=f"{number}.pdf",
            content_type="application/pdf",
            size_bytes=1234,
            uploaded_by=admin_id,
        )
    record = repo.create_contract(
        company_id=company_id,
        number=number,
        contractor_name=contractor_name,
        signed_on=signed_on,
        starts_on=signed_on,
        ends_on=ends_on,
        pdf_file_id=pdf_id,
        pdf_original_name=f"{number}.pdf",
        pdf_size_bytes=1234,
    )
    return record.id


def constraint_of(exc: pytest.ExceptionInfo[ValidationFailedError]) -> str:
    details = exc.value.details
    assert isinstance(details, dict)
    return str(details["constraint"])


# -- protocols --------------------------------------------------------------------------------


def test_every_class_satisfies_its_protocol(store: InMemoryStore) -> None:
    assert isinstance(InMemoryCompanyRepository(store), CompanyRepository)
    assert isinstance(InMemorySubscriptionRepository(store), SubscriptionRepository)
    assert isinstance(InMemoryTruckRepository(store), TruckRepository)
    assert isinstance(InMemoryDriverRepository(store), DriverRepository)


# -- companies --------------------------------------------------------------------------------


def test_create_and_get_company(companies: InMemoryCompanyRepository) -> None:
    created = make_company(companies, "Acme Cold Chain")
    assert created.id == 1
    assert created.version == 1
    assert created.is_active is True
    assert created.created_at == created.updated_at
    assert created.created_at.tzinfo is not None
    assert companies.get_company_by_id(created.id) == created
    assert companies.lock_company_for_share(created.id) == created
    assert companies.get_company_by_id(999) is None
    assert companies.lock_company_for_share(999) is None


def test_duplicate_company_name_is_case_insensitive(
    companies: InMemoryCompanyRepository,
) -> None:
    make_company(companies, "Acme")
    with pytest.raises(AlreadyExistsError) as exc:
        make_company(companies, "ACME")
    assert exc.value.message == "A company with this name already exists"
    assert exc.value.details == {"field": "name"}
    # Like an identity column, the failed insert still consumed an id.
    assert make_company(companies, "Beta").id == 3


def test_company_check_constraints_in_name_order(companies: InMemoryCompanyRepository) -> None:
    with pytest.raises(ValidationFailedError) as exc:
        make_company(companies, "Acme", contact_phone="01001234567")
    assert exc.value.message == "Database validation constraint failed"
    assert constraint_of(exc) == "companies_contact_phone_check"

    with pytest.raises(ValidationFailedError) as exc:
        make_company(companies, "x" * 101, contact_address="")
    assert constraint_of(exc) == "companies_contact_address_check"


def test_list_companies_order_filter_and_pagination(
    companies: InMemoryCompanyRepository,
) -> None:
    make_company(companies, "delta")
    make_company(companies, "Alpha", is_active=False)
    make_company(companies, "charlie")
    make_company(companies, "Bravo")

    items, total = companies.list_companies()
    assert total == 4
    assert [c.name for c in items] == ["Bravo", "charlie", "delta", "Alpha"]

    active, active_total = companies.list_companies(status="active")
    assert active_total == 3
    assert all(c.is_active for c in active)
    inactive, inactive_total = companies.list_companies(status="inactive")
    assert [c.name for c in inactive] == ["Alpha"]
    assert inactive_total == 1

    page2, total2 = companies.list_companies(page=2, page_size=3)
    assert [c.name for c in page2] == ["Alpha"]
    assert total2 == 4
    empty, total3 = companies.list_companies(page=3, page_size=3)
    assert empty == []
    assert total3 == 4


def test_list_companies_search(store: InMemoryStore, companies: InMemoryCompanyRepository) -> None:
    acme = make_company(companies, "Acme", contact_email="acme@example.com")
    nile = make_company(companies, "Nile", contact_name="Mona Said", contact_phone="+201112223334")
    make_company(companies, "Delta 100%")
    add_contract(store, companies, company_id=acme.id, number="C-1", contractor_name="Zed Ltd")
    add_contract(store, companies, company_id=acme.id, number="C-2", contractor_name="zed Two")

    def names(term: str) -> list[str]:
        return [c.name for c in companies.list_companies(search=term)[0]]

    assert names("  ACME ") == ["Acme"]
    assert names("mona") == ["Nile"]
    assert names("2223") == ["Nile"]
    assert names("@example") == ["Acme", "Delta 100%", "Nile"]
    # Contractor EXISTS match: two matching contracts still give one company row.
    assert names("ZED") == ["Acme"]
    assert companies.list_companies(search="zed")[1] == 1
    # ILIKE wildcards are matched literally.
    assert names("100%") == ["Delta 100%"]
    assert names("_") == []
    assert names("   ") == ["Acme", "Delta 100%", "Nile"]
    assert nile.id != acme.id


def test_update_company_version_and_errors(companies: InMemoryCompanyRepository) -> None:
    acme = make_company(companies, "Acme")
    make_company(companies, "Beta")
    later = T0 + timedelta(days=30)

    updated = companies.update_company(
        company_id=acme.id,
        expected_version=1,
        updates={"name": "ACME", "is_active": False},
        now=later,
    )
    assert updated.name == "ACME"
    assert updated.is_active is False
    assert updated.version == 2
    assert updated.updated_at == later
    assert updated.created_at == acme.created_at
    assert companies.get_company_by_id(acme.id) == updated

    with pytest.raises(EditConflictError):
        companies.update_company(
            company_id=acme.id, expected_version=1, updates={"name": "X"}, now=later
        )
    with pytest.raises(NotFoundError) as not_found:
        companies.update_company(company_id=99, expected_version=1, updates={}, now=later)
    assert not_found.value.message == "Company not found"
    with pytest.raises(AlreadyExistsError):
        companies.update_company(
            company_id=acme.id, expected_version=2, updates={"name": "beta"}, now=later
        )
    with pytest.raises(ValidationFailedError) as bad:
        companies.update_company(
            company_id=acme.id, expected_version=2, updates={"contact_email": "a"}, now=later
        )
    assert constraint_of(bad) == "companies_contact_email_check"
    # Failed updates leave the row untouched.
    assert companies.get_company_by_id(acme.id) == updated


def test_per_company_count_helpers(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
    drivers: InMemoryDriverRepository,
) -> None:
    admin_id = add_admin(store)
    a = make_company(companies, "A").id
    b = make_company(companies, "B").id
    c = make_company(companies, "C").id
    t1 = trucks.create_truck(company_id=a, plate=PLATE_A, model=None, note=None).id
    t2 = trucks.create_truck(company_id=a, plate=PLATE_B, model=None, note=None).id
    t3 = trucks.create_truck(company_id=b, plate=PLATE_C, model=None, note=None).id
    trucks.archive_truck(company_id=a, truck_id=t2, admin_id=admin_id, now=T0)
    drivers.create_driver(company_id=b, full_name="Omar", phone="+201000000001")
    d2 = drivers.create_driver(company_id=b, full_name="Ali", phone="+201000000002").id
    drivers.archive_driver(company_id=b, driver_id=d2, admin_id=admin_id, now=T0)
    add_installation(store, company_id=a, truck_id=t1, device_id=add_device(store))
    add_installation(
        store, company_id=b, truck_id=t3, device_id=add_device(store), removed_on=date(2026, 2, 1)
    )
    for status in ("planned", "in_progress", "draft", "completed", "cancelled"):
        add_shipment(store, company_id=a, status=status)
    add_shipment(store, company_id=None, status="planned")
    add_shipment(store, company_id=c, status="in_progress")

    ids = [a, b, c, 404]
    assert companies.count_active_trucks_by_company_ids(ids) == {a: 1, b: 1}
    assert companies.count_active_drivers_by_company_ids(ids) == {b: 1}
    assert companies.count_active_devices_by_company_ids(ids) == {a: 1}
    assert companies.count_active_shipments_by_company_ids(ids) == {a: 2, c: 1}
    assert companies.count_active_shipments_by_company_ids([b]) == {}
    for helper in (
        companies.count_active_trucks_by_company_ids,
        companies.count_active_drivers_by_company_ids,
        companies.count_active_devices_by_company_ids,
        companies.count_active_shipments_by_company_ids,
    ):
        assert helper([]) == {}


# -- stored files and contracts ---------------------------------------------------------------


def test_stored_files(store: InMemoryStore, companies: InMemoryCompanyRepository) -> None:
    admin_id = add_admin(store)
    file_id = uuid4()
    created = companies.create_stored_file(
        file_id=file_id,
        original_name="contract.pdf",
        content_type="application/pdf",
        size_bytes=2048,
        uploaded_by=admin_id,
    )
    assert created.id == file_id
    assert created.uploaded_at.tzinfo is not None
    assert companies.get_stored_file_by_id(file_id) == created
    assert companies.get_stored_file_by_id(uuid4()) is None

    with pytest.raises(ValueError, match="stored_files_pkey"):
        companies.create_stored_file(
            file_id=file_id,
            original_name="again.pdf",
            content_type="application/pdf",
            size_bytes=1,
            uploaded_by=admin_id,
        )
    with pytest.raises(ValidationFailedError) as missing_admin:
        companies.create_stored_file(
            file_id=uuid4(),
            original_name="x.pdf",
            content_type="application/pdf",
            size_bytes=1,
            uploaded_by=999,
        )
    assert missing_admin.value.message == (
        "Referenced record does not exist or violates company isolation"
    )
    assert constraint_of(missing_admin) == "stored_files_uploaded_by_fkey"
    with pytest.raises(ValidationFailedError) as too_big:
        companies.create_stored_file(
            file_id=uuid4(),
            original_name="x.pdf",
            content_type="application/pdf",
            size_bytes=10485761,
            uploaded_by=admin_id,
        )
    assert constraint_of(too_big) == "stored_files_size_bytes_check"


def test_create_contract_and_constraints(
    store: InMemoryStore, companies: InMemoryCompanyRepository
) -> None:
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    contract_id = add_contract(store, companies, company_id=acme, number="C-1")
    found = companies.get_contract_for_company(company_id=acme, contract_id=contract_id)
    assert found is not None
    contract, stored_file = found
    assert contract.number == "C-1"
    assert contract.pdf_original_name == "C-1.pdf"
    assert contract.pdf_size_bytes == 1234
    assert contract.version == 1
    assert stored_file.id == contract.pdf_file_id
    assert companies.get_contract_for_company(company_id=beta, contract_id=contract_id) is None
    assert companies.lock_contract_for_update(company_id=acme, contract_id=contract_id) == contract
    assert companies.lock_contract_for_update(company_id=beta, contract_id=contract_id) is None

    with pytest.raises(AlreadyExistsError) as dup:
        add_contract(store, companies, company_id=acme, number="C-1")
    assert dup.value.message == "A contract with this number already exists for this company"
    assert dup.value.details == {"field": "number"}
    # The number is unique per company only, and case-sensitive.
    add_contract(store, companies, company_id=beta, number="C-1")
    add_contract(store, companies, company_id=acme, number="c-1")
    # One PDF per contract: the unmapped unique index surfaces untranslated.
    with pytest.raises(ValueError, match="contracts_pdf_file_key"):
        add_contract(store, companies, company_id=acme, number="C-9", file_id=contract.pdf_file_id)
    with pytest.raises(ValidationFailedError) as no_company:
        add_contract(store, companies, company_id=404, number="C-2")
    assert constraint_of(no_company) == "contracts_company_id_fkey"
    with pytest.raises(ValidationFailedError) as no_file:
        companies.create_contract(
            company_id=acme,
            number="C-3",
            contractor_name="X",
            signed_on=date(2026, 1, 1),
            starts_on=date(2026, 1, 1),
            ends_on=None,
            pdf_file_id=uuid4(),
            pdf_original_name="x.pdf",
            pdf_size_bytes=1,
        )
    assert constraint_of(no_file) == "contracts_pdf_file_id_fkey"
    with pytest.raises(ValidationFailedError) as bad_dates:
        add_contract(
            store,
            companies,
            company_id=acme,
            number="C-4",
            signed_on=date(2026, 3, 1),
            ends_on=date(2026, 2, 1),
        )
    assert constraint_of(bad_dates) == "contracts_dates_in_order"


def test_list_contracts_newest_first(
    store: InMemoryStore, companies: InMemoryCompanyRepository
) -> None:
    acme = make_company(companies, "Acme").id
    other = make_company(companies, "Other").id
    first = add_contract(store, companies, company_id=acme, number="A", signed_on=date(2026, 1, 1))
    second = add_contract(store, companies, company_id=acme, number="B", signed_on=date(2026, 3, 1))
    third = add_contract(store, companies, company_id=acme, number="C", signed_on=date(2026, 1, 1))
    add_contract(store, companies, company_id=other, number="Z")

    items, total = companies.list_contracts(company_id=acme)
    assert total == 3
    assert [c.id for c in items] == [second, third, first]
    assert items[0].pdf_original_name == "B.pdf"
    page, page_total = companies.list_contracts(company_id=acme, page=2, page_size=2)
    assert [c.id for c in page] == [first]
    assert page_total == 3
    assert companies.list_contracts(company_id=999) == ([], 0)


def test_update_contract_with_version(
    store: InMemoryStore, companies: InMemoryCompanyRepository
) -> None:
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    contract_id = add_contract(store, companies, company_id=acme, number="C-1")
    add_contract(store, companies, company_id=acme, number="C-2")
    later = T0 + timedelta(days=2)

    updated = companies.update_contract_with_version(
        company_id=acme,
        contract_id=contract_id,
        expected_version=1,
        updates={"contractor_name": "New Name", "ends_on": date(2027, 1, 1)},
        now=later,
    )
    assert updated.contractor_name == "New Name"
    assert updated.ends_on == date(2027, 1, 1)
    assert updated.version == 2
    assert updated.updated_at == later
    assert updated.pdf_original_name == "C-1.pdf"

    with pytest.raises(EditConflictError):
        companies.update_contract_with_version(
            company_id=acme, contract_id=contract_id, expected_version=1, updates={}, now=later
        )
    with pytest.raises(NotFoundError) as wrong_company:
        companies.update_contract_with_version(
            company_id=beta, contract_id=contract_id, expected_version=2, updates={}, now=later
        )
    assert wrong_company.value.message == "Contract not found"
    with pytest.raises(AlreadyExistsError):
        companies.update_contract_with_version(
            company_id=acme,
            contract_id=contract_id,
            expected_version=2,
            updates={"number": "C-2"},
            now=later,
        )
    with pytest.raises(ValidationFailedError) as bad_dates:
        companies.update_contract_with_version(
            company_id=acme,
            contract_id=contract_id,
            expected_version=2,
            updates={"ends_on": date(2020, 1, 1)},
            now=later,
        )
    assert constraint_of(bad_dates) == "contracts_dates_in_order"
    current = companies.get_contract_for_company(company_id=acme, contract_id=contract_id)
    assert current is not None
    assert current[0] == updated


def test_repository_reads_tables_after_rollback(
    store: InMemoryStore, companies: InMemoryCompanyRepository
) -> None:
    uow = InMemoryUnitOfWork(store)
    make_company(companies, "Kept")
    uow.commit()
    make_company(companies, "Dropped")
    uow.rollback()
    assert [c.name for c in companies.list_companies()[0]] == ["Kept"]
    # Like a PostgreSQL sequence, the rolled-back insert still used up id 2.
    assert make_company(companies, "Dropped").id == 3


# -- subscriptions -----------------------------------------------------------------------------


def _subscription_setup(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
) -> tuple[int, int, int]:
    company_id = make_company(companies, "Acme").id
    truck_id = trucks.create_truck(company_id=company_id, plate=PLATE_A, model=None, note=None).id
    return company_id, truck_id, add_device(store, code="D-7", model="Cold-1")


def test_create_and_close_subscription(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
    subscriptions: InMemorySubscriptionRepository,
) -> None:
    company_id, truck_id, device_id = _subscription_setup(store, companies, trucks)
    installation_id = add_installation(
        store, company_id=company_id, truck_id=truck_id, device_id=device_id
    )
    sub_id = subscriptions.create_subscription(
        company_id=company_id, installation_id=installation_id, starts_on=date(2026, 1, 5)
    )
    row = store.subscriptions[sub_id]
    assert (row.ends_on, row.monthly_amount, row.currency) == (None, None, "EGP")

    with pytest.raises(ValueError, match="subscriptions_installation_key"):
        subscriptions.create_subscription(
            company_id=company_id, installation_id=installation_id, starts_on=date(2026, 1, 5)
        )
    other_company = make_company(companies, "Other").id
    other_installation = add_installation(
        store, company_id=company_id, truck_id=truck_id, device_id=add_device(store)
    )
    with pytest.raises(ValidationFailedError) as isolation:
        subscriptions.create_subscription(
            company_id=other_company,
            installation_id=other_installation,
            starts_on=date(2026, 1, 5),
        )
    assert constraint_of(isolation) == "subscriptions_installation_same_company"

    with pytest.raises(ValidationFailedError) as bad_dates:
        subscriptions.close_subscription_by_installation(
            installation_id=installation_id, ends_on=date(2026, 1, 1), now=T0
        )
    assert constraint_of(bad_dates) == "subscriptions_dates_in_order"
    assert store.subscriptions[sub_id].ends_on is None

    closed_at = T0 + timedelta(days=40)
    subscriptions.close_subscription_by_installation(
        installation_id=installation_id, ends_on=date(2026, 2, 10), now=closed_at
    )
    assert store.subscriptions[sub_id].ends_on == date(2026, 2, 10)
    assert store.subscriptions[sub_id].updated_at == closed_at
    # Already-ended subscriptions are not touched again.
    subscriptions.close_subscription_by_installation(
        installation_id=installation_id, ends_on=date(2026, 3, 1), now=closed_at
    )
    assert store.subscriptions[sub_id].ends_on == date(2026, 2, 10)


def test_list_company_subscriptions_order_and_join(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
    subscriptions: InMemorySubscriptionRepository,
) -> None:
    company_id, truck_id, device_id = _subscription_setup(store, companies, trucks)

    def subscribe(starts_on: date, *, ended: bool = False) -> int:
        installation_id = add_installation(
            store, company_id=company_id, truck_id=truck_id, device_id=device_id
        )
        sub_id = subscriptions.create_subscription(
            company_id=company_id, installation_id=installation_id, starts_on=starts_on
        )
        if ended:
            subscriptions.close_subscription_by_installation(
                installation_id=installation_id, ends_on=date(2026, 12, 1), now=T0
            )
        return sub_id

    old_active = subscribe(date(2026, 1, 1))
    ended_new = subscribe(date(2026, 6, 1), ended=True)
    new_active = subscribe(date(2026, 5, 1))
    tie_active = subscribe(date(2026, 5, 1))
    store.subscriptions[old_active].monthly_amount = Decimal("150.00")

    items, total = subscriptions.list_company_subscriptions(company_id=company_id)
    assert total == 4
    assert [s.id for s in items] == [tie_active, new_active, old_active, ended_new]
    first = items[2]
    assert first.device_id == device_id
    assert first.device_code == "D-7"
    assert first.device_model == "Cold-1"
    assert first.truck_id == truck_id
    assert first.truck_plate == PLATE_A
    assert first.monthly_amount == Decimal("150.00")
    assert first.currency == "EGP"

    page, page_total = subscriptions.list_company_subscriptions(
        company_id=company_id, page=2, page_size=3
    )
    assert [s.id for s in page] == [ended_new]
    assert page_total == 4
    assert subscriptions.list_company_subscriptions(company_id=999) == ([], 0)


# -- trucks ----------------------------------------------------------------------------------


def test_create_truck_and_lookups(
    companies: InMemoryCompanyRepository, trucks: InMemoryTruckRepository
) -> None:
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    truck = trucks.create_truck(company_id=acme, plate=PLATE_A, model="Volvo", note=None)
    assert (truck.id, truck.version, truck.archived_at, truck.archived_by) == (1, 1, None, None)
    assert truck.created_at == truck.updated_at
    assert trucks.get_truck_for_company(company_id=acme, truck_id=truck.id) == truck
    assert trucks.get_truck_for_company(company_id=beta, truck_id=truck.id) is None
    assert trucks.lock_truck_for_share(company_id=acme, truck_id=truck.id) == truck
    assert trucks.lock_truck_for_share(company_id=beta, truck_id=truck.id) is None
    assert trucks.lock_truck_for_update(company_id=acme, truck_id=truck.id) == truck
    assert trucks.lock_truck_for_update(company_id=beta, truck_id=truck.id) is None
    assert trucks.lock_truck_by_id_for_update(truck.id) == truck
    assert trucks.lock_truck_by_id_for_update(999) is None


def test_truck_plate_unique_among_active_trucks_of_all_companies(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
) -> None:
    admin_id = add_admin(store)
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    first = trucks.create_truck(company_id=acme, plate=PLATE_A, model=None, note=None)
    with pytest.raises(AlreadyExistsError) as dup:
        trucks.create_truck(company_id=beta, plate=PLATE_A, model=None, note=None)
    assert dup.value.message == "An active truck with this plate already exists"
    assert dup.value.details == {"field": "plate"}

    trucks.archive_truck(company_id=acme, truck_id=first.id, admin_id=admin_id, now=T0)
    second = trucks.create_truck(company_id=beta, plate=PLATE_A, model=None, note=None)
    with pytest.raises(AlreadyExistsError):
        trucks.restore_truck(company_id=acme, truck_id=first.id, now=T0)
    assert trucks.get_truck_for_company(company_id=acme, truck_id=first.id) is not None
    assert store.trucks[first.id].archived_at == T0
    assert second.plate == PLATE_A


def test_truck_check_and_foreign_keys(
    companies: InMemoryCompanyRepository, trucks: InMemoryTruckRepository
) -> None:
    acme = make_company(companies, "Acme").id
    cases = {
        "أب1": "trucks_plate_normalised",  # un-normalised alef with hamza
        "AB12": "trucks_plate_normalised",
        "ابجد1": "trucks_plate_normalised",
    }
    for plate, constraint in cases.items():
        with pytest.raises(ValidationFailedError) as exc:
            trucks.create_truck(company_id=acme, plate=plate, model=None, note=None)
        assert constraint_of(exc) == constraint
    with pytest.raises(ValidationFailedError) as model_check:
        trucks.create_truck(company_id=acme, plate=PLATE_A, model="", note="x" * 501)
    assert constraint_of(model_check) == "trucks_model_check"
    with pytest.raises(ValidationFailedError) as note_check:
        trucks.create_truck(company_id=acme, plate=PLATE_A, model=None, note="x" * 501)
    assert constraint_of(note_check) == "trucks_note_check"
    with pytest.raises(ValidationFailedError) as fk:
        trucks.create_truck(company_id=404, plate=PLATE_A, model=None, note=None)
    assert constraint_of(fk) == "trucks_company_id_fkey"
    assert trucks.create_truck(company_id=acme, plate="ى1", model=None, note="").plate == "ى1"


def test_list_trucks_order_archive_filter_search_and_pages(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
) -> None:
    admin_id = add_admin(store)
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    c = trucks.create_truck(company_id=acme, plate=PLATE_C, model="Scania", note="Reefer").id
    a = trucks.create_truck(company_id=acme, plate=PLATE_A, model="Volvo 50%", note=None).id
    b = trucks.create_truck(company_id=acme, plate=PLATE_B, model=None, note="spare unit").id
    trucks.create_truck(company_id=beta, plate="هو9", model="Volvo", note=None)
    trucks.archive_truck(company_id=acme, truck_id=b, admin_id=admin_id, now=T0)

    def ids(**kwargs: object) -> list[int]:
        return [t.id for t in trucks.list_trucks(company_id=acme, **kwargs)[0]]  # type: ignore[arg-type]

    assert ids() == [a, c]
    assert ids(show_archived=True) == [a, b, c]
    assert ids(search="volvo") == [a]
    assert ids(search="50%") == [a]
    assert ids(search="5_") == []
    assert ids(search="REEFER") == [c]
    assert ids(search="spare") == []
    assert ids(search="spare", show_archived=True) == [b]
    # Plate search uses the normalised term: spaces stripped, hamza alef unified,
    # Arabic-Indic digits converted.
    assert ids(search=" أ ب ") == [a]
    assert ids(search="١٢٣") == [a]
    assert ids(search="   ") == [a, c]

    page, total = trucks.list_trucks(company_id=acme, show_archived=True, page=2, page_size=2)
    assert [t.id for t in page] == [c]
    assert total == 3


def test_update_truck_with_version(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
) -> None:
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    truck = trucks.create_truck(company_id=acme, plate=PLATE_A, model=None, note=None)
    trucks.create_truck(company_id=beta, plate=PLATE_B, model=None, note=None)
    later = T0 + timedelta(hours=1)

    updated = trucks.update_truck_with_version(
        company_id=acme,
        truck_id=truck.id,
        expected_version=1,
        updates={"model": "MAN", "note": "new"},
        now=later,
    )
    assert (updated.model, updated.note, updated.version, updated.updated_at) == (
        "MAN",
        "new",
        2,
        later,
    )
    with pytest.raises(EditConflictError):
        trucks.update_truck_with_version(
            company_id=acme, truck_id=truck.id, expected_version=1, updates={}, now=later
        )
    with pytest.raises(NotFoundError) as other_company:
        trucks.update_truck_with_version(
            company_id=beta, truck_id=truck.id, expected_version=2, updates={}, now=later
        )
    assert other_company.value.message == "Truck not found"
    with pytest.raises(AlreadyExistsError):
        trucks.update_truck_with_version(
            company_id=acme,
            truck_id=truck.id,
            expected_version=2,
            updates={"plate": PLATE_B},
            now=later,
        )
    assert store.trucks[truck.id].plate == PLATE_A
    assert store.trucks[truck.id].version == 2


def test_archive_and_restore_truck(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
) -> None:
    admin_id = add_admin(store)
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    truck = trucks.create_truck(company_id=acme, plate=PLATE_A, model=None, note=None)

    archived = trucks.archive_truck(company_id=acme, truck_id=truck.id, admin_id=admin_id, now=T0)
    assert (archived.archived_at, archived.archived_by, archived.version) == (T0, admin_id, 2)
    assert archived.updated_at == T0
    restored_at = T0 + timedelta(days=1)
    restored = trucks.restore_truck(company_id=acme, truck_id=truck.id, now=restored_at)
    assert (restored.archived_at, restored.archived_by, restored.version) == (None, None, 3)
    assert restored.updated_at == restored_at

    with pytest.raises(NotFoundError):
        trucks.archive_truck(company_id=beta, truck_id=truck.id, admin_id=admin_id, now=T0)
    with pytest.raises(NotFoundError):
        trucks.restore_truck(company_id=beta, truck_id=truck.id, now=T0)
    # The archive UPDATE has no IntegrityError translation: an unknown admin is a raw error.
    with pytest.raises(ValueError, match="trucks_archived_by_fkey"):
        trucks.archive_truck(company_id=acme, truck_id=truck.id, admin_id=999, now=T0)
    assert store.trucks[truck.id].archived_at is None


def test_purge_archived_trucks(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    trucks: InMemoryTruckRepository,
) -> None:
    admin_id = add_admin(store)
    acme = make_company(companies, "Acme").id
    old = T0 - timedelta(days=120)
    cutoff = T0 - timedelta(days=90)

    def archived_truck(plate: str, when: datetime) -> int:
        truck_id = trucks.create_truck(company_id=acme, plate=plate, model=None, note=None).id
        trucks.archive_truck(company_id=acme, truck_id=truck_id, admin_id=admin_id, now=when)
        return truck_id

    unused = archived_truck(PLATE_A, old)
    with_install = archived_truck(PLATE_B, old)
    with_shipment = archived_truck(PLATE_C, old)
    recent = archived_truck("هو9", T0)
    exactly_cutoff = archived_truck("وز8", cutoff)
    active = trucks.create_truck(company_id=acme, plate="رز1", model=None, note=None).id
    add_installation(
        store,
        company_id=acme,
        truck_id=with_install,
        device_id=add_device(store),
        removed_on=date(2025, 1, 1),
    )
    add_shipment(store, company_id=acme, status="completed", truck_id=with_shipment)

    removals = trucks.purge_archived_trucks(cutoff)
    assert [r.model_dump() for r in removals] == [
        {
            "action": "truck.removed_for_good",
            "record_type": "truck",
            "record_id": str(unused),
            "company_id": acme,
            "details": {"plate": PLATE_A},
        }
    ]
    assert set(store.trucks) == {with_install, with_shipment, recent, exactly_cutoff, active}
    assert trucks.purge_archived_trucks(cutoff) == []


# -- drivers ---------------------------------------------------------------------------------


def test_create_driver_and_lookups(
    companies: InMemoryCompanyRepository, drivers: InMemoryDriverRepository
) -> None:
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    driver = drivers.create_driver(company_id=acme, full_name="Omar Riad", phone="+201001112223")
    assert (driver.id, driver.version, driver.archived_at) == (1, 1, None)
    assert drivers.get_driver_for_company(company_id=acme, driver_id=driver.id) == driver
    assert drivers.get_driver_for_company(company_id=beta, driver_id=driver.id) is None
    assert drivers.lock_driver_for_share(company_id=acme, driver_id=driver.id) == driver
    assert drivers.lock_driver_for_share(company_id=beta, driver_id=driver.id) is None
    assert drivers.lock_driver_for_update(company_id=acme, driver_id=driver.id) == driver
    assert drivers.lock_driver_for_update(company_id=acme, driver_id=999) is None


def test_driver_phone_unique_per_company_among_active(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    drivers: InMemoryDriverRepository,
) -> None:
    admin_id = add_admin(store)
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    phone = "+201001112223"
    first = drivers.create_driver(company_id=acme, full_name="Omar", phone=phone)
    with pytest.raises(AlreadyExistsError) as dup:
        drivers.create_driver(company_id=acme, full_name="Other", phone=phone)
    assert dup.value.message == (
        "An active driver with this phone number already exists in this company"
    )
    assert dup.value.details == {"field": "phone"}
    drivers.create_driver(company_id=beta, full_name="Same Phone", phone=phone)

    drivers.archive_driver(company_id=acme, driver_id=first.id, admin_id=admin_id, now=T0)
    drivers.create_driver(company_id=acme, full_name="Replacement", phone=phone)
    with pytest.raises(AlreadyExistsError):
        drivers.restore_driver(company_id=acme, driver_id=first.id, now=T0)


def test_driver_checks_and_foreign_keys(
    companies: InMemoryCompanyRepository, drivers: InMemoryDriverRepository
) -> None:
    acme = make_company(companies, "Acme").id
    with pytest.raises(ValidationFailedError) as short_name:
        drivers.create_driver(company_id=acme, full_name="O", phone="0100")
    assert constraint_of(short_name) == "drivers_full_name_check"
    with pytest.raises(ValidationFailedError) as phone:
        drivers.create_driver(company_id=acme, full_name="Omar", phone="+0100")
    assert constraint_of(phone) == "drivers_phone_check"
    with pytest.raises(ValidationFailedError) as fk:
        drivers.create_driver(company_id=404, full_name="Omar", phone="+201001112223")
    assert constraint_of(fk) == "drivers_company_id_fkey"


def test_list_drivers_order_filter_search_and_pages(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    drivers: InMemoryDriverRepository,
) -> None:
    admin_id = add_admin(store)
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    zed = drivers.create_driver(company_id=acme, full_name="zed", phone="+201001112223").id
    amr = drivers.create_driver(company_id=acme, full_name="Amr", phone="+201009998887").id
    bob = drivers.create_driver(company_id=acme, full_name="bob_x", phone="+966501234567").id
    drivers.create_driver(company_id=beta, full_name="Amr", phone="+201001112223")
    drivers.archive_driver(company_id=acme, driver_id=bob, admin_id=admin_id, now=T0)

    def ids(**kwargs: object) -> list[int]:
        return [d.id for d in drivers.list_drivers(company_id=acme, **kwargs)[0]]  # type: ignore[arg-type]

    assert ids() == [amr, zed]
    assert ids(show_archived=True) == [amr, bob, zed]
    assert ids(search="AMR") == [amr]
    assert ids(search="b_x", show_archived=True) == [bob]
    assert ids(search="o_x", show_archived=True) == []
    # Phone search strips spaces/dashes/parens and the +20 / 0020 / 0 prefixes.
    assert ids(search="0100 111-2223") == [zed]
    assert ids(search="+20 100 999") == [amr]
    assert ids(search="0020100") == [amr, zed]
    assert ids(search="(966)", show_archived=True) == [bob]

    page, total = drivers.list_drivers(company_id=acme, show_archived=True, page=1, page_size=2)
    assert [d.id for d in page] == [amr, bob]
    assert total == 3


def test_update_archive_restore_driver(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    drivers: InMemoryDriverRepository,
) -> None:
    admin_id = add_admin(store)
    acme = make_company(companies, "Acme").id
    beta = make_company(companies, "Beta").id
    driver = drivers.create_driver(company_id=acme, full_name="Omar", phone="+201001112223")
    drivers.create_driver(company_id=acme, full_name="Ali", phone="+201009998887")
    later = T0 + timedelta(minutes=5)

    updated = drivers.update_driver_with_version(
        company_id=acme,
        driver_id=driver.id,
        expected_version=1,
        updates={"full_name": "Omar R"},
        now=later,
    )
    assert (updated.full_name, updated.version, updated.updated_at) == ("Omar R", 2, later)
    with pytest.raises(EditConflictError):
        drivers.update_driver_with_version(
            company_id=acme, driver_id=driver.id, expected_version=1, updates={}, now=later
        )
    with pytest.raises(NotFoundError) as missing:
        drivers.update_driver_with_version(
            company_id=beta, driver_id=driver.id, expected_version=2, updates={}, now=later
        )
    assert missing.value.message == "Driver not found"
    with pytest.raises(AlreadyExistsError):
        drivers.update_driver_with_version(
            company_id=acme,
            driver_id=driver.id,
            expected_version=2,
            updates={"phone": "+201009998887"},
            now=later,
        )

    archived = drivers.archive_driver(
        company_id=acme, driver_id=driver.id, admin_id=admin_id, now=later
    )
    assert (archived.archived_at, archived.archived_by, archived.version) == (later, admin_id, 3)
    restored = drivers.restore_driver(company_id=acme, driver_id=driver.id, now=T0)
    assert (restored.archived_at, restored.archived_by, restored.version) == (None, None, 4)
    with pytest.raises(NotFoundError):
        drivers.archive_driver(company_id=beta, driver_id=driver.id, admin_id=admin_id, now=T0)
    with pytest.raises(NotFoundError):
        drivers.restore_driver(company_id=beta, driver_id=driver.id, now=T0)
    with pytest.raises(ValueError, match="drivers_archived_by_fkey"):
        drivers.archive_driver(company_id=acme, driver_id=driver.id, admin_id=999, now=T0)


def test_purge_archived_drivers(
    store: InMemoryStore,
    companies: InMemoryCompanyRepository,
    drivers: InMemoryDriverRepository,
) -> None:
    admin_id = add_admin(store)
    acme = make_company(companies, "Acme").id
    old = T0 - timedelta(days=100)
    cutoff = T0 - timedelta(days=90)

    def archived_driver(name: str, phone: str, when: datetime) -> int:
        driver_id = drivers.create_driver(company_id=acme, full_name=name, phone=phone).id
        drivers.archive_driver(company_id=acme, driver_id=driver_id, admin_id=admin_id, now=when)
        return driver_id

    first = archived_driver("Unused One", "+201000000001", old)
    used = archived_driver("On Shipment", "+201000000002", old)
    recent = archived_driver("Recent", "+201000000003", T0)
    second = archived_driver("Unused Two", "+201000000004", old)
    active = drivers.create_driver(company_id=acme, full_name="Active", phone="+201000000005").id
    add_shipment(store, company_id=acme, status="cancelled", driver_id=used)

    removals = drivers.purge_archived_drivers(cutoff)
    assert [(r.action, r.record_type, r.record_id, r.company_id) for r in removals] == [
        ("driver.removed_for_good", "driver", str(first), acme),
        ("driver.removed_for_good", "driver", str(second), acme),
    ]
    assert removals[0].details == {"full_name": "Unused One", "phone": "+201000000001"}
    assert set(store.drivers) == {used, recent, active}
