"""Fixed API error codes and named domain exception hierarchy (tdrs/T003)."""

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    """Fixed OpenAPI error-code enum from tdrs/T003."""

    UNAUTHENTICATED = "UNAUTHENTICATED"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    BAD_ORIGIN = "BAD_ORIGIN"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    CONFIRM_REQUIRED = "CONFIRM_REQUIRED"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    ALREADY_BOOKED = "ALREADY_BOOKED"
    INVALID_TRANSITION = "INVALID_TRANSITION"
    NOT_IN_PROGRESS = "NOT_IN_PROGRESS"
    DEVICE_INSTALLED = "DEVICE_INSTALLED"
    EDIT_CONFLICT = "EDIT_CONFLICT"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    NOT_A_PDF = "NOT_A_PDF"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class AppError(Exception):
    """Base domain error rendered into the uniform JSON error envelope."""

    def __init__(
        self,
        *,
        status_code: int,
        code: ErrorCode,
        message: str,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class UnauthenticatedError(AppError):
    def __init__(self, message: str = "Authentication required", details: Any = None) -> None:
        super().__init__(
            status_code=401, code=ErrorCode.UNAUTHENTICATED, message=message, details=details
        )


class SessionExpiredError(AppError):
    def __init__(
        self, message: str = "Session expired. Please sign in again.", details: Any = None
    ) -> None:
        super().__init__(
            status_code=401, code=ErrorCode.SESSION_EXPIRED, message=message, details=details
        )


class BadOriginError(AppError):
    def __init__(self, message: str = "Origin check failed", details: Any = None) -> None:
        super().__init__(
            status_code=403, code=ErrorCode.BAD_ORIGIN, message=message, details=details
        )


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found", details: Any = None) -> None:
        super().__init__(
            status_code=404, code=ErrorCode.NOT_FOUND, message=message, details=details
        )


class MethodNotAllowedError(AppError):
    def __init__(self, message: str = "Method not allowed", details: Any = None) -> None:
        super().__init__(
            status_code=405, code=ErrorCode.METHOD_NOT_ALLOWED, message=message, details=details
        )


class ConfirmRequiredError(AppError):
    def __init__(self, message: str = "Confirmation required", details: Any = None) -> None:
        super().__init__(
            status_code=409, code=ErrorCode.CONFIRM_REQUIRED, message=message, details=details
        )


class AlreadyExistsError(AppError):
    def __init__(self, message: str = "Record already exists", details: Any = None) -> None:
        super().__init__(
            status_code=409, code=ErrorCode.ALREADY_EXISTS, message=message, details=details
        )


class AlreadyBookedError(AppError):
    def __init__(self, message: str = "Resource is already booked", details: Any = None) -> None:
        super().__init__(
            status_code=409, code=ErrorCode.ALREADY_BOOKED, message=message, details=details
        )


class InvalidTransitionError(AppError):
    def __init__(self, message: str = "Invalid state transition", details: Any = None) -> None:
        super().__init__(
            status_code=409, code=ErrorCode.INVALID_TRANSITION, message=message, details=details
        )


class NotInProgressError(AppError):
    def __init__(self, message: str = "Shipment is not in progress", details: Any = None) -> None:
        super().__init__(
            status_code=409, code=ErrorCode.NOT_IN_PROGRESS, message=message, details=details
        )


class DeviceInstalledError(AppError):
    def __init__(
        self, message: str = "Device is currently installed in a truck", details: Any = None
    ) -> None:
        super().__init__(
            status_code=409, code=ErrorCode.DEVICE_INSTALLED, message=message, details=details
        )


class EditConflictError(AppError):
    def __init__(
        self,
        message: str = "This record was changed by someone else. Reload and try again.",
        details: Any = None,
    ) -> None:
        super().__init__(
            status_code=409, code=ErrorCode.EDIT_CONFLICT, message=message, details=details
        )


class FileTooLargeError(AppError):
    def __init__(self, message: str = "File exceeds the 10 MB limit", details: Any = None) -> None:
        super().__init__(
            status_code=413, code=ErrorCode.FILE_TOO_LARGE, message=message, details=details
        )


class ValidationFailedError(AppError):
    def __init__(self, message: str = "Validation failed", details: Any = None) -> None:
        super().__init__(
            status_code=422, code=ErrorCode.VALIDATION_FAILED, message=message, details=details
        )


class NotAPdfError(AppError):
    def __init__(
        self, message: str = "Uploaded file must be a valid PDF", details: Any = None
    ) -> None:
        super().__init__(
            status_code=422, code=ErrorCode.NOT_A_PDF, message=message, details=details
        )


class InternalServerError(AppError):
    def __init__(self, message: str = "Internal server error", details: Any = None) -> None:
        super().__init__(
            status_code=500, code=ErrorCode.INTERNAL_ERROR, message=message, details=details
        )
