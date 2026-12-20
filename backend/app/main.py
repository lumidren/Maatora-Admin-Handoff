"""FastAPI application entry point (app.main:app), middlewares, and error handlers."""

import json
import re
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.actions import (
    activity_actions,
    auth_actions,
    company_actions,
    fleet_actions,
    shipment_actions,
    stock_actions,
)
from app.core.errors import AppError, ErrorCode, FileTooLargeError
from app.core.logging import log_request
from app.core.settings import get_settings
from app.schemas.base import ErrorEnvelope

MAX_JSON_BODY_BYTES = 1_048_576  # 1 MB
MAX_UPLOAD_BODY_BYTES = 10_485_760 + 65_536  # 10 MB + 64 KB multipart overhead
AUTH_COOKIE_NAME = "maatora_access_token"
SAFE_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Registered (METHOD, regex) multipart upload routes.
UPLOAD_ROUTES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("POST", re.compile(r"^/api/v1/companies/\d+/contracts$")),
    ("POST", re.compile(r"^/api/v1/purchases$")),
)

_DEFAULT_CSP = "default-src 'none'; frame-ancestors 'none'"


def _error_payload(code: ErrorCode, message: str, details: Any = None) -> dict[str, Any]:
    return {
        "error": {
            "code": code.value,
            "message": message,
            "details": details,
        }
    }


async def _send_json_error(
    send: Send,
    *,
    status_code: int,
    code: ErrorCode,
    message: str,
    details: Any = None,
) -> None:
    body = json.dumps(_error_payload(code, message, details)).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


def _get_header(scope: Scope, target: bytes) -> str | None:
    headers = scope.get("headers", [])
    for name, value in headers:
        if isinstance(name, bytes) and isinstance(value, bytes) and name.lower() == target:
            return value.decode("latin-1")
    return None


