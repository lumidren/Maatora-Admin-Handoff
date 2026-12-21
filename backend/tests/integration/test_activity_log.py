"""Real-PostgreSQL tests for T002: activity_log immutability, hash chain, CLI, and cleanup."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

import app.services.container as container
from app import cli
from app.core.database import get_session_factory
from app.core.settings import get_settings
from app.main import create_app
from app.repositories.postgres import PostgresActivityRepository, PostgresCleanupRepository
from app.repositories.postgres.activity import ACTIVITY_LOG_LOCK_KEY
from app.repositories.postgres.cleanup import CLEANUP_LOCK_KEY
from app.schemas.activity_schemas import (
    ActivityEntryCreate,
    CleanupRemoval,
    build_field_diff,
)
from app.services.cleanup_service import ArchiveCleanupHandler, CleanupScheduler, PruningHandler
from app.services.container import Repositories, ServiceContainer, run_cleanup_once


def test_advisory_lock_keys_are_distinct() -> None:
    """Activity log and cleanup advisory lock keys must never collide."""
    assert ACTIVITY_LOG_LOCK_KEY != CLEANUP_LOCK_KEY


def test_activity_log_refuses_update_delete_and_truncate_as_maatora_app(
    db_session: Session,
) -> None:
    """Connected as maatora_app, UPDATE, DELETE, and TRUNCATE on activity_log all fail."""
    record = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="auth.signed_in",
            record_type="admin",
            record_id="1",
            details={"ip": "127.0.0.1"},
        ),
    )
    db_session.commit()

    with pytest.raises(DBAPIError):
        db_session.execute(
            text("UPDATE activity_log SET action = 'tampered' WHERE id = :id"),
            {"id": record.id},
        )
    db_session.rollback()

    with pytest.raises(DBAPIError):
        db_session.execute(
            text("DELETE FROM activity_log WHERE id = :id"),
            {"id": record.id},
        )
    db_session.rollback()

    with pytest.raises(DBAPIError):
        db_session.execute(text("TRUNCATE TABLE activity_log"))
    db_session.rollback()


def test_activity_log_trigger_refuses_mutations_even_as_owner(
    db_session: Session,
    owner_engine: Engine,
) -> None:
    """The FOR EACH STATEMENT trigger refuses UPDATE, DELETE, and TRUNCATE even as maatora_owner."""
    record = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="truck.created",
            record_type="truck",
            record_id="42",
            details={"plate": "ABC-123"},
        ),
    )
    db_session.commit()

    for statement in (
        f"UPDATE activity_log SET action = 'tampered' WHERE id = {record.id}",
        f"DELETE FROM activity_log WHERE id = {record.id}",
        "TRUNCATE TABLE activity_log",
    ):
        with (
            pytest.raises(DBAPIError, match="activity_log is append-only"),
            owner_engine.begin() as conn,
        ):
            conn.execute(text(statement))


def test_rolled_back_transaction_leaves_zero_rows_and_preserves_chain(
    db_session: Session,
) -> None:
    """A rolled-back transaction creates a sequence gap without leaving rows or breaking verify."""
    first = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="company.created",
            record_type="company",
            record_id="10",
            company_id=None,
            details={"name": "ColdChain Co"},
        ),
    )
    db_session.commit()

    # Flushed then rolled back: consumes an identity value, must not persist.
    rolled_back = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="truck.created",
            record_type="truck",
            record_id="99",
            company_id=None,
            details={"plate": "ROLLED-BACK"},
        ),
    )
    assert rolled_back.id > first.id
    db_session.rollback()

    second = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="truck.created",
            record_type="truck",
            record_id="100",
            company_id=None,
            details={"plate": "COMMITTED-1"},
        ),
    )
    db_session.commit()

    # Identity sequence advanced across the rollback (gap > 1), chain still valid.
    assert second.id > rolled_back.id
    assert second.prev_hash == first.hash

    check = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert check.ok is True
    assert check.row_count == 2
    assert check.latest_hash == second.hash
    assert check.first_invalid_id is None


def test_canonical_hashing_jsonb_roundtrip_zero_microseconds_and_cairo_timezone(
    db_session: Session,
) -> None:
    """Decimal/date/UUID jsonb round-trip, microsecond=0, and Africa/Cairo TZ verify cleanly."""
    diff = build_field_diff(
        before={
            "plate": "ABC-123",
            "price_egp": Decimal("1250.50"),
            "installed_on": date(2026, 12, 1),
            "unchanged": "same",
            "file_id": UUID("11111111-2222-3333-4444-555555555555"),
        },
        after={
            "plate": "XYZ-789",
            "price_egp": Decimal("1400.00"),
            "installed_on": date(2026, 12, 19),
            "unchanged": "same",
            "file_id": UUID("11111111-2222-3333-4444-555555555555"),
        },
    )
    assert "unchanged" not in diff
    assert "file_id" not in diff
    assert diff == {
        "installed_on": {"old": "2026-12-01", "new": "2026-12-19"},
        "plate": {"old": "ABC-123", "new": "XYZ-789"},
        "price_egp": {"old": "1250.50", "new": "1400.00"},
    }

    zero_micro_dt = datetime(2026, 12, 19, 12, 0, 0, 0, tzinfo=UTC)
    entry = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="truck.updated",
            record_type="truck",
            record_id="7",
            company_id=None,
            details={
                "changes": diff,
                "amount": Decimal("99.95"),
                "effective_on": date(2026, 12, 19),
                "ts": zero_micro_dt,
            },
        ),
        occurred_at=zero_micro_dt,
    )
    db_session.commit()

    # Verify on a fresh session explicitly configured to Africa/Cairo time zone.
    cairo_session = get_session_factory()()
    try:
        cairo_session.execute(text("SET TIME ZONE 'Africa/Cairo'"))
        result = ServiceContainer.postgres(cairo_session).activity.verify_log_chain()
        assert result.ok is True
        assert result.row_count == 1
        assert result.latest_hash == entry.hash
    finally:
        cairo_session.close()


@pytest.mark.parametrize(
    "bad_details",
    [
        {"password": "secret"},
        {"password_hash": "$argon2id$..."},
        {"token": "eyJ..."},
        {"jti": "11111111-2222-3333-4444-555555555555"},
        {"nested": {"Password": "secret"}},
        {"items": [{"TOKEN": "abc"}]},
    ],
)
def test_activity_details_rejects_forbidden_secret_keys(bad_details: dict[str, object]) -> None:
    """Secret-bearing keys are rejected at schema validation time."""
    with pytest.raises(ValidationError, match="Forbidden secret key"):
        ActivityEntryCreate(
            action="auth.sign_in_failed",
            record_type="admin",
            record_id="admin@example.com",
            details=bad_details,
        )


def test_build_field_diff_rejects_forbidden_secret_keys() -> None:
    """build_field_diff refuses to diff secret-bearing keys."""
    with pytest.raises(ValueError, match="Forbidden secret key"):
        build_field_diff({"password_hash": "old"}, {"password_hash": "new"})


def test_cli_check_log_chain_ok_and_detects_tamper_and_deletion(
    db_session: Session,
    owner_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI check-log-chain prints row_count/latest_hash on intact chain and detects tampering."""
    e1 = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="auth.signed_in",
            record_type="admin",
            record_id="1",
            details={"email": "a@example.com"},
        ),
    )
    e2 = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="truck.updated",
            record_type="truck",
            record_id="5",
            details={"plate": {"old": "A-1", "new": "A-2"}},
        ),
    )
    e3 = ServiceContainer.postgres(db_session).activity.record_activity(
        ActivityEntryCreate(
            action="auth.signed_out",
            record_type="admin",
            record_id="1",
            details={},
        ),
    )
    db_session.commit()

    # 1. Intact chain -> exit 0 with row_count and latest_hash.
    assert cli.main(["check-log-chain"]) == 0
    captured = capsys.readouterr()
    assert f"row_count=3 latest_hash={e3.hash}" in captured.out

    # 2. Tamper with e2 payload as owner -> exit 1 reporting e2.id.
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE activity_log DISABLE TRIGGER USER"))
        try:
            conn.execute(
                text(
                    "UPDATE activity_log "
                    'SET details = \'{"plate":{"old":"A-1","new":"FAKE"}}\'::jsonb '
                    "WHERE id = :id"
                ),
                {"id": e2.id},
            )
        finally:
            conn.execute(text("ALTER TABLE activity_log ENABLE TRIGGER USER"))

    assert cli.main(["check-log-chain"]) == 1
    captured = capsys.readouterr()
    assert f"first_invalid_id={e2.id}" in captured.err

    # 3. Delete e2 completely as owner -> exit 1 reporting e3.id (broken prev_hash link).
    with owner_engine.begin() as conn:
        conn.execute(text("ALTER TABLE activity_log DISABLE TRIGGER USER"))
        try:
            conn.execute(text("DELETE FROM activity_log WHERE id = :id"), {"id": e2.id})
        finally:
            conn.execute(text("ALTER TABLE activity_log ENABLE TRIGGER USER"))

    assert e1.id < e2.id < e3.id
    assert cli.main(["check-log-chain"]) == 1
    captured = capsys.readouterr()
    assert f"first_invalid_id={e3.id}" in captured.err


