"""Domain errors raised by API v1 services.

Routes let them bubble to the application exception handler, which renders them
as ``{"detail": ...}`` with the matching HTTP status code.
"""


class ServiceError(Exception):
    """Base class for errors mapped to an HTTP response."""

    status_code: int = 400

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class InvalidRequestError(ServiceError):
    status_code = 400


class UnsupportedMediaTypeError(ServiceError):
    status_code = 415


class NotFoundError(ServiceError):
    status_code = 404


class ConflictError(ServiceError):
    status_code = 409


class UnprocessableError(ServiceError):
    status_code = 422


class InternalError(ServiceError):
    status_code = 500


class BatchNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("Batch not found")


class TaskNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("Task not found")
