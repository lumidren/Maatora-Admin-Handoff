"""Reusable Layer-2 PDF upload validation, UUID disk streaming, and safe inline download helpers."""

import contextlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app.core.errors import FileTooLargeError, NotAPdfError, NotFoundError, ValidationFailedError
from app.core.settings import get_settings
from app.schemas.base import strip_bidi_overrides

MAX_PDF_BYTES: int = 10_485_760  # 10 MB
_CHUNK_BYTES: int = 65_536
_PDF_MAGIC: bytes = b"%PDF-"
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_DOWNLOAD_STEM_LEN: int = 116  # 120 - len(".pdf")

PDF_CSP_HEADER: str = (
    "default-src 'none'; object-src 'self'; script-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


@dataclass(frozen=True, slots=True)
class ValidatedPdfUpload:
    """Metadata and disk path of a validated PDF streamed into ``UPLOAD_DIR``."""

    file_id: UUID
    disk_path: Path
    original_name: str
    content_type: str
    size_bytes: int


def sanitize_original_name(raw_name: str | None, *, fallback: str = "document.pdf") -> str:
    """Clean an uploaded filename for DB storage (1-255 chars, strips POSIX and Windows paths)."""
    cleaned = str(strip_bidi_overrides(raw_name or "")).strip().replace("\x00", "")
    normalized_slashes = cleaned.replace("\\", "/")
    basename = normalized_slashes.rsplit("/", 1)[-1].strip()
    if not basename or basename in {".", ".."}:
        return fallback
    return basename[:255]


def sanitize_download_filename(original_name: str, *, fallback: str = "contract.pdf") -> str:
    """Restrict Content-Disposition filename strictly to ``[A-Za-z0-9._-]`` ending in .pdf."""
    sanitized = _SAFE_FILENAME_RE.sub("_", original_name)
    if sanitized.lower().endswith(".pdf"):
        sanitized = sanitized[:-4]
    stem = sanitized.lstrip("._").rstrip("_")
    if not stem:
        return fallback
    return f"{stem[:_MAX_DOWNLOAD_STEM_LEN]}.pdf"


def resolve_upload_path(file_id: UUID, *, create_dir: bool = False) -> Path:
    """Resolve ``UPLOAD_DIR/<file_id>`` and verify strict path containment."""
    upload_root = get_settings().upload_dir.resolve()
    if create_dir:
        upload_root.mkdir(parents=True, exist_ok=True)
    target = (upload_root / str(file_id)).resolve()
    if not target.is_relative_to(upload_root):
        raise ValidationFailedError("Invalid file path")
    return target


def delete_stored_file_quietly(path: Path) -> None:
    """Remove an orphaned UUID file from disk if a database transaction rolls back."""
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)


def reject_unexpected_form_fields(
    form_keys: Iterable[str],
    *,
    allowed_keys: frozenset[str],
) -> None:
    """Enforce ``extra='forbid'`` semantics on multipart/form-data fields (tdrs/T007)."""
    unexpected = sorted({str(key) for key in form_keys} - allowed_keys)
    if unexpected:
        raise ValidationFailedError(
            "Unexpected form fields",
            details=[
                {
                    "loc": ["body", field],
                    "msg": "Extra inputs are not permitted",
                    "type": "extra_forbidden",
                }
                for field in unexpected
            ],
        )


def _write_chunk(file_obj: object, chunk: bytes) -> None:
    file_obj.write(chunk)  # type: ignore[attr-defined]


async def validate_and_stream_pdf(upload: UploadFile) -> ValidatedPdfUpload:
    """Validate content-type, ``%PDF-`` magic bytes, and <= 10 MB while streaming once to disk."""
    content_type = (upload.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "application/pdf":
        raise NotAPdfError()

    file_id = uuid4()
    disk_path = await run_in_threadpool(resolve_upload_path, file_id, create_dir=True)
    total_bytes = 0
    header_buf = bytearray()

    try:
        await upload.seek(0)
        out_file = await run_in_threadpool(disk_path.open, "wb")
        try:
            while True:
                chunk = await upload.read(_CHUNK_BYTES)
                if not chunk:
                    break
                if len(header_buf) < len(_PDF_MAGIC):
                    needed = len(_PDF_MAGIC) - len(header_buf)
                    header_buf.extend(chunk[:needed])
                    if len(header_buf) == len(_PDF_MAGIC) and bytes(header_buf) != _PDF_MAGIC:
                        raise NotAPdfError()

                total_bytes += len(chunk)
                if total_bytes > MAX_PDF_BYTES:
                    raise FileTooLargeError("File exceeds the 10 MB limit")

                await run_in_threadpool(_write_chunk, out_file, chunk)
        finally:
            await run_in_threadpool(out_file.close)

        if total_bytes < len(_PDF_MAGIC) or bytes(header_buf) != _PDF_MAGIC:
            raise NotAPdfError()
    except BaseException:
        await run_in_threadpool(delete_stored_file_quietly, disk_path)
        raise

    return ValidatedPdfUpload(
        file_id=file_id,
        disk_path=disk_path,
        original_name=sanitize_original_name(upload.filename),
        content_type="application/pdf",
        size_bytes=total_bytes,
    )


def build_pdf_file_response(
    *,
    file_id: UUID,
    original_name: str,
    fallback_filename: str = "contract.pdf",
) -> FileResponse:
    """Return a hardened inline ``FileResponse`` for a stored PDF inside ``UPLOAD_DIR``."""
    disk_path = resolve_upload_path(file_id, create_dir=False)
    if not disk_path.is_file():
        raise NotFoundError("PDF file not found")

    safe_name = sanitize_download_filename(original_name, fallback=fallback_filename)
    return FileResponse(
        path=disk_path,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": PDF_CSP_HEADER,
            "Cross-Origin-Resource-Policy": "same-origin",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        },
    )
