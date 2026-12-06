"""Async mPaka API client implemented with Python's standard library."""

from __future__ import annotations

import asyncio
import json
import socket
import time
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .errors import (
    ApiError,
    AuthenticationError,
    InvalidResponseError,
    MpakaError,
    MpakaTimeoutError,
    NetworkError,
    QuotaError,
    ValidationError,
)
from .models import (
    Environment,
    EnvironmentPage,
    Execution,
    ExecutionPage,
    ExecutionStatus,
    RequestBounds,
    Quota,
)

Language = Literal["python", "javascript", "typescript"]
_TRANSIENT_STATUSES = {502, 503, 504}


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, *_: Any, **__: Any) -> None:
        return None


class MpakaClient:
    """Async tenant API client. Use as an async context manager or call close()."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.mpaka.dev",
        timeout: float = 15.0,
        retries: int = 2,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("api_key must not be empty")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if retries < 0:
            raise ValueError("retries must not be negative")
        parts = urlsplit(base_url)
        loopback = parts.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or (parts.scheme != "https" and not loopback)
        ):
            raise ValueError("base_url must be HTTPS, or HTTP on loopback")
        self._api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self._closed = False

    def __repr__(self) -> str:
        return (
            f"MpakaClient(base_url={self.base_url!r}, api_key='[REDACTED]', "
            f"timeout={self.timeout!r}, retries={self.retries!r})"
        )

    async def __aenter__(self) -> MpakaClient:
        return self

    async def __aexit__(self, *_: Any) -> None:
        self.close()

    def close(self) -> None:
        self._closed = True

    async def submit(
        self,
        code: str,
        *,
        language: Language = "python",
        idempotency_key: str,
        environment_id: str | None = None,
        timeout_ms: int | None = None,
        memory_profile: str | None = None,
        cpu_profile: str | None = None,
        memory_mb: int | None = None,
        vcpu_count: int | None = None,
    ) -> Execution:
        self._validate_idempotency_key(idempotency_key)
        if language not in {"python", "javascript", "typescript"}:
            raise ValueError("language must be python, javascript, or typescript")
        body: dict[str, Any] = {"language": language, "code": code}
        optional = {
            "environment_id": environment_id,
            "timeout_ms": timeout_ms,
            "memory_profile": memory_profile,
            "cpu_profile": cpu_profile,
            "memory_mb": memory_mb,
            "vcpu_count": vcpu_count,
        }
        body.update(
            {key: value for key, value in optional.items() if value is not None}
        )
        data = await self._request(
            "POST", "/v1/executions", body=body, idempotency_key=idempotency_key
        )
        return self._model(Execution.from_dict, data)

    async def get_execution(self, execution_id: str) -> Execution:
        data = await self._request(
            "GET", f"/v1/executions/{self._path_id(execution_id)}"
        )
        return self._model(Execution.from_dict, data)

    async def list_executions(
        self,
        *,
        page: int | None = None,
        page_size: int | None = None,
        status: ExecutionStatus | str | None = None,
        language: Language | None = None,
        query: str | None = None,
        created_on: str | None = None,
    ) -> ExecutionPage:
        params = {
            "page": page,
            "page_size": page_size,
            "status": status.value if isinstance(status, ExecutionStatus) else status,
            "language": language,
            "q": query,
            "created_on": created_on,
        }
        data = await self._request("GET", "/v1/executions", query=params)
        return self._model(ExecutionPage.from_dict, data)

    async def cancel_execution(self, execution_id: str) -> Execution:
        data = await self._request(
            "POST", f"/v1/executions/{self._path_id(execution_id)}/cancel"
        )
        return self._model(Execution.from_dict, data)

    async def wait_for_execution(
        self,
        execution_id: str,
        *,
        timeout: float = 30.0,
        poll_interval: float = 0.5,
    ) -> Execution:
        return await self._wait(
            lambda remaining: self._get_execution_with_timeout(execution_id, remaining),
            timeout=timeout,
            poll_interval=poll_interval,
            terminal=lambda result: result.status.is_terminal,
        )

    async def create_environment(
        self,
        *,
        idempotency_key: str,
        language: Literal["python", "node"] = "python",
        requirements: list[str] | None = None,
        package_json: dict[str, Any] | None = None,
        package_lock: dict[str, Any] | None = None,
    ) -> Environment:
        self._validate_idempotency_key(idempotency_key)
        body: dict[str, Any] = {"language": language}
        if language == "python":
            body["requirements"] = requirements or []
        elif language == "node":
            if package_json is None or package_lock is None:
                raise ValueError(
                    "Node environments require package_json and package_lock"
                )
            body.update(package_json=package_json, package_lock=package_lock)
        else:
            raise ValueError("environment language must be python or node")
        data = await self._request(
            "POST", "/v1/environments", body=body, idempotency_key=idempotency_key
        )
        return self._model(Environment.from_dict, data)

    async def get_environment(self, environment_id: str) -> Environment:
        data = await self._request(
            "GET", f"/v1/environments/{self._path_id(environment_id)}"
        )
        return self._model(Environment.from_dict, data)

    async def list_environments(
        self, *, page: int | None = None, page_size: int | None = None
    ) -> EnvironmentPage:
        data = await self._request(
            "GET", "/v1/environments", query={"page": page, "page_size": page_size}
        )
        return self._model(EnvironmentPage.from_dict, data)

    async def wait_for_environment(
        self,
        environment_id: str,
        *,
        timeout: float = 60.0,
        poll_interval: float = 1.0,
    ) -> Environment:
        return await self._wait(
            lambda remaining: self._get_environment_with_timeout(
                environment_id, remaining
            ),
            timeout=timeout,
            poll_interval=poll_interval,
            terminal=lambda result: result.status.is_terminal,
        )

    async def get_limits(self) -> RequestBounds:
        return self._model(
            RequestBounds.from_dict, await self._request("GET", "/v1/limits")
        )

    async def get_quota(self) -> Quota:
        return self._model(Quota.from_dict, await self._request("GET", "/v1/quota"))

    async def _get_execution_with_timeout(
        self, execution_id: str, remaining: float
    ) -> Execution:
        try:
            data = await asyncio.wait_for(
                self._request(
                    "GET",
                    f"/v1/executions/{self._path_id(execution_id)}",
                    timeout=remaining,
                ),
                timeout=remaining,
            )
        except TimeoutError as error:
            raise MpakaTimeoutError("mPaka wait deadline expired") from error
        return self._model(Execution.from_dict, data)

    async def _get_environment_with_timeout(
        self, environment_id: str, remaining: float
    ) -> Environment:
        try:
            data = await asyncio.wait_for(
                self._request(
                    "GET",
                    f"/v1/environments/{self._path_id(environment_id)}",
                    timeout=remaining,
                ),
                timeout=remaining,
            )
        except TimeoutError as error:
            raise MpakaTimeoutError("mPaka wait deadline expired") from error
        return self._model(Environment.from_dict, data)

    async def _wait(
        self,
        getter: Any,
        *,
        timeout: float,
        poll_interval: float,
        terminal: Any,
    ) -> Any:
        if timeout <= 0 or poll_interval <= 0:
            raise ValueError("timeout and poll_interval must be positive")
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MpakaTimeoutError("mPaka wait deadline expired")
            try:
                result = await getter(remaining)
            except TimeoutError as error:
                raise MpakaTimeoutError("mPaka wait deadline expired") from error
            if terminal(result):
                return result
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MpakaTimeoutError("mPaka wait deadline expired")
            await asyncio.sleep(min(poll_interval, remaining))

    async def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        query: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if self._closed:
            raise MpakaError("client is closed")
        url = f"{self.base_url}{path}"
        if query:
            pairs = {key: value for key, value in query.items() if value is not None}
            if pairs:
                url += "?" + urlencode(pairs)
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
            "User-Agent": "mpaka-python-sdk/0.2.0",
        }
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        can_retry = method == "GET" or (
            method == "POST" and idempotency_key is not None
        )
        retries = self.retries if can_retry else 0
        request_deadline = time.monotonic() + (
            timeout if timeout is not None else self.timeout
        )
        for attempt in range(retries + 1):
            remaining = request_deadline - time.monotonic()
            if remaining <= 0:
                raise MpakaTimeoutError("mPaka API request timed out")
            try:
                status, response_headers, payload = await asyncio.to_thread(
                    self._send,
                    Request(url, data=data, headers=headers, method=method),
                    remaining,
                )
            except MpakaTimeoutError:
                if attempt < retries:
                    continue
                raise
            except NetworkError:
                if attempt < retries:
                    continue
                raise
            if status in _TRANSIENT_STATUSES and attempt < retries:
                continue
            if not 200 <= status < 300:
                raise self._api_error(status, response_headers, payload)
            if not payload:
                return {}
            try:
                result = json.loads(payload)
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise InvalidResponseError(
                    "mPaka API returned invalid JSON",
                    status_code=status,
                    request_id=response_headers.get("x-request-id"),
                ) from error
            if not isinstance(result, dict):
                raise InvalidResponseError(
                    "mPaka API returned an invalid response",
                    status_code=status,
                    request_id=response_headers.get("x-request-id"),
                )
            return result
        raise MpakaError("mPaka request could not be completed")

    @staticmethod
    def _send(request: Request, timeout: float) -> tuple[int, dict[str, str], bytes]:
        try:
            opener = build_opener(_NoRedirectHandler())
            with opener.open(request, timeout=timeout) as response:
                return (
                    response.status,
                    {key.lower(): value for key, value in response.headers.items()},
                    response.read(),
                )
        except HTTPError as response:
            try:
                return (
                    response.code,
                    {key.lower(): value for key, value in response.headers.items()},
                    response.read(),
                )
            finally:
                response.close()
        except (socket.timeout, TimeoutError) as error:
            raise MpakaTimeoutError("mPaka API request timed out") from error
        except URLError as error:
            if isinstance(error.reason, (socket.timeout, TimeoutError)):
                raise MpakaTimeoutError("mPaka API request timed out") from error
            raise NetworkError("mPaka API could not be reached") from error
        except OSError as error:
            raise NetworkError("mPaka API could not be reached") from error

    def _api_error(
        self, status: int, headers: dict[str, str], payload: bytes
    ) -> ApiError:
        code = "http_error"
        message = f"mPaka API returned HTTP {status}"
        try:
            body = json.loads(payload)
            error = body.get("error", {})
            if isinstance(error, dict):
                code = str(error.get("code", code))
                message = str(error.get("message", message))
            request_id = headers.get("x-request-id") or body.get("request_id")
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            request_id = headers.get("x-request-id")
        if request_id is not None:
            request_id = str(request_id).replace(self._api_key, "[REDACTED]")
        error_type: type[ApiError]
        if status == 401:
            error_type = AuthenticationError
        elif status == 429:
            error_type = QuotaError
        elif status in {400, 409, 422}:
            error_type = ValidationError
        else:
            error_type = ApiError
        return error_type(
            message.replace(self._api_key, "[REDACTED]"),
            status_code=status,
            code=code.replace(self._api_key, "[REDACTED]"),
            request_id=request_id,
        )

    @staticmethod
    def _model(factory: Any, data: dict[str, Any]) -> Any:
        try:
            return factory(data)
        except (KeyError, TypeError, ValueError) as error:
            raise InvalidResponseError(
                "mPaka API response did not match the contract"
            ) from error

    @staticmethod
    def _validate_idempotency_key(key: str) -> None:
        try:
            raw = key.encode("ascii")
        except (AttributeError, UnicodeEncodeError) as error:
            raise ValueError(
                "idempotency_key must be 1 to 128 visible ASCII characters"
            ) from error
        if (
            not raw
            or len(raw) > 128
            or any(value < 0x21 or value > 0x7E for value in raw)
        ):
            raise ValueError(
                "idempotency_key must be 1 to 128 visible ASCII characters"
            )

    @staticmethod
    def _path_id(value: str) -> str:
        if not value or "/" in value or "?" in value or "#" in value:
            raise ValueError("identifier is invalid")
        return value
