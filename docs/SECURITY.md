# TrustCode security model

## Scope and threat model

TrustCode accepts natural-language requirements, Python source, and structured
test inputs from a client. The source and test inputs are untrusted. The
primary threats are arbitrary code execution, resource exhaustion, path
traversal, information disclosure through errors or logs, and abuse of public
verification endpoints.

The API process, its environment, the host filesystem, generated reports, and
the operating system are trusted. Submitted source and test data are not.
Reports may contain source excerpts, analyzer messages, and test output, so
they must be handled as user data.

## Untrusted source execution

Submitted Python is loaded by a separate worker process. On Linux, the worker
is started through Bubblewrap with private user, mount, PID, network, IPC, and
UTS namespaces. The sandbox filesystem is assembled from read-only Python and
system-library mounts, a read-only worker and source file, a bounded private
workspace, and a private temporary filesystem. The API environment and home
directory are not passed into the sandbox. Only a result file is writable back
to the API process. The worker command is assembled as an argument list and
does not invoke a shell.

The API process must run as a non-root host account. Bubblewrap's user
namespace maps its namespace identity to the caller; the sandbox probe checks
the required namespaces and the expected private writes before enabling code
execution. If the host is not Linux, the API runs as host root, Bubblewrap is
missing, or the probe fails, test cases are marked `NOT_RUN` with
`verification_status=NOT_EXECUTED`. There is no host-execution fallback.

The worker applies CPU-time, address-space, file-size, open-file, process-count,
and core-dump limits, caps captured output and serialized return values, and
has per-test and aggregate wall-clock limits. Worker process trees are
terminated and temporary directories are removed after a run. These controls
are defense in depth. Bubblewrap namespaces are not a proof against kernel
vulnerabilities; this configuration does not install a custom seccomp profile
or enforce aggregate cgroup quotas. For higher-risk public workloads, use a
separate sandbox service or microVM with a maintained kernel and hard cgroup
limits.

## API and configuration controls

- Pydantic request models reject unknown fields and bound the source,
  requirement, test-case, argument, and function-name sizes.
- Verification and extraction request bodies are limited to 2.5 MB by default
  before JSON parsing. `TRUSTCODE_MAX_REQUEST_BYTES` can set a value from 1 to
  25,000,000 bytes. Report IDs are strict random hexadecimal identifiers;
  there are no file-upload endpoints.
- Verification requests have a default limit of 30 per minute and two
  concurrent runs per server process. These limits are configurable and are
  not shared across multiple workers or instances. Put a shared rate limiter
  and request/header size limits at the production proxy when scaling.
- `TRUSTCODE_CORS_ORIGINS` is an exact comma-separated origin list. Wildcard
  origins are rejected and credentialed CORS is disabled. CORS is not
  authentication.
- If `TRUSTCODE_API_TOKEN` is set, it must contain at least 32 non-whitespace
  characters. It is checked as a bearer token for API routes other than health.
  The health endpoints are public. If the variable is unset, all API routes
  are unauthenticated. This is a single shared token, not user identity,
  authorization roles, or per-user quotas.
- Configure HTTPS at the hosting platform or reverse proxy. Do not put backend
  secrets in `VITE_*` variables; those variables are bundled into browser code.
- API authorization and cache decisions use the ASGI routing path, not a URL
  reconstructed from an untrusted `Host` header.

See [`.env.example`](../.env.example) for safe configuration placeholders.

## Errors, logs, and stored data

Request validation errors and unexpected server errors return bounded,
consistent JSON messages. Unexpected-error logs are JSON events containing the
HTTP method and exception class only; request bodies, exception messages,
URLs, and stack traces are omitted. Analyzer results can still include source
snippets and user-visible error text, so API responses and reports must be
treated as sensitive.

Reports are written beneath `TRUSTCODE_REPORT_DIR`, defaulting to
`trustcode-reports/`. The application prunes old reports after 100 are kept,
but does not encrypt them. Restrict filesystem access and choose retention
appropriate for the submitted data. The in-memory analysis lookup is process
local. Hosted ephemeral disks may lose report files on restart.

The frontend keeps the bearer token in memory only. Browser local storage
contains theme preference and a short history with project name, opaque report
and analysis IDs, status, requirement count, and score; it does not store source
code or requirements.

## Static analysis and evidence

Bandit is an optional analyzer dependency at runtime. Missing tools, timeouts,
and scanner failures are reported as unavailable or failed analysis, not as a
clean scan. Empty successful findings mean only that Bandit reported no
findings for that input. Static and security findings are observations; they
do not prove functional failure. Security evidence affects a requirement only
when the requirement is classified as security-related and the mapping is
explicitly confirmed. Conflicting mapped evidence remains `UNKNOWN` unless
distinct declared sub-scopes justify a partial verdict.

## Dependency review

`backend/requirements.txt` requires the patched FastAPI line for CVE-2026-155328
and a patched Starlette floor for current request-URL and form-parsing
advisories. The Python environment currently present during this review has
FastAPI 0.135.1 and Starlette 0.52.1, which do not satisfy the updated manifest
and must be replaced before deployment. `pip-audit` is not installed, and the
frontend `npm audit` request could not reach the npm registry in this
environment; no complete dependency audit result is available. Re-run both
audits in CI or a network-enabled build environment after resolving the
manifest. The reviewed vendor advisories are [FastAPI
GHSA-f56c-v883-vx8r](https://github.com/fastapi/fastapi/security/advisories/GHSA-f56c-v883-vx8r),
[Starlette GHSA-86qp-5c8j-p5mr](https://github.com/advisories/GHSA-86qp-5c8j-p5mr),
and [Starlette GHSA-82w8-qh3p-5jfq](https://github.com/advisories/GHSA-82w8-qh3p-5jfq).

## Deployment requirements

Before exposing the API publicly, install dependencies from the updated
manifest, configure a strong API token, restrict CORS to the deployed frontend,
run the API as a non-root account, confirm the Linux Bubblewrap health probe is
operational, and place the service behind HTTPS and proxy-level request/rate
limits. Public access without a token permits unauthenticated users to submit
source and consume analysis resources, even though code execution fails closed
when isolation is unavailable.
