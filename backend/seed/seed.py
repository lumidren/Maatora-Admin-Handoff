"""Idempotent local demo database seed script (P001-P014, tdrs/T008, T010).

Run from ``backend/``:
  uv run python seed/seed.py
  uv run python seed/seed.py --extra-companies 26
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.database import get_session_factory  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.core.settings import get_settings  # noqa: E402
from app.schemas.company_schemas import CompanyCreate, ContractCreate  # noqa: E402
from app.schemas.driver_schemas import DriverCreate  # noqa: E402
from app.schemas.installation_schemas import DeviceInstallRequest  # noqa: E402
from app.schemas.live_schemas import TelemetryReadingCreate  # noqa: E402
from app.schemas.plate import normalize_plate  # noqa: E402
from app.schemas.shipment_schemas import (  # noqa: E402
    ShipmentCreate,
    ShipmentTransitionRequest,
)
from app.schemas.stock_schemas import DeviceCreate, MarkFaultRequest, PurchaseCreate  # noqa: E402
from app.schemas.truck_schemas import TruckCreate  # noqa: E402
from app.services import (  # noqa: E402
    auth_service,
    company_service,
    driver_service,
    installation_service,
    live_service,
    shipment_service,
    stock_service,
    truck_service,
)
from seed.config import SeedSettings  # noqa: E402

_CAIRO_TZ = ZoneInfo("Africa/Cairo")


def _build_one_page_pdf(text_line: str) -> bytes:
    """Build a standards-compliant single-page PDF 1.4 with exact xref byte offsets."""
    escaped = text_line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 14 Tf 72 720 Td ({escaped}) Tj ET\n".encode("ascii")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n"
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\n"
            b"endobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_offset = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


_MINIMAL_PDF = _build_one_page_pdf("Maatora Admin Dashboard - Sample Document")


def _write_pdf_bytes(upload_dir: Path, file_id: uuid.UUID) -> int:
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / str(file_id)
    dest.write_bytes(_MINIMAL_PDF)
    return len(_MINIMAL_PDF)


def _ensure_admin(session: Session, seed_cfg: SeedSettings) -> int:
    row = session.execute(
        text("SELECT id FROM admin_users WHERE lower(email) = lower(:email)"),
        {"email": seed_cfg.seed_admin_email},
    ).scalar_one_or_none()
    if row is not None:
        return int(row)
    created = auth_service.create_admin(
        session,
        full_name=seed_cfg.seed_admin_full_name,
        email=seed_cfg.seed_admin_email,
        password=seed_cfg.seed_admin_password.get_secret_value(),
    )
    return created.id


def _ensure_company(
    session: Session,
    *,
    payload: CompanyCreate,
    admin_id: int,
) -> int:
    existing = session.execute(
        text("SELECT id FROM companies WHERE lower(name) = lower(:name)"),
        {"name": payload.name},
    ).scalar_one_or_none()
    if existing is not None:
        return int(existing)
    created = company_service.create_company(session, payload=payload, admin_id=admin_id)
    return created.id


def _ensure_contract(
    session: Session,
    *,
    company_id: int,
    payload: ContractCreate,
    original_name: str,
    admin_id: int,
    upload_dir: Path,
) -> int:
    existing = session.execute(
        text("SELECT id FROM contracts WHERE company_id = :cid AND number = :num"),
        {"cid": company_id, "num": payload.number},
    ).scalar_one_or_none()
    if existing is not None:
        return int(existing)
    file_id = uuid.uuid4()
    size_bytes = _write_pdf_bytes(upload_dir, file_id)
    try:
        created = company_service.add_contract(
            session,
            company_id=company_id,
            payload=payload,
            file_id=file_id,
            original_name=original_name,
            content_type="application/pdf",
            size_bytes=size_bytes,
            admin_id=admin_id,
        )
    except Exception:
        (upload_dir / str(file_id)).unlink(missing_ok=True)
        raise
    return created.id


def _ensure_truck(
    session: Session,
    *,
    company_id: int,
    plate: str,
    model: str,
    note: str | None,
    admin_id: int,
) -> int:
    norm = normalize_plate(plate)
    existing = session.execute(
        text(
            "SELECT id FROM trucks WHERE company_id = :cid AND plate = :plate "
            "ORDER BY archived_at IS NOT NULL, id LIMIT 1"
        ),
        {"cid": company_id, "plate": norm},
    ).scalar_one_or_none()
    if existing is not None:
        return int(existing)
    created = truck_service.create_truck(
        session,
        company_id=company_id,
        payload=TruckCreate(plate=plate, model=model, note=note),
        admin_id=admin_id,
    )
    return created.id


def _ensure_driver(
    session: Session,
    *,
    company_id: int,
    full_name: str,
    phone: str,
    admin_id: int,
) -> int:
    payload = DriverCreate(full_name=full_name, phone=phone)
    existing = session.execute(
        text(
            "SELECT id FROM drivers WHERE company_id = :cid AND phone = :phone "
            "ORDER BY archived_at IS NOT NULL, id LIMIT 1"
        ),
        {"cid": company_id, "phone": payload.phone},
    ).scalar_one_or_none()
    if existing is not None:
        return int(existing)
    created = driver_service.create_driver(
        session,
        company_id=company_id,
        payload=payload,
        admin_id=admin_id,
    )
    return created.id


def _ensure_purchase(
    session: Session,
    *,
    payload: PurchaseCreate,
    with_pdf: bool,
    admin_id: int,
    upload_dir: Path,
) -> int:
    existing = session.execute(
        text(
            "SELECT id FROM purchases "
            "WHERE purchased_on = :po AND model = :m AND bought_by = :bb AND received_by = :rb "
            "ORDER BY id LIMIT 1"
        ),
        {
            "po": payload.purchased_on,
            "m": payload.model,
            "bb": payload.bought_by,
            "rb": payload.received_by,
        },
    ).scalar_one_or_none()
    if existing is not None:
        return int(existing)

    file_id: uuid.UUID | None = None
    orig_name: str | None = None
    content_type: str | None = None
    size_bytes: int | None = None
    if with_pdf:
        file_id = uuid.uuid4()
        size_bytes = _write_pdf_bytes(upload_dir, file_id)
        orig_name = f"receipt-{payload.purchased_on.isoformat()}.pdf"
        content_type = "application/pdf"

    try:
        created = stock_service.create_purchase(
            session,
            payload=payload,
            admin_id=admin_id,
            receipt_file_id=file_id,
            receipt_original_name=orig_name,
            receipt_content_type=content_type,
            receipt_size_bytes=size_bytes,
        )
    except Exception:
        if file_id is not None:
            (upload_dir / str(file_id)).unlink(missing_ok=True)
        raise
    return created.id


def _ensure_device(
    session: Session,
    *,
    purchase_id: int,
    code: str,
    serial_number: str,
    admin_id: int,
) -> int:
    existing = session.execute(
        text("SELECT id FROM devices WHERE code = :code"),
        {"code": code},
    ).scalar_one_or_none()
    if existing is not None:
        return int(existing)
    created = stock_service.register_device(
        session,
        payload=DeviceCreate(purchase_id=purchase_id, code=code, serial_number=serial_number),
        admin_id=admin_id,
    )
    return created.id


def _ensure_installation(
    session: Session,
    *,
    device_id: int,
    company_id: int,
    truck_id: int,
    installed_on: date,
    installer_name: str,
    installer_phone: str,
    admin_id: int,
    backdate_created_at: datetime | None = None,
) -> tuple[int, datetime]:
    row = session.execute(
        text(
            "SELECT id, created_at FROM device_installations "
            "WHERE device_id = :did AND truck_id = :tid AND installed_on = :ion "
            "ORDER BY id LIMIT 1"
        ),
        {"did": device_id, "tid": truck_id, "ion": installed_on},
    ).first()
    if row is not None:
        inst_id, created_at = int(row[0]), row[1]
        if backdate_created_at is not None and created_at > backdate_created_at:
            session.execute(
                text("UPDATE device_installations SET created_at = :ts WHERE id = :iid"),
                {"ts": backdate_created_at, "iid": inst_id},
            )
            session.commit()
            created_at = backdate_created_at
        return inst_id, created_at

    created = installation_service.install_device(
        session,
        device_id=device_id,
        payload=DeviceInstallRequest(
            company_id=company_id,
            truck_id=truck_id,
            installer_name=installer_name,
            installer_phone=installer_phone,
            installed_on=installed_on,
        ),
        admin_id=admin_id,
    )
    effective_created_at = created.created_at
    if backdate_created_at is not None:
        session.execute(
            text("UPDATE device_installations SET created_at = :ts WHERE id = :iid"),
            {"ts": backdate_created_at, "iid": created.id},
        )
        session.commit()
        effective_created_at = backdate_created_at
    return created.id, effective_created_at


def _ensure_shipment_by_code(
    session: Session,
    *,
    expected_code: str,
    create_payload: ShipmentCreate,
    admin_id: int,
    transitions: Sequence[tuple[str, str | None]] = (),
    backdate_actual_start: datetime | None = None,
    backdate_actual_end: datetime | None = None,
) -> int:
    row = session.execute(
        text(
            "SELECT id, status, version, actual_start, actual_end FROM shipments WHERE code = :code"
        ),
        {"code": expected_code},
    ).first()
    status_val: str
    if row is None:
        created = shipment_service.create_shipment(
            session, payload=create_payload, admin_id=admin_id
        )
        sid = created.id
        status_val = created.status
        version = created.version
        cur_start = created.actual_start
        cur_end = created.actual_end
    else:
        sid, status_val, version, cur_start, cur_end = (
            int(row[0]),
            str(row[1]),
            int(row[2]),
            row[3],
            row[4],
        )

    # Resume any remaining transitions if a prior run stopped mid-sequence
    target_order = [t[0] for t in transitions]
    start_idx = 0
    if status_val in target_order:
        start_idx = target_order.index(status_val) + 1
    for target_status, reason in transitions[start_idx:]:
        moved = shipment_service.transition_shipment(
            session,
            shipment_id=sid,
            payload=ShipmentTransitionRequest(
                to=target_status,  # type: ignore[arg-type]
                version=version,
                reason=reason,
            ),
            admin_id=admin_id,
        )
        version = moved.version
        cur_start = moved.actual_start
        cur_end = moved.actual_end

    need_start = (
        backdate_actual_start is not None
        and cur_start is not None
        and cur_start > backdate_actual_start
    )
    need_end = (
        backdate_actual_end is not None and cur_end is not None and cur_end > backdate_actual_end
    )
    if need_start or need_end:
        if need_start and need_end:
            session.execute(
                text(
                    "UPDATE shipments SET actual_start = :a_start, actual_end = :a_end "
                    "WHERE id = :sid"
                ),
                {
                    "a_start": backdate_actual_start,
                    "a_end": backdate_actual_end,
                    "sid": sid,
                },
            )
        elif need_start:
            session.execute(
                text("UPDATE shipments SET actual_start = :a_start WHERE id = :sid"),
                {"a_start": backdate_actual_start, "sid": sid},
            )
        elif need_end:
            session.execute(
                text("UPDATE shipments SET actual_end = :a_end WHERE id = :sid"),
                {"a_end": backdate_actual_end, "sid": sid},
            )
        session.commit()
    return sid


def run_seed(*, extra_companies: int = 0) -> None:
    """Populate realistic idempotent demo data across the 14 domain and audit tables."""
    seed_cfg = SeedSettings()  # type: ignore[call-arg]
    upload_dir = get_settings().upload_dir
    session = get_session_factory()()

    try:
        admin_id = _ensure_admin(session, seed_cfg)

        # 1. Companies & Contracts (2 Active + 1 Inactive)
        nile_id = _ensure_company(
            session,
            payload=CompanyCreate(
                name="Nile Cold Logistics",
                contract_signed_on=date(2026, 1, 10),
                contract_starts_on=date(2026, 1, 15),
                contact_name="Karim Hassan",
                contact_phone="01001234567",
                contact_email="ops@nilecold.eg",
                contact_address="14 Corniche El Nil, Maadi, Cairo, Egypt",
                is_active=True,
            ),
            admin_id=admin_id,
        )
        delta_id = _ensure_company(
            session,
            payload=CompanyCreate(
                name="Delta Pharma Transport",
                contract_signed_on=date(2026, 2, 1),
                contract_starts_on=date(2026, 2, 10),
                contact_name="Salma Naguib",
                contact_phone="01112345678",
                contact_email="dispatch@deltapharma.eg",
                contact_address="28 Smart Village Rd, Giza, Egypt",
                is_active=True,
            ),
            admin_id=admin_id,
        )
        red_sea_id = _ensure_company(
            session,
            payload=CompanyCreate(
                name="Red Sea Frozen Foods",
                contract_signed_on=date(2025, 9, 1),
                contract_starts_on=date(2025, 9, 15),
                contact_name="Maged Fawzy",
                contact_phone="01223456789",
                contact_email="fleet@redseafrozen.eg",
                contact_address="Industrial Zone B, Suez, Egypt",
                is_active=False,
            ),
            admin_id=admin_id,
        )

        _ensure_contract(
            session,
            company_id=nile_id,
            payload=ContractCreate(
                number="NCL-2026-001",
                contractor_name="Hossam El-Din",
                signed_on=date(2026, 1, 10),
                starts_on=date(2026, 1, 15),
                ends_on=date(2027, 1, 14),
            ),
            original_name="nile-cold-contract-2026.pdf",
            admin_id=admin_id,
            upload_dir=upload_dir,
        )
        _ensure_contract(
            session,
            company_id=delta_id,
            payload=ContractCreate(
                number="DPT-2026-001",
                contractor_name="Nadia Mansour",
                signed_on=date(2026, 2, 1),
                starts_on=date(2026, 2, 10),
                ends_on=date(2027, 2, 9),
            ),
            original_name="delta-pharma-contract-2026.pdf",
            admin_id=admin_id,
            upload_dir=upload_dir,
        )

        for idx in range(1, extra_companies + 1):
            _ensure_company(
                session,
                payload=CompanyCreate(
                    name=f"Demo Cold Co {idx:02d}",
                    contract_signed_on=date(2026, 3, 1),
                    contract_starts_on=date(2026, 3, 5),
                    contact_name=f"Contact {idx:02d}",
                    contact_phone=f"0109000{idx:04d}",
                    contact_email=f"ops{idx:02d}@democold.eg",
                    contact_address="Cairo, Egypt",
                    is_active=True,
                ),
                admin_id=admin_id,
            )

        # 2. Fleet (Trucks + Drivers including multi-company driver)
        nile_t1 = _ensure_truck(
            session,
            company_id=nile_id,
            plate="أ ب ج ١٢٣٤",
            model="Volvo FH16 Reefer",
            note="Primary Cairo-Alexandria reefer",
            admin_id=admin_id,
        )
        nile_t2 = _ensure_truck(
            session,
            company_id=nile_id,
            plate="س ص ٢٣٤٥",
            model="Mercedes Actros",
            note="No device installed yet (demo P008 rule 10)",
            admin_id=admin_id,
        )
        nile_t3_archived = _ensure_truck(
            session,
            company_id=nile_id,
            plate="ق ل ٣٤٥٦",
            model="Scania R450",
            note="Retired after completed shipment history",
            admin_id=admin_id,
        )
        delta_t1 = _ensure_truck(
            session,
            company_id=delta_id,
            plate="م ن ٤٥٦٧",
            model="MAN TGX Cold",
            note="Pharma validated box",
            admin_id=admin_id,
        )
        delta_t2 = _ensure_truck(
            session,
            company_id=delta_id,
            plate="د ر ٥٦٧٨",
            model="Iveco Stralis",
            note=None,
            admin_id=admin_id,
        )
        _ensure_truck(
            session,
            company_id=red_sea_id,
            plate="ط ع ٦٧٨٩",
            model="DAF XF",
            note="Inactive company truck",
            admin_id=admin_id,
        )

        # Multi-company driver Ahmed Mahmoud drives for both Nile Cold and Delta Pharma
        nile_d1 = _ensure_driver(
            session,
            company_id=nile_id,
            full_name="Ahmed Mahmoud",
            phone="01001112233",
            admin_id=admin_id,
        )
        delta_d_shared = _ensure_driver(
            session,
            company_id=delta_id,
            full_name="Ahmed Mahmoud",
            phone="01001112233",
            admin_id=admin_id,
        )
        nile_d2 = _ensure_driver(
            session,
            company_id=nile_id,
            full_name="Karim Tarek",
            phone="01002223344",
            admin_id=admin_id,
        )
        nile_d3 = _ensure_driver(
            session,
            company_id=nile_id,
            full_name="Mostafa Gamal",
            phone="01005556677",
            admin_id=admin_id,
        )
        delta_d1 = _ensure_driver(
            session,
            company_id=delta_id,
            full_name="Hassan Nabil",
            phone="01003334455",
            admin_id=admin_id,
        )
        _ensure_driver(
            session,
            company_id=red_sea_id,
            full_name="Youssef Adel",
            phone="01004445566",
            admin_id=admin_id,
        )

        # 3. Stock Purchases, Devices (all 4 states), Installations, Subscriptions & Alerts
        p1_id = _ensure_purchase(
            session,
            payload=PurchaseCreate(
                purchased_on=date(2026, 1, 5),
                model="Teltonika FMB920",
                quantity=6,
                bought_by="Omar Riad",
                received_by="Mustafa Ali",
                supplier="Cairo IoT Supply",
                total_cost=Decimal("48000.00"),
            ),
            with_pdf=True,
            admin_id=admin_id,
            upload_dir=upload_dir,
        )
        p2_id = _ensure_purchase(
            session,
            payload=PurchaseCreate(
                purchased_on=date(2026, 3, 1),
                model="Ruptela FM-Eco4",
                quantity=4,
                bought_by="Omar Riad",
                received_by="Mustafa Ali",
                supplier="Alexandria Telematics",
                total_cost=None,
            ),
            with_pdf=False,
            admin_id=admin_id,
            upload_dir=upload_dir,
        )

        dev_101 = _ensure_device(
            session, purchase_id=p1_id, code="DEV-101", serial_number="SN-101", admin_id=admin_id
        )
        dev_102 = _ensure_device(
            session, purchase_id=p1_id, code="DEV-102", serial_number="SN-102", admin_id=admin_id
        )
        _ensure_device(
            session, purchase_id=p1_id, code="DEV-103", serial_number="SN-103", admin_id=admin_id
        )  # stays in_stock
        dev_104 = _ensure_device(
            session, purchase_id=p1_id, code="DEV-104", serial_number="SN-104", admin_id=admin_id
        )
        dev_105 = _ensure_device(
            session, purchase_id=p2_id, code="DEV-105", serial_number="SN-105", admin_id=admin_id
        )
        dev_106 = _ensure_device(
            session, purchase_id=p2_id, code="DEV-106", serial_number="SN-106", admin_id=admin_id
        )

        now_utc = datetime.now(UTC)
        eight_days_ago = now_utc - timedelta(days=8)

        # DEV-104: historical install -> Report fault (step-wise idempotent recovery)
        has_104_inst = session.execute(
            text("SELECT id FROM device_installations WHERE device_id = :did LIMIT 1"),
            {"did": dev_104},
        ).scalar_one_or_none()
        if has_104_inst is None:
            _ensure_installation(
                session,
                device_id=dev_104,
                company_id=nile_id,
                truck_id=nile_t1,
                installed_on=date(2026, 2, 1),
                installer_name="Tarek Tech",
                installer_phone="01009991111",
                admin_id=admin_id,
            )
        dev_104_status = str(
            session.execute(
                text("SELECT status FROM devices WHERE id = :did"), {"did": dev_104}
            ).scalar_one()
        )
        if dev_104_status == "installed":
            stock_service.mark_fault(
                session,
                device_id=dev_104,
                payload=MarkFaultRequest(
                    fault_on=date(2026, 2, 20),
                    fault_note="Temperature probe intermittent disconnection",
                    company_id=nile_id,
                    removed_by_name="Tarek Tech",
                    removed_by_phone="01009991111",
                ),
                admin_id=admin_id,
            )

        # DEV-105: historical install -> Report fault -> Repaired (step-wise idempotent recovery)
        has_105_inst = session.execute(
            text("SELECT id FROM device_installations WHERE device_id = :did LIMIT 1"),
            {"did": dev_105},
        ).scalar_one_or_none()
        if has_105_inst is None:
            _ensure_installation(
                session,
                device_id=dev_105,
                company_id=delta_id,
                truck_id=delta_t2,
                installed_on=date(2026, 3, 5),
                installer_name="Hany Tech",
                installer_phone="01009992222",
                admin_id=admin_id,
            )
        dev_105_status = str(
            session.execute(
                text("SELECT status FROM devices WHERE id = :did"), {"did": dev_105}
            ).scalar_one()
        )
        if dev_105_status == "installed":
            stock_service.mark_fault(
                session,
                device_id=dev_105,
                payload=MarkFaultRequest(
                    fault_on=date(2026, 3, 15),
                    fault_note="GPS antenna loose connector",
                    company_id=delta_id,
                    removed_by_name="Hany Tech",
                    removed_by_phone="01009992222",
                ),
                admin_id=admin_id,
            )
            dev_105_status = "fault"
        if dev_105_status == "fault":
            stock_service.mark_repaired(session, device_id=dev_105, admin_id=admin_id)

        # DEV-106: archived device
        dev_106_status = str(
            session.execute(
                text("SELECT status FROM devices WHERE id = :did"), {"did": dev_106}
            ).scalar_one()
        )
        if dev_106_status == "in_stock":
            stock_service.archive_device(session, device_id=dev_106, admin_id=admin_id)

        # Active installations for DEV-101 (Nile Cold) and DEV-102 (Delta Pharma)
        _, inst_101_created_at = _ensure_installation(
            session,
            device_id=dev_101,
            company_id=nile_id,
            truck_id=nile_t1,
            installed_on=date(2026, 3, 10),
            installer_name="Tarek Tech",
            installer_phone="01009991111",
            admin_id=admin_id,
            backdate_created_at=eight_days_ago,
        )
        _, inst_102_created_at = _ensure_installation(
            session,
            device_id=dev_102,
            company_id=delta_id,
            truck_id=delta_t1,
            installed_on=date(2026, 3, 12),
            installer_name="Hany Tech",
            installer_phone="01009992222",
            admin_id=admin_id,
            backdate_created_at=eight_days_ago,
        )

        # 4. Shipments across all 5 statuses (S-101..S-107)
        two_days_ago = now_utc - timedelta(days=2)
        three_days_ago = now_utc - timedelta(days=3)

        # S-101: In Progress WITH DEV-101 (primary live tracking demo shipment)
        _ensure_shipment_by_code(
            session,
            expected_code="S-101",
            create_payload=ShipmentCreate(
                status="planned",
                company_id=nile_id,
                truck_id=nile_t1,
                driver_id=nile_d1,
                origin="Cairo Cold Hub",
                destination="Alexandria Port",
                temp_min_c=Decimal("2.0"),
                temp_max_c=Decimal("8.0"),
                planned_start=two_days_ago,
                planned_end=now_utc + timedelta(hours=12),
            ),
            admin_id=admin_id,
            transitions=(("in_progress", None),),
            backdate_actual_start=two_days_ago,
        )

        # S-102: In Progress WITHOUT installed device ("No device installed", P008 rule 10)
        _ensure_shipment_by_code(
            session,
            expected_code="S-102",
            create_payload=ShipmentCreate(
                status="planned",
                company_id=nile_id,
                truck_id=nile_t2,
                driver_id=nile_d2,
                origin="Cairo",
                destination="Suez",
                temp_min_c=Decimal("-18.0"),
                temp_max_c=Decimal("-12.0"),
                planned_start=now_utc - timedelta(hours=3),
                planned_end=now_utc + timedelta(hours=6),
            ),
            admin_id=admin_id,
            transitions=(("in_progress", None),),
        )

        # S-103: Planned (Delta Pharma)
        _ensure_shipment_by_code(
            session,
            expected_code="S-103",
            create_payload=ShipmentCreate(
                status="planned",
                company_id=delta_id,
                truck_id=delta_t1,
                driver_id=delta_d1,
                origin="Giza Pharma Depot",
                destination="Mansoura Hospital",
                temp_min_c=Decimal("2.0"),
                temp_max_c=Decimal("8.0"),
                planned_start=now_utc + timedelta(hours=2),
                planned_end=now_utc + timedelta(hours=9),
            ),
            admin_id=admin_id,
        )

        # S-104: Completed on nile_t3_archived, then archive nile_t3_archived (has history)
        s104_id = _ensure_shipment_by_code(
            session,
            expected_code="S-104",
            create_payload=ShipmentCreate(
                status="planned",
                company_id=nile_id,
                truck_id=nile_t3_archived,
                driver_id=nile_d3,
                origin="Cairo",
                destination="Port Said",
                temp_min_c=Decimal("2.0"),
                temp_max_c=Decimal("8.0"),
                planned_start=three_days_ago,
                planned_end=three_days_ago + timedelta(hours=6),
            ),
            admin_id=admin_id,
            transitions=(("in_progress", None), ("completed", None)),
            backdate_actual_start=three_days_ago,
            backdate_actual_end=three_days_ago + timedelta(hours=5),
        )
        s104_status = str(
            session.execute(
                text("SELECT status FROM shipments WHERE id = :sid"), {"sid": s104_id}
            ).scalar_one()
        )
        t3_archived = session.execute(
            text("SELECT archived_at FROM trucks WHERE id = :tid"), {"tid": nile_t3_archived}
        ).scalar_one()
        if s104_status == "completed" and t3_archived is None:
            truck_service.archive_truck(
                session,
                company_id=nile_id,
                truck_id=nile_t3_archived,
                admin_id=admin_id,
                confirm=False,
            )

        # S-105: Cancelled (Delta Pharma)
        _ensure_shipment_by_code(
            session,
            expected_code="S-105",
            create_payload=ShipmentCreate(
                status="planned",
                company_id=delta_id,
                truck_id=delta_t2,
                driver_id=delta_d_shared,
                origin="Cairo",
                destination="Tanta",
                temp_min_c=Decimal("2.0"),
                temp_max_c=Decimal("8.0"),
                planned_start=now_utc - timedelta(days=1),
                planned_end=now_utc - timedelta(hours=18),
            ),
            admin_id=admin_id,
            transitions=(("cancelled", "Customer rescheduled cold-chain pickup"),),
        )

        # S-106: Draft with NO company (P008 rule 2)
        _ensure_shipment_by_code(
            session,
            expected_code="S-106",
            create_payload=ShipmentCreate(status="draft"),
            admin_id=admin_id,
        )

        # S-107: Draft with Inactive company (Red Sea Frozen Foods, P008 rule 2)
        _ensure_shipment_by_code(
            session,
            expected_code="S-107",
            create_payload=ShipmentCreate(
                status="draft",
                company_id=red_sea_id,
                origin="Suez",
                destination="Hurghada",
            ),
            admin_id=admin_id,
        )

        # 5. Cross-day idempotent 7-day Cairo-time historical telemetry + 1 fresh live reading.
        # Backfill only when the device has zero readings since its installation.created_at
        # (T010 step 4), so re-runs today OR on a future calendar day never duplicate rows.
        today_cairo = now_utc.astimezone(_CAIRO_TZ).date()
        dev_101_has_data = (
            session.execute(
                text(
                    "SELECT 1 FROM telemetry_readings "
                    "WHERE device_id = :did AND recorded_at >= :since LIMIT 1"
                ),
                {"did": dev_101, "since": inst_101_created_at},
            ).scalar_one_or_none()
            is not None
        )
        if not dev_101_has_data:
            for day_offset in range(6, 0, -1):
                day = today_cairo - timedelta(days=day_offset)
                for hour, temp_101 in (
                    (9, Decimal("4.50")),
                    (14, Decimal("9.40") if day_offset == 1 else Decimal("5.20")),
                ):
                    ts_utc = datetime(
                        day.year, day.month, day.day, hour, 0, 0, tzinfo=_CAIRO_TZ
                    ).astimezone(UTC)
                    live_service.record_telemetry_reading_if_absent(
                        session,
                        payload=TelemetryReadingCreate(
                            device_id=dev_101,
                            recorded_at=ts_utc,
                            latitude=Decimal("30.451200"),
                            longitude=Decimal("30.892100"),
                            temperature_c=temp_101,
                            device_status="Cooling",
                            warning_note="High temp spike" if temp_101 > Decimal("8.0") else None,
                        ),
                    )
            live_service.record_telemetry_reading(
                session,
                payload=TelemetryReadingCreate(
                    device_id=dev_101,
                    recorded_at=now_utc,
                    latitude=Decimal("30.612300"),
                    longitude=Decimal("30.521400"),
                    temperature_c=Decimal("5.50"),
                    device_status="Cooling",
                ),
            )

        dev_102_has_data = (
            session.execute(
                text(
                    "SELECT 1 FROM telemetry_readings "
                    "WHERE device_id = :did AND recorded_at >= :since LIMIT 1"
                ),
                {"did": dev_102, "since": inst_102_created_at},
            ).scalar_one_or_none()
            is not None
        )
        if not dev_102_has_data:
            for day_offset in range(6, 0, -1):
                day = today_cairo - timedelta(days=day_offset)
                for hour, temp_102 in ((9, Decimal("5.00")), (14, Decimal("5.60"))):
                    ts_utc = datetime(
                        day.year, day.month, day.day, hour, 0, 0, tzinfo=_CAIRO_TZ
                    ).astimezone(UTC)
                    live_service.record_telemetry_reading_if_absent(
                        session,
                        payload=TelemetryReadingCreate(
                            device_id=dev_102,
                            recorded_at=ts_utc,
                            latitude=Decimal("30.044400"),
                            longitude=Decimal("31.235700"),
                            temperature_c=temp_102,
                            device_status="Standby",
                        ),
                    )

        print("Seed completed successfully (idempotent).")
    finally:
        session.close()


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for backend/seed/seed.py."""
    parser = argparse.ArgumentParser(
        prog="seed.py",
        description="Idempotently seed the Maatora Admin Dashboard PostgreSQL database.",
    )
    parser.add_argument(
        "--extra-companies",
        type=int,
        default=0,
        help="Optional extra Active companies to seed for pagination demos (e.g. 26).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.extra_companies < 0:
        print("Error: --extra-companies must be >= 0.", file=sys.stderr)
        return 2
    try:
        run_seed(extra_companies=args.extra_companies)
    except (ValidationError, AppError, ValueError, SQLAlchemyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
