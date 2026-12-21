"""Admin CLI on the in-memory backend: every command, the chain check and the failure codes."""

import io
import json

import pytest

from app import cli
from app.repositories.inmemory.store import InMemoryStore


def _stdin(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def test_cli_admin_lifecycle_chain_check_and_cleanup(
    store: InMemoryStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """create-admin, set-password, deactivate-admin, check-log-chain and clean-up all work."""
    _stdin(monkeypatch, "CliPassword123\n")
    args = ["create-admin", "--email", "cli@maatora.com", "--full-name", "CLI Admin"]
    assert cli.main([*args, "--password-stdin"]) == 0
    created = capsys.readouterr().out
    assert "email=cli@maatora.com" in created
    assert "CliPassword123" not in created

    _stdin(monkeypatch, "NewCliPass456\n")
    assert cli.main(["set-password", "--email", "cli@maatora.com", "--password-stdin"]) == 0
    assert "Updated password" in capsys.readouterr().out

    assert cli.main(["deactivate-admin", "--email", "cli@maatora.com"]) == 0
    assert "Deactivated admin" in capsys.readouterr().out
    admin = next(iter(store.admin_users.values()))
    assert admin.is_active is False

    assert cli.main(["check-log-chain"]) == 0
    assert capsys.readouterr().out.startswith("OK: row_count=3 ")

    # Tamper with the first row: the chain check must now fail with exit code 1.
    first = store.activity_log[min(store.activity_log)]
    first.details = {"email": "tampered@evil.example"}
    assert cli.main(["check-log-chain"]) == 1
    assert "FAILED: first_invalid_id=" in capsys.readouterr().err

    assert cli.main(["clean-up"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["acquired_lock"] is True
    assert set(summary["pruned_counts"]) == {"sign_in_attempts", "live_view_visits"}


def test_cli_returns_nonzero_on_weak_password_or_missing_admin(
    store: InMemoryStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Bad input exits 1 with an error on stderr and writes nothing."""
    _stdin(monkeypatch, "short\n")
    args = ["create-admin", "--email", "weak@maatora.com", "--full-name", "Weak Admin"]
    assert cli.main([*args, "--password-stdin"]) == 1
    assert "ERROR:" in capsys.readouterr().err
    assert store.admin_users == {}
    assert store.activity_log == {}

    assert cli.main(["deactivate-admin", "--email", "nobody@maatora.com"]) == 1
    assert "ERROR:" in capsys.readouterr().err
