# mPaka API contract used by the SDKs

## Source revisions

| Source | Revision | Evidence |
| --- | --- | --- |
| RustBox API and domain | `130004a7d5e073ea966bb1e8fc99f26da802c6a9` | `crates/api/openapi.json`, route handlers in `crates/api/src/lib.rs`, API HTTP tests, domain status model |
| Official CLI | `a907c5411d6409df1e898be806d68d14bc4aa314` | Local checkout `/home/apardo/Projects/mpaka-cli`; request construction, polling, environment examples, OpenAPI snapshot |
| Official MCP server | `8c361d582016bc301468c6cd5cd8630adcf210a7` | Local checkout `/home/apardo/Projects/mpaka-mcp`; authenticated API client, wait logic, Node environment reuse tests |

RustBox OpenAPI snapshot SHA-256: `6a7b7bf9f6ba34934f9ffb4de206c7d6304cb64abbe00fdbeccec8c5441d1954`.

The SDKs default to `https://api.mpaka.dev`, allow an explicit base URL, and authenticate workload routes with `Authorization: Bearer <API key>`. They accept HTTPS URLs and loopback HTTP URLs for tests. The API key is supplied as a constructor argument; documentation shows loading it from `MPAKA_API_KEY`.

## Routes used

| Route | SDK behavior |
| --- | --- |
| `POST /v1/executions` | Submit code; requires `Idempotency-Key` (1–128 characters); returns HTTP 202 and an execution projection |
| `GET /v1/executions/{id}` | Read status and result fields (`stdout`, `stderr`, `exit_code`, `mode`) |
| `GET /v1/executions` | List executions with `page`, `page_size`, `status`, `language`, `q`, and `created_on` filters |
| `POST /v1/executions/{id}/cancel` | Request cancellation; SDK does not retry this mutation |
| `POST /v1/environments` | Build reusable Python or Node environment; requires `Idempotency-Key` |
| `GET /v1/environments/{id}` | Read environment build status and metadata |
| `GET /v1/environments` | List environments with `page` and `page_size` |
| `GET /v1/limits` | Read request bounds, supported languages, and instance-enabled languages |
| `GET /v1/quota` | Read tenant quota snapshot |

The HTTP implementation adds `x-request-id`; SDK errors preserve it when present. Structured API failures use `{ "error": { "code": "...", "message": "..." } }`.

## Models and terminal states

Execution responses include ID, status, language, timeout, memory and CPU limits, creation/finish timestamps, stdout, stderr, exit code, and execution `mode`. Execution lifecycle values are `queued`, `assigned`, `leased`, `provisioning`, `running`, `completed`, `failed`, `timed_out`, and `cancelled`. Terminal values are `completed`, `failed`, `timed_out`, and `cancelled`.

Environment responses carry ID, runtime language, status, dependency inputs, artifact metadata, and timestamps. Environment lifecycle values are `queued`, `building`, `ready`, and `failed`; terminal values are `ready` and `failed`.

Python environments use pinned `requirements`. Node environments use `package_json` and the complete npm lockfile v3 object. The Node package policy requires `registry.npmjs.org`, SHA-512 integrity, and no install scripts. A ready Node environment may be attached to either JavaScript or TypeScript jobs; API tests prove this reuse.

## Errors and retry rules

| HTTP/status condition | SDK error behavior |
| --- | --- |
| `401` invalid bearer key | `AuthenticationError` |
| `400`, `409`, `422` invalid input, idempotency conflict, or environment not ready | `ValidationError` |
| `429` tenant rate/concurrency/quota limit | `QuotaError` |
| Other non-2xx response | `ApiError`, preserving status, structured code, and request ID |
| Transport failure | `NetworkError` |
| HTTP request or total polling deadline | SDK timeout error |

GET requests may retry a bounded number of times after transport failure or HTTP 502/503/504. Job submission and environment creation may retry only because their API contract requires a stable idempotency key; each attempt uses the exact same key. Cancellation is not retried. Redirects are rejected so bearer credentials are not forwarded to a redirected URL. API keys are never logged or emitted in errors; returned error text/code/request IDs are redacted if the server echoes the key.

## Capabilities and discrepancies

- The schema recognizes Python, JavaScript, and TypeScript. Python is enabled by default; Node language execution requires `RUSTBOX_NODE_ENABLED`. `/v1/limits` distinguishes `supported_languages` from `enabled_languages`. SDK method availability therefore does not imply a particular instance has Node enabled.
- Node environment creation also requires the Node environment builder and approved npm proxy. OpenAPI describes `503 node_builder_unavailable` while that proxy is unavailable. The SDK does not claim that public deployment has Node environment builds ready.
- The 25 October 2026 functional beta audit in this revision describes Python-only submission, unpaginated execution listing, and the mock control-plane path. Those statements conflict with the later OpenAPI/source contract and HTTP tests in this revision, which document three languages (with Node gated), paginated execution listing, and a durable scheduled execution path. The SDK follows executable current route/schema evidence and preserves runtime-gate errors.
- The production operations guide and repository deployment instructions say the dedicated production guest runs Python through a remote Firecracker executor and must never select the mock; the functional beta audit snapshot says public real-execution admission evidence is pending. The documented host state and the audit's admission assessment are not aligned. SDKs expose the returned `mode`, make no claim about live endpoint readiness, and do not present `mock_no_code_execution` as a sandbox.
- Request ID is attached by API middleware but is not part of the OpenAPI response body schema; clients read the `x-request-id` header and tolerate a body `request_id` if a future API returns one.

Live endpoint capabilities and a production smoke check were not verified: no authorized test credential was supplied for this work.
