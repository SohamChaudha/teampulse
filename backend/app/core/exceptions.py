"""Domain exceptions and consistent FastAPI exception handlers."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base domain error mapped to a safe HTTP status code."""

    def __init__(self, message: str, status_code: int = 400, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.headers = headers or {}


class AuthenticationError(AppError):
    """Raised when credentials, tokens, or sessions are invalid or expired."""

    def __init__(self, message: str = "Authentication required or session expired."):
        super().__init__(message=message, status_code=401)


class AuthorizationError(AppError):
    """Raised when the authenticated user lacks permission for an operation or resource."""

    def __init__(self, message: str = "You do not have permission to perform this action."):
        super().__init__(message=message, status_code=403)


class NotFoundError(AppError):
    """Raised when a requested domain resource does not exist."""

    def __init__(self, message: str = "Requested resource not found."):
        super().__init__(message=message, status_code=404)


class ConflictError(AppError):
    """Raised on uniqueness conflicts such as duplicate email or jersey number."""

    def __init__(self, message: str = "Resource conflict."):
        super().__init__(message=message, status_code=409)


class ValidationDomainError(AppError):
    """Raised on domain validation errors."""

    def __init__(self, message: str = "Invalid input data."):
        super().__init__(message=message, status_code=422)


class RateLimitError(AppError):
    """Raised when rate-limit or brute-force thresholds are exceeded."""

    def __init__(self, message: str = "Too many attempts. Please try again later.", retry_after: int = 60):
        super().__init__(
            message=message,
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )


class ServiceUnavailableError(AppError):
    """Raised when an external AI provider or dependency is not configured or unreachable."""

    def __init__(self, message: str = "Service is temporarily unavailable."):
        super().__init__(message=message, status_code=503)


class GatewayTimeoutError(AppError):
    """Raised when an upstream AI execution exceeds the configured time budget."""

    def __init__(self, message: str = "AI assistant request timed out. Please try again."):
        super().__init__(message=message, status_code=504)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach safe, consistent exception handlers to the FastAPI application."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message},
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "loc": [str(part) for part in err.get("loc", [])],
                "msg": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"detail": "Validation failed.", "errors": errors},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, _exc: Exception) -> JSONResponse:
        # Never expose internal tracebacks or database errors to clients.
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error."},
        )
