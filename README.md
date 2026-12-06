# mPaka Python SDK

Official asynchronous Python client for the mPaka API. The package is named `mpaka-sdk` on PyPI and imported as `mpaka`.

## Install

Install the published package when available:

```bash
uv add mpaka-sdk
```

To install a local wheel:

```bash
uv pip install dist/mpaka_sdk-0.1.0-py3-none-any.whl
```

The SDK requires Python 3.11 or newer and has no runtime dependencies.

## Verify a source checkout

```bash
uv build
python -m unittest discover -s tests -v
```

The wheel build and tests were verified with Python 3.14.5 and `uv` 0.13.13.

## Configure and submit a job

Create an API key in mPaka, then load it from your environment. Do not put keys in source code or log them.

```bash
export MPAKA_API_KEY="your-key"
```

```python
import asyncio
import os
from mpaka import MpakaClient

async def main():
    async with MpakaClient(
        os.environ["MPAKA_API_KEY"],
        base_url=os.getenv("MPAKA_API_BASE_URL", "https://api.mpaka.dev"),
    ) as client:
        accepted = await client.submit(
            "print(1 + 1)",
            language="python",
            idempotency_key="job-2026-01-15-001",
        )
        print(f"Accepted {accepted.id}: {accepted.status}")

        result = await client.wait_for_execution(
            accepted.id, timeout=30, poll_interval=0.5
        )
        print(result.stdout)
        if result.status.value != "completed":
            print(result.stderr)

asyncio.run(main())
```

The default base URL is `https://api.mpaka.dev`. Pass another `base_url` for a test server or staging. Non-loopback URLs must use HTTPS. Every submission needs an idempotency key (1–128 visible ASCII characters); the client reuses that same key when safely retrying a transient submit response.

The client rejects HTTP redirects so it will not forward the bearer key to a second URL.

Use individual operations (`submit`, `get_execution`, `list_executions`, and `cancel_execution`) when you need to control polling yourself. `wait_for_execution` applies a total deadline and returns only on `completed`, `failed`, `timed_out`, or `cancelled`.

## JavaScript and TypeScript jobs

The instance may enable JavaScript and TypeScript independently of the SDK. Check `await client.get_limits()` and its `enabled_languages` field. The API accepts JavaScript and TypeScript source when the Node.js runtime is enabled. TypeScript accepts a single `.mts` file using erasable types only; syntax requiring transformation, such as enums, is rejected by Node.

```python
js = await client.submit(
    "console.log(42)", language="javascript", idempotency_key="node-js-001"
)
ts = await client.submit(
    "const answer: number = 42; console.log(answer)",
    language="typescript",
    idempotency_key="node-ts-001",
)
```

## Reusable dependency environments

### Python dependencies

Send pinned requirements when building an environment:

```python
environment = await client.create_environment(
    language="python",
    requirements=["requests==2.32.3"],
    idempotency_key="python-env-001",
)
ready = await client.wait_for_environment(environment.id, timeout=300, poll_interval=2)
job = await client.submit(
    "import requests; print(requests.__version__)",
    environment_id=ready.id,
    idempotency_key="python-env-job-001",
)
```

### Node dependencies shared by JavaScript and TypeScript

Generate a complete npm lockfile v3 locally so the API receives pinned package versions and integrity hashes:

```bash
mkdir mpaka-node-env && cd mpaka-node-env
npm init -y
npm install lodash@4.17.21 --package-lock-only
```

```python
import json

with open("package.json", encoding="utf-8") as file:
    package_json = json.load(file)
with open("package-lock.json", encoding="utf-8") as file:
    package_lock = json.load(file)

node_env = await client.create_environment(
    language="node",
    package_json=package_json,
    package_lock=package_lock,
    idempotency_key="node-env-001",
)
ready_node = await client.wait_for_environment(node_env.id, timeout=300, poll_interval=2)

js_job = await client.submit(
    "const _ = require('lodash'); console.log(_.camelCase('mPaka SDK'))",
    language="javascript",
    environment_id=ready_node.id,
    idempotency_key="node-js-env-job-001",
)
ts_job = await client.submit(
    "import _ from 'lodash'; console.log(_.camelCase('mPaka SDK'))",
    language="typescript",
    environment_id=ready_node.id,
    idempotency_key="node-ts-env-job-001",
)
```

The same ready Node environment can be selected by JavaScript and TypeScript jobs. Node execution is instance-gated, and environment creation can return `node_builder_unavailable` until the approved npm proxy is configured. Python environments use pinned requirements. Package build constraints are enforced by the API.

## Errors

```python
from mpaka import (
    ApiError,
    AuthenticationError,
    MpakaTimeoutError,
    NetworkError,
    QuotaError,
    ValidationError,
)

try:
    result = await client.submit("print('hello')", idempotency_key="example-001")
except AuthenticationError:
    # Check that MPAKA_API_KEY is valid.
    raise
except ValidationError as error:
    print(error.code, error.status_code, error.request_id)
except QuotaError as error:
    print("Rate or quota limit", error.status_code, error.request_id)
except MpakaTimeoutError:
    print("The HTTP request or total wait deadline expired")
except NetworkError:
    print("The API could not be reached")
except ApiError as error:
    print(error.code, error.status_code, error.request_id)
```

API exceptions retain `status_code`, the server's structured `code`, and `request_id` from the `x-request-id` response header when present. The SDK never includes the API key in exception text or its `repr` output.

`Execution.mode` is part of the result. A value of `mock_no_code_execution` means the submitted source was not run; the SDK does not claim that a mock is a production sandbox.

## Feature coverage

| Feature | Supported |
| --- | --- |
| Python, JavaScript, and TypeScript submission | Yes; Node languages depend on instance capability |
| Get execution status and result | Yes |
| List execution history | Yes |
| Cancel execution | Yes |
| Wait with total timeout and poll interval | Yes |
| Create, get, list, and wait for reusable environments | Yes |
| Reuse Node environment for JavaScript and TypeScript | Yes |
| Read runtime limits and tenant quota | Yes |
| Safe bounded retries | GET reads; POST only with a stable idempotency key |
| Typed auth, validation, quota, API, network, and timeout errors | Yes |

## Contract source

The SDK contract is based on RustBox revision `130004a7d5e073ea966bb1e8fc99f26da802c6a9` and cross-checked against the mPaka CLI revision `a907c5411d6409df1e898be806d68d14bc4aa314` and MCP revision `8c361d582016bc301468c6cd5cd8630adcf210a7`. The OpenAPI schema recognizes Python, JavaScript, and TypeScript, while `/v1/limits` reports which languages are enabled on a particular instance. Node environment creation can return HTTP 503 when its approved builder or npm proxy is unavailable. See the accompanying contract record for the schema hash and route details.
