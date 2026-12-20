"""Idempotent in-memory demo seeder for DB-free local runs and API demos."""

import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from app.core.settings import get_settings
from app.schemas.company_schemas import CompanyCreate, ContractCreate
from app.schemas.driver_schemas import DriverCreate
from app.schemas.installation_schemas import DeviceInstallRequest
from app.schemas.live_schemas import TelemetryReadingCreate
from app.schemas.shipment_schemas import ShipmentCreate, ShipmentTransitionRequest
from app.schemas.stock_schemas import DeviceCreate, MarkFaultRequest, PurchaseCreate
from app.schemas.truck_schemas import TruckCreate
from app.services.container import ServiceContainer


def _build_one_page_pdf(title: str) -> bytes:
    """Build a minimal standards-compliant 1-page PDF 1.4 with exact xref offsets."""
    safe_title = "".join(ch for ch in title if 32 <= ord(ch) <= 126 and ch not in "()\\")
    stream = f"BT /F1 14 Tf 72 720 Td ({safe_title}) Tj ET\n".encode("ascii")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
        ),
        (
            f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_start = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(buf)


def seed_inmemory_demo(container: ServiceContainer) -> bool:
    """Populate realistic demo records into an empty InMemoryStore (idempotent).

    Returns ``True`` if demo data was seeded, ``False`` if already populated.
    """
    admin_email = os.environ.get("SEED_ADMIN_EMAIL", "admin@maatora.com").strip().lower()
    if container.repos.admins.get_by_email(admin_email) is not None:
        return False

    admin_name = os.environ.get("SEED_ADMIN_NAME", "Maatora Demo Admin").strip()
    admin_password = os.environ.get("SEED_ADMIN_PASSWORD", "DemoAdmin123!")

    admin = container.auth.create_admin(
        full_name=admin_name,
        email=admin_email,
        password=admin_password,
    )
    admin_id = admin.id

    # Companies
    c1 = container.companies.create_company(
        payload=CompanyCreate(
            name="Nile Cold Chain",
            contract_signed_on=date(2026, 1, 5),
            contract_starts_on=date(2026, 1, 10),
            contact_name="Khaled Hassan",
            contact_phone="01012345678",
            contact_email="khaled@nilecold.eg",
            contact_address="10th of Ramadan City, Egypt",
            is_active=True,
        ),
        admin_id=admin_id,
    )
    c2 = container.companies.create_company(
        payload=CompanyCreate(
            name="Red Sea Logistics",
            contract_signed_on=date(2025, 11, 1),
            contract_starts_on=date(2025, 11, 15),
            contact_name="Mona Samir",
            contact_phone="01122334455",
            contact_email="mona@redsealog.eg",
            contact_address="Suez, Egypt",
            is_active=False,
        ),
        admin_id=admin_id,
    )

    # Seeded 1-page PDF contract
    upload_dir = get_settings().upload_dir.resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    pdf_bytes = _build_one_page_pdf("Maatora Demo Contract - Nile Cold Chain")
    file_id = uuid4()
    (upload_dir / str(file_id)).write_bytes(pdf_bytes)
    container.companies.register_stored_file(
        file_id=file_id,
        original_name="nile-cold-chain-2026.pdf",
        content_type="application/pdf",
        size_bytes=len(pdf_bytes),
        admin_id=admin_id,
    )
    container.companies.create_contract(
        company_id=c1.id,
        payload=ContractCreate(
            number="NCC-2026-001",
            contractor_name="Maatora Corp",
            signed_on=date(2026, 1, 5),
            starts_on=date(2026, 1, 10),
            ends_on=date(2027, 1, 10),
        ),
        pdf_file_id=file_id,
        admin_id=admin_id,
    )

    # Trucks & Drivers
    t1 = container.trucks.create_truck(
        company_id=c1.id,
        payload=TruckCreate(plate="أ ب ج ١٢٣٤", model="Mercedes Actros"),
        admin_id=admin_id,
    )
    t2 = container.trucks.create_truck(
        company_id=c1.id,
        payload=TruckCreate(plate="س ص ع 567", model="Volvo FH"),
        admin_id=admin_id,
    )
    t3 = container.trucks.create_truck(
        company_id=c1.id,
        payload=TruckCreate(plate="د ه و 890", model="Scania R450"),
        admin_id=admin_id,
    )
    d1 = container.drivers.create_driver(
        company_id=c1.id,
        payload=DriverCreate(full_name="Ahmed Mansour", phone="01098765432"),
        admin_id=admin_id,
    )
    d2 = container.drivers.create_driver(
        company_id=c1.id,
        payload=DriverCreate(full_name="Tarek Youssef", phone="01234567890"),
        admin_id=admin_id,
    )

    # Purchases & Devices
    p1 = container.stock.create_purchase(
        payload=PurchaseCreate(
            purchased_on=date(2026, 1, 15),
            model="MT-400",
            quantity=10,
            bought_by="Omar",
            received_by="Mustafa",
            supplier="Cairo IoT Supply",
            total_cost=Decimal("25000.00"),
        ),
        receipt_file_id=None,
        admin_id=admin_id,
    )
    dev1 = container.stock.create_device(
        payload=DeviceCreate(purchase_id=p1.id, code="MT-1001", serial_number="SN-1001"),
        admin_id=admin_id,
    )
    dev2 = container.stock.create_device(
        payload=DeviceCreate(purchase_id=p1.id, code="MT-1002", serial_number="SN-1002"),
        admin_id=admin_id,
    )
    container.stock.create_device(
        payload=DeviceCreate(purchase_id=p1.id, code="MT-1003", serial_number="SN-1003"),
        admin_id=admin_id,
    )

    # Install dev1 on t1 (active), install & report fault on dev2 (creates open alert)
    container.installations.install_device(
        device_id=dev1.id,
        payload=DeviceInstallRequest(
            truck_id=t1.id,
            company_id=c1.id,
            installer_name="Tech Samy",
            installer_phone="01112345678",
            installed_on=date(2026, 1, 20),
        ),
        admin_id=admin_id,
    )
    container.installations.install_device(
        device_id=dev2.id,
        payload=DeviceInstallRequest(
            truck_id=t2.id,
            company_id=c1.id,
            installer_name="Tech Samy",
            installer_phone="01112345678",
            installed_on=date(2026, 1, 21),
        ),
        admin_id=admin_id,
    )
    container.stock.mark_fault(
        device_id=dev2.id,
        payload=MarkFaultRequest(
            fault_on=date(2026, 2, 1),
            fault_note="Sensor disconnected during transit",
            company_id=c1.id,
            removed_by_name="Tech Samy",
            removed_by_phone="01112345678",
        ),
        admin_id=admin_id,
    )

    # Shipments: 1 Draft (inactive company), 1 Planned, 1 In Progress with live reading
    now = datetime.now(UTC)
    container.shipments.create_shipment(
        payload=ShipmentCreate(status="draft", company_id=c2.id, origin="Suez"),
        admin_id=admin_id,
    )
    container.shipments.create_shipment(
        payload=ShipmentCreate(
            status="planned",
            company_id=c1.id,
            truck_id=t3.id,
            driver_id=d2.id,
            origin="Cairo",
            destination="Alexandria",
            temp_min_c=Decimal("2.0"),
            temp_max_c=Decimal("8.0"),
            planned_start=now + timedelta(hours=2),
            planned_end=now + timedelta(hours=6),
        ),
        admin_id=admin_id,
    )
    live_ship = container.shipments.create_shipment(
        payload=ShipmentCreate(
            status="planned",
            company_id=c1.id,
            truck_id=t1.id,
            driver_id=d1.id,
            origin="Cairo",
            destination="Port Said",
            temp_min_c=Decimal("2.0"),
            temp_max_c=Decimal("6.0"),
            planned_start=now - timedelta(hours=1),
            planned_end=now + timedelta(hours=3),
        ),
        admin_id=admin_id,
    )
    container.shipments.transition_shipment(
        shipment_id=live_ship.id,
        payload=ShipmentTransitionRequest(to="in_progress", version=live_ship.version),
        admin_id=admin_id,
    )
    container.live.ingest_reading(
        TelemetryReadingCreate(
            device_id=dev1.id,
            recorded_at=datetime.now(UTC) + timedelta(seconds=1),
            latitude=Decimal("30.0444"),
            longitude=Decimal("31.2357"),
            temperature_c=Decimal("4.2"),
            device_status="ok",
        )
    )
    return True
