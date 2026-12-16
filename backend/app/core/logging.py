"""Structured JSON-lines stdout request logging (prevents CRLF injection, never logs secrets)."""

import json
import logging
import sys
from datetime import UTC, datetime


def _build_request_logger() -> logging.Logger:
    logger = logging.getLogger("maatora.request")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


REQUEST_LOGGER = _build_request_logger()


def log_request(
    *,
    method: str,
    path: str,
    status: int,
    duration_ms: float,
    admin_id: int | None = None,
) -> None:
    """Emit one JSON-lines request log entry without headers, cookies, tokens, or bodies."""
    entry = {
        "ts": datetime.now(tz=UTC).isoformat(),
        "method": method,
        "path": path,
        "status": status,
        "duration_ms": round(duration_ms, 2),
        "admin_id": admin_id,
    }
    REQUEST_LOGGER.info(json.dumps(entry, separators=(",", ":")))
