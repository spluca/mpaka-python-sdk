from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
import unittest
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from mpaka import (  # noqa: E402
    ApiError,
    AuthenticationError,
    ExecutionStatus,
    MpakaClient,
    MpakaTimeoutError,
    QuotaError,
    ValidationError,
)


def run(awaitable: Any) -> Any:
    return asyncio.run(awaitable)


@dataclass
class Reply:
    status: int
    body: dict[str, Any]
    request_id: str | None = None
    delay: float = 0
    headers: dict[str, str] | None = None


def execution(status: str = "queued", **fields: Any) -> dict[str, Any]:
    return {
        "id": "exec-1",
        "status": status,
        "language": "python",
        "timeout_ms": 3000,
        "memory_mb": 128,
        "vcpu_count": 1,
        "created_at": "2026-01-01T00:00:00Z",
        "finished_at": None,
        "stdout": "",
        "stderr": "",
        "exit_code": None,
        "mode": "mock_no_code_execution",
        **fields,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        pass

    def do_GET(self) -> None:
        self._reply()

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(size) if size else b""
        self.server.requests.append(
            {
                "method": "POST",
                "path": self.path,
                "headers": dict(self.headers.items()),
                "body": json.loads(raw_body) if raw_body else None,
            }
        )
        self._reply(recorded=True)

    def _reply(self, recorded: bool = False) -> None:
        if not recorded:
            self.server.requests.append(
                {
                    "method": "GET",
                    "path": self.path,
                    "headers": dict(self.headers.items()),
                    "body": None,
                }
            )
        replies = self.server.replies.get(
            f"{self.command}:{self.path}", self.server.replies.get(self.path, [])
        )
        reply = replies.pop(0) if len(replies) > 1 else (replies[0] if replies else None)
        if reply is None:
            reply = Reply(404, {"error": {"code": "not_found", "message": "missing"}})
        if reply.delay:
            time.sleep(reply.delay)
        payload = json.dumps(reply.body).encode()
        self.send_response(reply.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        if reply.request_id:
            self.send_header("x-request-id", reply.request_id)
        for key, value in (reply.headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    def handle_error(self, *_: Any) -> None:
        pass


class FakeApi:
    def __init__(self) -> None:
        self.server = QuietThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.replies = {}
        self.server.requests = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = MpakaClient("test-secret", base_url=self.url, timeout=1, retries=1)

    @property
    def url(self) -> str:
        host, port = self.server.server_address
        return f"http://{host}:{port}/"

    def add(self, path: str, *replies: Reply, method: str | None = None) -> None:
        key = f"{method}:{path}" if method else path
        self.server.replies[key] = list(replies)

    def close(self) -> None:
        self.client.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=1)


class ClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeApi()

    def tearDown(self) -> None:
        self.api.close()

    def test_default_base_url_is_canonical(self) -> None:
        client = MpakaClient("secret")
        try:
            self.assertEqual(client.base_url, "https://api.mpaka.dev")
            self.assertNotIn("secret", repr(client))
        finally:
            client.close()

    def test_submit_serializes_each_language_with_bearer_and_idempotency(self) -> None:
        for language in ("python", "javascript", "typescript"):
            with self.subTest(language=language):
                self.api.add("/v1/executions", Reply(202, execution(language=language)))
                options = (
                    {"timeout_ms": 1250, "memory_profile": "standard", "cpu_profile": "high_cpu"}
                    if language == "python"
                    else {"timeout_ms": 1250, "memory_mb": 256, "vcpu_count": 2}
                )
                result = run(
                    self.api.client.submit(
                        "print(1)",
                        language=language,
                        idempotency_key="retry-same",
                        **options,
                    )
                )
                request = self.api.server.requests[-1]
                self.assertEqual(request["path"], "/v1/executions")
                self.assertEqual(request["headers"]["Authorization"], "Bearer test-secret")
                self.assertEqual(request["headers"]["Idempotency-Key"], "retry-same")
                self.assertEqual(request["body"]["language"], language)
                self.assertEqual(request["body"]["timeout_ms"], 1250)
                if language == "python":
                    self.assertEqual(request["body"]["cpu_profile"], "high_cpu")
                else:
                    self.assertEqual(request["body"]["memory_mb"], 256)
                    self.assertEqual(request["body"]["vcpu_count"], 2)
                self.assertEqual(result.language, language)

    def test_submit_retries_transient_response_with_same_idempotency_key(self) -> None:
        self.api.add(
            "/v1/executions",
            Reply(503, {"error": {"code": "queue_busy", "message": "try again"}}),
            Reply(202, execution()),
        )
        run(self.api.client.submit("print(1)", idempotency_key="stable-key"))
        requests = self.api.server.requests
        self.assertEqual(len(requests), 2)
        self.assertEqual(
            [request["headers"]["Idempotency-Key"] for request in requests],
            ["stable-key", "stable-key"],
        )

    def test_safe_get_retries_transient_response(self) -> None:
        self.api.add(
            "/v1/executions/exec-1",
            Reply(503, {"error": {"code": "busy", "message": "retry"}}),
            Reply(200, execution("running")),
        )
        result = run(self.api.client.get_execution("exec-1"))
        self.assertEqual(result.status, ExecutionStatus.RUNNING)
        self.assertEqual(len(self.api.server.requests), 2)

    def test_wait_stops_on_terminal_state_and_preserves_output(self) -> None:
        self.api.add(
            "/v1/executions/exec-1",
            Reply(200, execution("running")),
            Reply(200, execution("completed", stdout="done", exit_code=0)),
        )
        result = run(
            self.api.client.wait_for_execution("exec-1", timeout=1, poll_interval=0.001)
        )
        self.assertEqual(result.status, ExecutionStatus.COMPLETED)
        self.assertEqual(result.stdout, "done")
        self.assertEqual(len(self.api.server.requests), 2)

    def test_wait_returns_for_each_execution_terminal_state(self) -> None:
        for status in ("failed", "timed_out", "cancelled"):
            with self.subTest(status=status):
                self.api.add("/v1/executions/exec-1", Reply(200, execution(status)))
                result = run(
                    self.api.client.wait_for_execution("exec-1", timeout=1, poll_interval=0.001)
                )
                self.assertEqual(result.status.value, status)

    def test_list_execution_returns_typed_page_and_filters(self) -> None:
        self.api.add(
            "/v1/executions?page=2&page_size=5&status=completed&language=python&q=hello&created_on=2026-01-01",
            Reply(200, {"items": [], "page": 2, "page_size": 5, "total": 0, "has_next": False}),
        )
        page = run(
            self.api.client.list_executions(
                page=2,
                page_size=5,
                status=ExecutionStatus.COMPLETED,
                language="python",
                query="hello",
                created_on="2026-01-01",
            )
        )
        self.assertEqual((page.page, page.page_size, page.total, page.has_next), (2, 5, 0, False))

    def test_environment_get_list_and_wait_use_public_routes(self) -> None:
        item = {
            "id": "env-python",
            "language": "python",
            "status": "ready",
            "requirements": ["requests==2.32.3"],
            "package_json": None,
            "package_lock": None,
            "artifact_sha256": "abc",
            "artifact_size_bytes": 10,
            "resolved_digest": "sha256:abc",
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        }
        self.api.add("/v1/environments/env-python", Reply(200, item))
        self.api.add("/v1/environments", Reply(200, {
            "items": [item], "page": 1, "page_size": 25, "total": 1, "has_next": False
        }), method="GET")
        self.api.add("/v1/environments", Reply(202, {**item, "id": "env-wait"}), method="POST")
        self.api.add("/v1/environments/env-wait", Reply(200, {**item, "id": "env-wait", "status": "building"}), Reply(200, {**item, "id": "env-wait", "status": "ready"}))

        self.assertEqual(run(self.api.client.get_environment("env-python")).requirements, ("requests==2.32.3",))
        page = run(self.api.client.list_environments())
        self.assertEqual(page.items[0].id, "env-python")
        ready = run(self.api.client.wait_for_environment("env-wait", timeout=1, poll_interval=0.001))
        self.assertEqual(ready.status.value, "ready")

    def test_environment_wait_returns_failed_as_terminal(self) -> None:
        item = {
            "id": "env-failed", "language": "python", "status": "failed", "requirements": [],
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
        }
        self.api.add("/v1/environments/env-failed", Reply(200, item))
        result = run(self.api.client.wait_for_environment("env-failed", timeout=1, poll_interval=0.001))
        self.assertEqual(result.status.value, "failed")

    def test_limits_and_quota_are_typed_and_expose_enabled_languages(self) -> None:
        limits = {
            "language": "python", "supported_languages": ["python", "javascript", "typescript"],
            "enabled_languages": ["python"], "max_code_bytes": 16384, "min_timeout_ms": 100,
            "max_timeout_ms": 10000, "default_timeout_ms": 3000, "min_memory_mb": 32,
            "max_memory_mb": 512, "default_memory_mb": 128, "guest_memory_profiles": ["standard", "high_memory"],
            "guest_cpu_profiles": ["standard", "high_cpu"], "min_vcpu_count": 1,
            "max_vcpu_count": 2, "default_vcpu_count": 1,
        }
        self.api.add("/v1/limits", Reply(200, limits))
        self.api.add("/v1/quota", Reply(200, {"used_units": 2, "limit_units": 100, "active_count": 1, "active_limit": 3}))
        self.assertEqual(run(self.api.client.get_limits()).enabled_languages, ("python",))
        self.assertEqual(run(self.api.client.get_quota()).active_limit, 3)

    def test_connection_failure_is_distinct_from_api_errors(self) -> None:
        client = MpakaClient("secret", base_url="http://127.0.0.1:1", timeout=0.05, retries=0)
        try:
            from mpaka import NetworkError

            with self.assertRaises(NetworkError):
                run(client.get_execution("exec-1"))
        finally:
            client.close()

    def test_api_key_is_not_forwarded_through_redirects(self) -> None:
        self.api.add(
            "/v1/executions/exec-1",
            Reply(302, {}, headers={"Location": f"{self.api.url}redirect-target"}),
        )
        with self.assertRaises(ApiError):
            run(self.api.client.get_execution("exec-1"))
        self.assertEqual(len(self.api.server.requests), 1)

    def test_wait_deadline_includes_slow_http_response(self) -> None:
        self.api.add("/v1/executions/exec-1", Reply(200, execution("running"), delay=0.1))

        async def measure_wait() -> float:
            started = time.monotonic()
            with self.assertRaises(MpakaTimeoutError):
                await self.api.client.wait_for_execution(
                    "exec-1", timeout=0.02, poll_interval=0.001
                )
            return time.monotonic() - started

        self.assertLess(run(measure_wait()), 0.08)

    def test_cancel_posts_to_cancel_route_and_returns_updated_execution(self) -> None:
        self.api.add("/v1/executions/exec-1/cancel", Reply(200, execution("cancelled")))
        result = run(self.api.client.cancel_execution("exec-1"))
        self.assertEqual(self.api.server.requests[-1]["path"], "/v1/executions/exec-1/cancel")
        self.assertEqual(result.status, ExecutionStatus.CANCELLED)

    def test_errors_keep_status_code_and_request_id_without_secret(self) -> None:
        self.api.add(
            "/v1/executions",
            Reply(
                401,
                {"error": {"code": "invalid_api_key", "message": "credential test-secret rejected"}},
                request_id="request-123",
            ),
        )
        with self.assertRaises(AuthenticationError) as raised:
            run(self.api.client.submit("pass", idempotency_key="key-1"))
        error = raised.exception
        self.assertEqual((error.status_code, error.code, error.request_id), (401, "invalid_api_key", "request-123"))
        self.assertNotIn("test-secret", str(error))

    def test_validation_and_quota_errors_have_distinct_types(self) -> None:
        cases = ((400, ValidationError), (429, QuotaError))
        for status, expected_type in cases:
            with self.subTest(status=status):
                self.api.add(
                    "/v1/executions",
                    Reply(status, {"error": {"code": "rejected", "message": "not accepted"}}),
                )
                with self.assertRaises(expected_type) as raised:
                    run(self.api.client.submit("pass", idempotency_key="key-1"))
                self.assertIsInstance(raised.exception, ApiError)
                self.assertEqual(raised.exception.status_code, status)

    def test_api_error_redacts_secret_from_all_server_metadata(self) -> None:
        self.api.add(
            "/v1/executions",
            Reply(403, {
                "error": {"code": "test-secret", "message": "server echoed test-secret"},
                "request_id": "test-secret",
            }),
        )
        with self.assertRaises(ApiError) as raised:
            run(self.api.client.submit("pass", idempotency_key="key-1"))
        self.assertEqual(raised.exception.code, "[REDACTED]")
        self.assertEqual(raised.exception.request_id, "[REDACTED]")
        self.assertNotIn("test-secret", str(raised.exception))

    def test_node_environment_is_reused_by_javascript_and_typescript(self) -> None:
        environment = {
            "id": "env-node",
            "language": "node",
            "status": "ready",
            "requirements": [],
            "package_json": {"name": "demo", "version": "1.0.0"},
            "package_lock": {"name": "demo", "version": "1.0.0", "lockfileVersion": 3, "packages": {}},
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        }
        self.api.add("/v1/environments", Reply(202, environment))
        created = run(
            self.api.client.create_environment(
                language="node",
                package_json=environment["package_json"],
                package_lock=environment["package_lock"],
                idempotency_key="env-key",
            )
        )
        self.assertEqual(created.id, "env-node")
        for language in ("javascript", "typescript"):
            self.api.add("/v1/executions", Reply(202, execution(language=language)))
            run(
                self.api.client.submit(
                    "console.log(1)",
                    language=language,
                    environment_id=created.id,
                    idempotency_key=f"job-{language}",
                )
            )
            self.assertEqual(self.api.server.requests[-1]["body"]["environment_id"], "env-node")


if __name__ == "__main__":
    unittest.main()
