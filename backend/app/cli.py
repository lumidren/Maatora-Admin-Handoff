"""Backend administrative CLI entry point wired via Dependency Injection (tdrs/T008).

Subcommands:
- ``create-admin``
- ``set-password``
- ``deactivate-admin``
- ``check-log-chain``
- ``clean-up``
"""

import argparse
import getpass
import json
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager

from app.core.database import get_session_factory
from app.core.errors import AppError
from app.core.settings import get_settings
from app.services.container import ServiceContainer, get_default_inmemory_store


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level ``python -m app.cli`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Maatora Admin Dashboard backend management commands.",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p_create = sub.add_parser("create-admin", help="Create a new admin user")
    p_create.add_argument("--full-name", required=True, help="Admin full name (1-100 chars)")
    p_create.add_argument("--email", required=True, help="Admin email address")
    p_create.add_argument(
        "--password",
        default=None,
        help="Password (if omitted, prompted securely without echo)",
    )

    p_pw = sub.add_parser("set-password", help="Change an existing admin's password")
    p_pw.add_argument("--email", required=True, help="Admin email address")
    p_pw.add_argument(
        "--password",
        default=None,
        help="New password (if omitted, prompted securely without echo)",
    )

    p_deact = sub.add_parser("deactivate-admin", help="Deactivate an admin account")
    p_deact.add_argument("--email", required=True, help="Admin email address")

    sub.add_parser("check-log-chain", help="Verify the SHA-256 activity log hash chain")
    sub.add_parser("clean-up", help="Purge 90-day archived records and expired revoked tokens")

    return parser


@contextmanager
def _resolve_container(
    injected: ServiceContainer | None,
) -> Generator[ServiceContainer]:
    if injected is not None:
        yield injected
        return
    settings = get_settings()
    if settings.repo_backend == "inmemory":
        yield ServiceContainer.in_memory(get_default_inmemory_store())
        return
    session = get_session_factory()()
    try:
        yield ServiceContainer.postgres(session)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _prompt_password(raw_password: str | None) -> str:
    if raw_password is not None:
        return raw_password
    return getpass.getpass("Password: ")


def main(
    argv: Sequence[str] | None = None,
    *,
    container: ServiceContainer | None = None,
) -> int:
    """CLI entry point returning a POSIX exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command is None:
        parser.print_help()
        return 0

    try:
        with _resolve_container(container) as svc:
            if args.command == "create-admin":
                password = _prompt_password(args.password)
                admin = svc.auth.create_admin(
                    full_name=args.full_name,
                    email=args.email,
                    password=password,
                )
                print(
                    json.dumps({"id": admin.id, "full_name": admin.full_name, "email": admin.email})
                )
                return 0

            if args.command == "set-password":
                password = _prompt_password(args.password)
                admin = svc.auth.set_password(email=args.email, new_password=password)
                print(json.dumps({"id": admin.id, "email": admin.email, "password_updated": True}))
                return 0

            if args.command == "deactivate-admin":
                admin = svc.auth.deactivate_admin(email=args.email)
                print(json.dumps({"id": admin.id, "email": admin.email, "is_active": False}))
                return 0

            if args.command == "check-log-chain":
                result = svc.activity.verify_log_chain()
                print(result.model_dump_json())
                return 0 if result.ok else 1

            if args.command == "clean-up":
                summary = svc.cleanup.run_cleanup()
                print(summary.model_dump_json())
                return 0

            parser.print_help()
            return 2
    except (AppError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
