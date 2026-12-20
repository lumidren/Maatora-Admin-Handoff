"""Unit tests for backend CLI commands wired via Dependency Injection."""

import json

import pytest

from app.cli import main
from app.repositories.inmemory import InMemoryStore
from app.services.container import ServiceContainer


def test_cli_admin_lifecycle_and_chain_verification(
    store: InMemoryStore,
    container: ServiceContainer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 1. create-admin
    rc = main(
        [
            "create-admin",
            "--full-name",
            "CLI Admin",
            "--email",
            "cli@maatora.com",
            "--password",
            "CliPassword123!",
        ],
        container=container,
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["email"] == "cli@maatora.com"
    assert "CliPassword123!" not in json.dumps(out)

    # 2. set-password
    rc = main(
        [
            "set-password",
            "--email",
            "cli@maatora.com",
            "--password",
            "NewCliPass456!",
        ],
        container=container,
    )
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["password_updated"] is True

    # 3. deactivate-admin
    rc = main(["deactivate-admin", "--email", "cli@maatora.com"], container=container)
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["is_active"] is False

    # 4. check-log-chain passes when untampered
    rc = main(["check-log-chain"], container=container)
    assert rc == 0
    chain_out = json.loads(capsys.readouterr().out)
    assert chain_out["ok"] is True
    assert chain_out["row_count"] == 3

    # 5. check-log-chain exits 1 when tampered
    store.activity_logs[0] = store.activity_logs[0].model_copy(
        update={"details": {"email": "tampered@evil.example"}}
    )
    rc = main(["check-log-chain"], container=container)
    assert rc == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False

    # 6. clean-up exits 0
    rc = main(["clean-up"], container=container)
    assert rc == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["acquired_lock"] is True


def test_cli_returns_nonzero_on_invalid_password_or_missing_admin(
    container: ServiceContainer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc_bad_pw = main(
        [
            "create-admin",
            "--full-name",
            "Weak",
            "--email",
            "weak@maatora.com",
            "--password",
            "short",
        ],
        container=container,
    )
    assert rc_bad_pw == 1
    assert "Error:" in capsys.readouterr().err

    rc_missing = main(
        ["deactivate-admin", "--email", "nobody@maatora.com"],
        container=container,
    )
    assert rc_missing == 1
    assert "Error:" in capsys.readouterr().err