def _parse_origin(url_value: str) -> str | None:
    parsed = urlsplit(url_value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def _has_auth_cookie(cookie_header: str | None) -> bool:
    if not cookie_header:
        return False
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(cookie_header)
    except Exception:
        return False
    morsel = jar.get(AUTH_COOKIE_NAME)
    return morsel is not None and bool(morsel.value.strip())


def _has_bearer_header(auth_header: str | None) -> bool:
    if not auth_header:
        return False
    parts = auth_header.strip().split(" ", 1)
    return len(parts) == 2 and parts[0].lower() == "bearer" and bool(parts[1].strip())


def _sanitize_validation_errors(errors: Sequence[Any]) -> list[dict[str, Any]]:
    """Strip Pydantic's raw ``input`` values so secrets/passwords are never echoed back."""
    sanitized: list[dict[str, Any]] = []
    for err in errors:
        if not isinstance(err, dict):
            continue
        item: dict[str, Any] = {
            "loc": list(err.get("loc", ())),
            "msg": str(err.get("msg", "Invalid value")),
            "type": str(err.get("type", "value_error")),
        }
        ctx = err.get("ctx")
        if isinstance(ctx, dict):
            safe_ctx = {
                str(k): (v if isinstance(v, (int, float, bool, str)) else str(v))
                for k, v in ctx.items()
                if k != "input"
            }
            if safe_ctx:
                item["ctx"] = safe_ctx
        sanitized.append(item)
    return sanitized


class SecurityHeadersAndLoggingMiddleware:
    """Outermost ASGI middleware: sets security headers and emits structured request logs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 500

        async def send_with_headers(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                raw_headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                present = {name.lower() for name, _ in raw_headers}

                defaults: tuple[tuple[bytes, bytes], ...] = (
                    (b"x-frame-options", b"DENY"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", _DEFAULT_CSP.encode("ascii")),
                )
                for header_name, header_val in defaults:
                    if header_name not in present:
                        raw_headers.append((header_name, header_val))
                message = {**message, "headers": raw_headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            duration_ms = (time.perf_counter() - start) * 1000.0
            state = scope.get("state")
            admin_id: int | None = None
            if isinstance(state, dict):
                raw_admin_id = state.get("admin_id")
                if isinstance(raw_admin_id, int):
                    admin_id = raw_admin_id
            log_request(
                method=str(scope.get("method", "")),
                path=str(scope.get("path", "")),
                status=status_code,
                duration_ms=duration_ms,
                admin_id=admin_id,
            )


class CsrfOriginMiddleware:
    """Middle ASGI middleware: enforces Origin/Referer match on non-safe HTTP methods."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "")).upper()
        if method not in SAFE_HTTP_METHODS:
            expected_origin = get_settings().frontend_origin
            origin_header = _get_header(scope, b"origin")
            referer_header = _get_header(scope, b"referer")

            valid = False
            if origin_header is not None:
                valid = origin_header.strip() == expected_origin
            elif referer_header is not None:
                valid = _parse_origin(referer_header) == expected_origin

            if not valid:
                await _send_json_error(
                    send,
                    status_code=403,
                    code=ErrorCode.BAD_ORIGIN,
                    message="Origin check failed",
                )
                return

        await self.app(scope, receive, send)


class BodySizeAndUploadAuthMiddleware:
    """Innermost ASGI middleware: enforces pre-multipart body limits and upload pre-auth."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        upload_routes: Sequence[tuple[str, re.Pattern[str]]] = UPLOAD_ROUTES,
    ) -> None:
        self.app = app
        self.upload_routes = tuple(upload_routes)

    def _is_upload_route(self, method: str, path: str) -> bool:
        return any(
            method == route_method and pattern.fullmatch(path)
            for route_method, pattern in self.upload_routes
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "")).upper()
        path = str(scope.get("path", ""))
        is_upload = self._is_upload_route(method, path)

        if is_upload:
            settings = get_settings()
            cookie_ok = _has_auth_cookie(_get_header(scope, b"cookie"))
            bearer_ok = settings.allow_bearer_auth and _has_bearer_header(
                _get_header(scope, b"authorization")
            )
            if not (cookie_ok or bearer_ok):
                await _send_json_error(
                    send,
                    status_code=401,
                    code=ErrorCode.UNAUTHENTICATED,
                    message="Authentication required",
                )
                return

        max_bytes = MAX_UPLOAD_BODY_BYTES if is_upload else MAX_JSON_BODY_BYTES
        content_length_raw = _get_header(scope, b"content-length")
        if content_length_raw is not None:
            try:
                declared_length = int(content_length_raw.strip())
            except ValueError:
                declared_length = -1
            if declared_length > max_bytes:
                await _send_json_error(
                    send,
                    status_code=413,
                    code=ErrorCode.FILE_TOO_LARGE,
                    message="Request body exceeds size limit",
                )
                return

        received_bytes = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                received_bytes += len(chunk)
                if received_bytes > max_bytes:
                    raise FileTooLargeError("Request body exceeds size limit")
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except FileTooLargeError:
            if not response_started:
                await _send_json_error(
                    send,
                    status_code=413,
                    code=ErrorCode.FILE_TOO_LARGE,
                    message="Request body exceeds size limit",
                )


def _http_status_to_error_code(status_code: int) -> ErrorCode:
    mapping = {
        401: ErrorCode.UNAUTHENTICATED,
        403: ErrorCode.BAD_ORIGIN,
        404: ErrorCode.NOT_FOUND,
        405: ErrorCode.METHOD_NOT_ALLOWED,
        413: ErrorCode.FILE_TOO_LARGE,
        422: ErrorCode.VALIDATION_FAILED,
    }
    return mapping.get(status_code, ErrorCode.INTERNAL_ERROR)


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Validate runtime settings on startup and optionally seed in-memory demo data."""
    settings = get_settings()
    if settings.repo_backend == "inmemory" and settings.seed_demo_data:
        from app.services.container import ServiceContainer, get_default_inmemory_store
        from app.services.demo_seed import seed_inmemory_demo

        seed_inmemory_demo(ServiceContainer.in_memory(get_default_inmemory_store()))
    yield


def create_app(
    *,
    upload_routes: Sequence[tuple[str, re.Pattern[str]]] = UPLOAD_ROUTES,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    application = FastAPI(
        title="Maatora Admin Dashboard API",
        version="0.1.0",
        lifespan=_lifespan,
    )

    # Added innermost -> outermost so execution order is:
    # 1. SecurityHeadersAndLoggingMiddleware
    # 2. CsrfOriginMiddleware
    # 3. BodySizeAndUploadAuthMiddleware
    application.add_middleware(BodySizeAndUploadAuthMiddleware, upload_routes=upload_routes)
    application.add_middleware(CsrfOriginMiddleware)
    application.add_middleware(SecurityHeadersAndLoggingMiddleware)

    @application.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.code, exc.message, exc.details),
        )

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _http_status_to_error_code(exc.status_code)
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        headers = dict(exc.headers) if exc.headers else None
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(code, message),
            headers=headers,
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                ErrorCode.VALIDATION_FAILED,
                "Validation failed",
                _sanitize_validation_errors(exc.errors()),
            ),
        )

    @application.exception_handler(ValidationError)
    async def handle_pydantic_validation_error(
        _request: Request, exc: ValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                ErrorCode.VALIDATION_FAILED,
                "Validation failed",
                _sanitize_validation_errors(exc.errors()),
            ),
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content=_error_payload(ErrorCode.INTERNAL_ERROR, "Internal server error"),
        )

    def custom_openapi() -> dict[str, Any]:
        if application.openapi_schema:
            return application.openapi_schema
        schema = get_openapi(
            title=application.title,
            version=application.version,
            routes=application.routes,
        )
        components = schema.setdefault("components", {})
        schemas = components.setdefault("schemas", {})
        envelope_schema = ErrorEnvelope.model_json_schema(
            ref_template="#/components/schemas/{model}"
        )
        defs = envelope_schema.pop("$defs", {})
        for def_name, def_body in defs.items():
            schemas.setdefault(def_name, def_body)
        schemas.setdefault("ErrorEnvelope", envelope_schema)
        application.openapi_schema = schema
        return schema

    application.include_router(auth_actions.router)
    application.include_router(activity_actions.router)
    application.include_router(company_actions.router)
    application.include_router(fleet_actions.router)
    application.include_router(stock_actions.router)
    application.include_router(shipment_actions.router)

    application.openapi = custom_openapi  # type: ignore[method-assign]
    return application


app = create_app()
