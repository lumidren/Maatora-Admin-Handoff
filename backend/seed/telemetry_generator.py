"""Sample telemetry generator CLI for live In Progress shipments (P011, tdrs/T005, T010).

Run from ``backend/``:
  uv run python seed/telemetry_generator.py --once
  uv run python seed/telemetry_generator.py --once --shipment S-101 --temp 9.0
  uv run python seed/telemetry_generator.py --interval 30
"""

from __future__ import annotations

import argparse
import math
import random
import re
import signal
import sys
import threading
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from types import FrameType

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.database import get_session_factory  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.schemas.live_schemas import ActiveTelemetryTarget, TelemetryReadingCreate  # noqa: E402
from app.services.container import ServiceContainer  # noqa: E402


def _services(session: Session) -> ServiceContainer:
    """The real-database services on ``session`` (the seed always targets PostgreSQL)."""
    return ServiceContainer.postgres(session)


# Realistic Egyptian highway waypoints (Cairo -> Alexandria Desert Road)
_BASE_LAT = Decimal("30.044400")
_BASE_LNG = Decimal("31.235700")
_BIDI_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069]")


def _parse_temp_arg(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        dec = Decimal(raw.strip())
    except InvalidOperation as exc:
        raise ValueError("--temp must be a valid decimal number.") from exc
    if not dec.is_finite():
        raise ValueError("--temp must be a finite number.")
    quantized = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if quantized < Decimal("-999.99") or quantized > Decimal("999.99"):
        raise ValueError("--temp must be between -999.99 and 999.99.")
    return Decimal("0.00") if quantized == 0 else quantized


def _parse_warning_arg(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = _BIDI_RE.sub("", raw).strip()
    if not cleaned or len(cleaned) > 500:
        raise ValueError("--warning must be 1 to 500 visible characters.")
    return cleaned


def _build_reading(
    target: ActiveTelemetryTarget,
    *,
    temp_override: Decimal | None,
    warning_note: str | None,
    rng: random.Random,
) -> TelemetryReadingCreate:
    if temp_override is not None:
        temperature_c = temp_override
    else:
        midpoint = (target.temp_min_c + target.temp_max_c) / Decimal("2")
        jitter = Decimal(f"{rng.uniform(-0.8, 0.8):.2f}")
        temperature_c = (midpoint + jitter).quantize(Decimal("0.01"))

    lat = (_BASE_LAT + Decimal(f"{rng.uniform(-0.15, 0.45):.6f}")).quantize(Decimal("0.000001"))
    lng = (_BASE_LNG + Decimal(f"{rng.uniform(-0.45, 0.15):.6f}")).quantize(Decimal("0.000001"))
    return TelemetryReadingCreate(
        device_id=target.device_id,
        recorded_at=datetime.now(UTC),
        latitude=lat,
        longitude=lng,
        temperature_c=temperature_c,
        device_status="Cooling",
        warning_note=warning_note,
    )


def emit_once(
    *,
    shipment_code: str | None,
    temp_override: Decimal | None,
    warning_note: str | None,
    rng: random.Random,
) -> int:
    """Insert one telemetry reading per targeted active shipment; return count inserted."""
    session = get_session_factory()()
    try:
        if shipment_code is not None:
            targets = [
                _services(session).live.get_active_telemetry_target_by_code(
                    shipment_code=shipment_code
                )
            ]
        else:
            targets = _services(session).live.list_active_telemetry_targets()

        count = 0
        for target in targets:
            payload = _build_reading(
                target,
                temp_override=temp_override,
                warning_note=warning_note,
                rng=rng,
            )
            saved = _services(session).live.record_telemetry_reading(payload=payload)
            print(
                f"Inserted reading for {target.shipment_code} ({target.device_code}): "
                f"{saved.temperature_c} C @ ({saved.latitude}, {saved.longitude})"
            )
            count += 1
        return count
    finally:
        session.close()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="telemetry_generator.py",
        description="Insert realistic sample telemetry readings for active In Progress shipments.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Insert one reading per targeted active shipment and exit.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=30.0,
        help="Seconds between readings when running continuously (default: 30).",
    )
    parser.add_argument(
        "--shipment",
        type=str,
        default=None,
        help="Target one In Progress shipment by code (e.g. S-101).",
    )
    parser.add_argument(
        "--temp",
        type=str,
        default=None,
        help="Override generated temperature in Celsius (e.g. 9.0 for out-of-range test).",
    )
    parser.add_argument(
        "--warning",
        type=str,
        default=None,
        help="Optional device warning note (1-500 chars) attached to each reading.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for the sample telemetry generator."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not math.isfinite(args.interval) or args.interval <= 0:
        print("Error: --interval must be a finite number greater than 0.", file=sys.stderr)
        return 2

    shipment_code: str | None = None
    if args.shipment is not None:
        shipment_code = args.shipment.strip().upper()
        if not shipment_code:
            print("Error: --shipment cannot be blank.", file=sys.stderr)
            return 2

    try:
        temp_override = _parse_temp_arg(args.temp)
        warning_note = _parse_warning_arg(args.warning)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    rng = random.Random()
    if args.once:
        try:
            count = emit_once(
                shipment_code=shipment_code,
                temp_override=temp_override,
                warning_note=warning_note,
                rng=rng,
            )
            if count == 0:
                print("No active In Progress shipments with installed devices found.")
            return 0
        except (AppError, ValidationError, ValueError, SQLAlchemyError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    stop_event = threading.Event()

    def _handle_stop(_signum: int, _frame: FrameType | None) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    print(f"Telemetry generator running every {args.interval:g}s (Ctrl+C to stop)...")
    while not stop_event.is_set():
        try:
            emit_once(
                shipment_code=shipment_code,
                temp_override=temp_override,
                warning_note=warning_note,
                rng=rng,
            )
        except (AppError, ValidationError, ValueError, SQLAlchemyError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        stop_event.wait(args.interval)
    print("Telemetry generator stopped cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
