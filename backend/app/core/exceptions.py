from __future__ import annotations

from typing import Any, Optional


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found.", code: str = "NOT_FOUND") -> None:
        super().__init__(code=code, message=message, status_code=404)


class UnauthorizedError(AppError):
    def __init__(self, message: str = "Authentication required.", code: str = "UNAUTHORIZED") -> None:
        super().__init__(code=code, message=message, status_code=401)


class ForbiddenError(AppError):
    def __init__(self, message: str = "You do not have permission to perform this action.", code: str = "FORBIDDEN") -> None:
        super().__init__(code=code, message=message, status_code=403)


class ConflictError(AppError):
    def __init__(self, message: str = "Resource already exists.", code: str = "CONFLICT") -> None:
        super().__init__(code=code, message=message, status_code=409)


class ValidationAppError(AppError):
    def __init__(self, message: str, code: str = "VALIDATION_ERROR", details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class ProviderNotConfiguredError(AppError):
    def __init__(self, message: str, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(code="PROVIDER_NOT_CONFIGURED", message=message, status_code=503, details=details)


class ProviderUnavailableError(AppError):
    def __init__(
        self,
        message: str,
        code: str = "PROVIDER_UNAVAILABLE",
        details: Optional[dict[str, Any]] = None,
        status_code: int = 502,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code, details=details)


class UnsupportedCapabilityError(AppError):
    def __init__(self, message: str, code: str = "UNSUPPORTED_LANGUAGE_PAIR", details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(code=code, message=message, status_code=422, details=details)


class RateLimitError(AppError):
    def __init__(self, message: str = "Rate limit exceeded. Please wait a moment and retry.") -> None:
        super().__init__(code="RATE_LIMIT_EXCEEDED", message=message, status_code=429)
