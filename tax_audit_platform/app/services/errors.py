"""Domain errors raised by services; the API layer maps them to HTTP status codes."""


class ServiceError(Exception):
    status_code = 500

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(ServiceError):
    status_code = 404


class ConflictError(ServiceError):
    status_code = 409


class InvalidRequestError(ServiceError):
    status_code = 422


class PayloadTooLargeError(ServiceError):
    status_code = 413


class ServiceUnavailableError(ServiceError):
    status_code = 503


class UnauthorizedError(ServiceError):
    """No firm context could be resolved (M2 §6.8)."""

    status_code = 401


class ValidationFailedError(InvalidRequestError):
    """422 with field-level ``errors`` = [{code, field, message}] (M2 §7)."""

    def __init__(self, message: str, errors: list[dict] | None = None):
        super().__init__(message)
        self.errors = errors or []


class GateFailedError(ConflictError):
    """409 carrying every failed gate check at once: [{code, message}] (M3 §9.2)."""

    def __init__(self, message: str, errors: list[dict]):
        super().__init__(message)
        self.errors = errors
