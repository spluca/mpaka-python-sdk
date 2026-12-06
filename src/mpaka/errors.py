"""Typed errors raised by the mPaka API client."""

from __future__ import annotations


class MpakaError(Exception):
    """Base error; API metadata is present when the server returned it."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.request_id = request_id


class ApiError(MpakaError):
    """An HTTP/API error response."""


class AuthenticationError(ApiError):
    """The API key is missing or invalid."""


class ValidationError(ApiError):
    """The request did not satisfy API validation."""


class QuotaError(ApiError):
    """A tenant quota or rate limit rejected the request."""


class NetworkError(MpakaError):
    """The API could not be reached."""


class MpakaTimeoutError(MpakaError):
    """An HTTP request or total wait deadline expired."""


class InvalidResponseError(MpakaError):
    """The API returned a response that does not match the public contract."""
