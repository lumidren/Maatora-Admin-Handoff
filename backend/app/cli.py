"""Backend administrative CLI entry point (Layer 2, tdrs/T008).

Subcommands (``clean-up``, ``check-log-chain``, ``create-admin``,
``deactivate-admin``, ``set-password``) are registered incrementally in
``tasks/T002`` and ``tasks/T003``.
"""

import argparse
import sys
from collections.abc import Sequence


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level ``python -m app.cli`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Maatora Admin Dashboard backend management commands.",
    )
    parser.add_subparsers(dest="command", metavar="COMMAND")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning a POSIX exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command is None:
        parser.print_help()
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
