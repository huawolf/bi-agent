"""Stable application errors exposed by bi-agent APIs."""


class BiAgentError(Exception):
    """Base error with a stable code and HTTP status."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class NotFoundError(BiAgentError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message, status_code=404)


class ConflictError(BiAgentError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message, status_code=409)


class QueryExecutionError(BiAgentError):
    def __init__(self, message: str) -> None:
        super().__init__("query_execution_failed", message, status_code=400)


class UnauthorizedError(BiAgentError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message, status_code=401)


class UnsupportedCapabilityError(BiAgentError):
    def __init__(self, message: str) -> None:
        super().__init__("unsupported_capability", message, status_code=422)
