"""Backend administrative CLI entry point (Layer 2, tdrs/T008).

Subcommands:
- ``check-log-chain`` (tasks/T002): verify the SHA-256 hash chain of ``activity_log``.
- ``clean-up`` (tasks/T002): run 90-day archive removals and operational pruning.
- ``create-admin`` (tasks/T003): create an active admin account.
- ``deactivate-admin`` (tasks/T003): deactivate an admin account immediately.
- ``set-password`` (tasks/T003): rotate an admin's password and invalidate older sessions.
"""

import argparse
import getpass
import json
import sys
from collections.abc import Sequence

from app.core.database import get_session_factory
from app.core.errors import AppError
from app.services import activity_service, auth_service, cleanup_service


def _read_password(*, from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Password: ")
    confirm = getpass.getpass("Confirm password: ")
    if first != confirm:
        raise ValueError("Passwords do not match")
    return first


def _cmd_check_log_chain() -> int:
    session = get_session_factory()()
    try:
        result = activity_service.verify_log_chain(session)
    finally:
        session.close()

    latest = result.latest_hash if result.latest_hash is not None else "none"
    if result.ok:
        print(f"OK: row_count={result.row_count} latest_hash={latest}")
        return 0

    print(
        f"FAILED: first_invalid_id={result.first_invalid_id} "
        f"reason={result.reason} row_count={result.row_count} latest_hash={latest}",
        file=sys.stderr,
    )
    return 1


def _cmd_clean_up() -> int:
    summary = cleanup_service.run_cleanup_once()
    print(
        json.dumps(
            {
                "acquired_lock": summary.acquired_lock,
                "removed_counts": summary.removed_counts,
                "pruned_counts": summary.pruned_counts,
            },
            separators=(",", ":"),
        )
    )
    return 0


def _cmd_create_admin(*, email: str, full_name: str, password_stdin: bool) -> int:
    session = get_session_factory()()
    try:
        password = _read_password(from_stdin=password_stdin)
        profile = auth_service.create_admin(
            session,
            full_name=full_name,
            email=email,
            password=password,
        )
        print(f"Created admin id={profile.id} email={profile.email} full_name={profile.full_name}")
        return 0
    except (AppError, ValueError) as exc:
        session.rollback()
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()


def _cmd_deactivate_admin(*, email: str) -> int:
    session = get_session_factory()()
    try:
        profile = auth_service.deactivate_admin(session, email=email)
        print(f"Deactivated admin id={profile.id} email={profile.email}")
        return 0
    except (AppError, ValueError) as exc:
        session.rollback()
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()


def _cmd_set_password(*, email: str, password_stdin: bool) -> int:
    session = get_session_factory()()
    try:
        password = _read_password(from_stdin=password_stdin)
        profile = auth_service.set_password(session, email=email, password=password)
        print(f"Updated password for admin id={profile.id} email={profile.email}")
        return 0
    except (AppError, ValueError) as exc:
        session.rollback()
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level ``python -m app.cli`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Maatora Admin Dashboard backend management commands.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    subparsers.add_parser(
        "check-log-chain",
        help="Verify the tamper-evident SHA-256 hash chain of activity_log.",
    )
    subparsers.add_parser(
        "clean-up",
        help="Run 90-day permanent archive removals and operational housekeeping pruning.",
    )

    create_parser = subparsers.add_parser(
        "create-admin",
        help="Create a new active admin account (reads password via prompt or --password-stdin).",
    )
    create_parser.add_argument("--email", required=True, help="Admin email address.")
    create_parser.add_argument("--full-name", required=True, help="Admin full name (required).")
    create_parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read password from stdin instead of interactive prompt.",
    )

    deactivate_parser = subparsers.add_parser(
        "deactivate-admin",
        help="Deactivate an admin account immediately.",
    )
    deactivate_parser.add_argument("--email", required=True, help="Admin email address.")

    set_pw_parser = subparsers.add_parser(
        "set-password",
        help="Set a new password for an admin account and invalidate older sessions.",
    )
    set_pw_parser.add_argument("--email", required=True, help="Admin email address.")
    set_pw_parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read password from stdin instead of interactive prompt.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning a POSIX exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "check-log-chain":
        return _cmd_check_log_chain()
    if args.command == "clean-up":
        return _cmd_clean_up()
    if args.command == "create-admin":
        return _cmd_create_admin(
            email=args.email,
            full_name=args.full_name,
            password_stdin=bool(args.password_stdin),
        )
    if args.command == "deactivate-admin":
        return _cmd_deactivate_admin(email=args.email)
    if args.command == "set-password":
        return _cmd_set_password(
            email=args.email,
            password_stdin=bool(args.password_stdin),
        )
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