def _add_cleanup_handlers(
    monkeypatch: pytest.MonkeyPatch,
    *,
    archive: dict[str, ArchiveCleanupHandler] | None = None,
    pruning: dict[str, PruningHandler] | None = None,
) -> None:
    """Inject extra cleanup handlers through the composition root (no global registry)."""
    base_archive = container.default_archive_handlers
    base_pruning = container.default_pruning_handlers

    def _archive(repos: Repositories) -> dict[str, ArchiveCleanupHandler]:
        return {**base_archive(repos), **(archive or {})}

    def _pruning(repos: Repositories) -> dict[str, PruningHandler]:
        return {**base_pruning(repos), **(pruning or {})}

    monkeypatch.setattr(container, "default_archive_handlers", _archive)
    monkeypatch.setattr(container, "default_pruning_handlers", _pruning)


def test_cleanup_advisory_lock_overlap_error_release_and_cli(
    db_session: Session,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cleanup logs removals, skips on lock overlap, releases lock on error, and runs via CLI."""
    # 1. Overlapping call skips cleanly while another transaction holds CLEANUP_LOCK_KEY.
    holder_session = get_session_factory()()
    try:
        assert PostgresCleanupRepository(holder_session).try_acquire_cleanup_lock() is True
        overlap = run_cleanup_once()
        assert overlap.acquired_lock is False
    finally:
        holder_session.rollback()
        holder_session.close()

    # 2. Error inside handler rolls back and releases the advisory lock cleanly.
    def _failing_handler(_cutoff: datetime) -> list[CleanupRemoval]:
        raise RuntimeError("boom")

    with monkeypatch.context() as patch:
        _add_cleanup_handlers(patch, archive={"failing_test": _failing_handler})
        with pytest.raises(RuntimeError, match="boom"):
            run_cleanup_once()

    # Lock is free immediately after the failed run.
    def _mock_truck_cleanup(_cutoff: datetime) -> list[CleanupRemoval]:
        return [
            CleanupRemoval(
                action="truck.removed_for_good",
                record_type="truck",
                record_id="77",
                company_id=None,
                details={"plate": "OLD-90D"},
            )
        ]

    def _mock_prune(_now: datetime) -> int:
        return 3

    with monkeypatch.context() as patch:
        _add_cleanup_handlers(
            patch,
            archive={"test_trucks": _mock_truck_cleanup},
            pruning={"test_prune": _mock_prune},
        )
        assert cli.main(["clean-up"]) == 0
        captured = capsys.readouterr()
        assert '"acquired_lock":true' in captured.out
        assert '"test_trucks":1' in captured.out
        assert '"test_prune":3' in captured.out

    # Removal was logged to activity_log with admin_id=NULL and valid hash chain.
    chain = ServiceContainer.postgres(db_session).activity.verify_log_chain()
    assert chain.ok is True
    assert chain.row_count == 1
    rows = list(PostgresActivityRepository(db_session).iter_entries_ordered())
    assert rows[0].action == "truck.removed_for_good"
    assert rows[0].admin_id is None
    assert rows[0].record_id == "77"


def test_lifespan_starts_and_stops_cleanup_scheduler_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FastAPI lifespan starts CleanupScheduler when enabled and stops it cleanly on shutdown."""
    monkeypatch.setenv("ENABLE_CLEANUP_THREAD", "true")
    get_settings.cache_clear()

    test_app = create_app()
    with TestClient(test_app) as test_client:
        scheduler = test_app.state.cleanup_scheduler
        assert isinstance(scheduler, CleanupScheduler)
        assert scheduler.is_running is True
        response = test_client.get("/openapi.json")
        assert response.status_code == 200

    assert scheduler.is_running is False
