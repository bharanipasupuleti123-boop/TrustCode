# Production readiness checklist

Review date: 2026-12-22. Statuses describe the checked-in code and the
environment inspected during this review. `PARTIALLY IMPLEMENTED` includes
controls that exist but still have a verified gap or an environment-dependent
condition.

| Area | Status | Verified state and remaining work |
|---|---|---|
| Backend security | PARTIALLY IMPLEMENTED | Validation, request caps, report ID checks, optional bearer auth, and sanitized unexpected-error logging exist. Authentication is disabled unless `TRUSTCODE_API_TOKEN` is set; the token is shared and has no user roles. |
| Frontend security | PARTIALLY IMPLEMENTED | Backend token is kept in memory and source code is not stored in local storage. Theme and report metadata are stored locally. Browser security headers such as CSP must be configured at the frontend host. |
| Frontend reliability | PARTIALLY IMPLEMENTED | Submission controls prevent repeated clicks while a run is active, stale result state is cleared before submission, and API timeouts/network errors are surfaced. The 2.5 MB client-side size check serializes on the main thread and can briefly block on large inputs. |
| Environment configuration | PARTIALLY IMPLEMENTED | `.env.example` documents supported backend settings; startup validates a configured token and numeric limits. The app does not load `.env` itself, and production secrets must be supplied by the host. |
| CORS | IMPLEMENTED | Exact environment-supplied origins are supported, wildcard origins are rejected, credentials are disabled, and Netlify/local defaults are defined. Set a production-specific list without localhost. |
| API validation | IMPLEMENTED | Pydantic v2 models bound user-controlled fields, forbid extra fields, and return sanitized validation errors. Request bodies default to 2.5 MB and `TRUSTCODE_MAX_REQUEST_BYTES` allows a validated 1 to 25,000,000 byte range. There is no separate serialized-response byte ceiling. |
| Static/security analysis | PARTIALLY IMPLEMENTED | AST syntax results and Bandit findings preserve source locations and severity; missing, timed-out, and failed scans are distinct from clean results. Findings are observations and only explicitly confirmed security evidence can affect a security requirement. Bandit remains an optional runtime dependency. |
| Evidence fusion | PARTIALLY IMPLEMENTED | Missing or insufficient evidence remains `UNKNOWN`, conflicting evidence is retained, timeouts are not contradictions, and candidate AST mappings are not proof. These rules have regression tests; the conclusions still depend on accurate requirement and evidence mappings. |
| Execution isolation | PARTIALLY IMPLEMENTED | Linux Bubblewrap worker, private namespaces and filesystem, no network, no host environment, and fail-closed `NOT_EXECUTED` behavior are implemented. It is disabled on Windows and when the API is host root. The current Windows review host cannot run it. |
| Resource limits | PARTIALLY IMPLEMENTED | Worker CPU, address-space, file-size, descriptor, process-count, output, per-test time, and aggregate time limits exist. No custom seccomp profile or host-wide cgroup quota is configured. |
| Dependency vulnerabilities | PARTIALLY IMPLEMENTED | Requirements now exclude known vulnerable FastAPI and Starlette ranges. The inspected environment still resolves FastAPI 0.135.1 and Starlette 0.52.1; it must be rebuilt from the updated constraints. `pip-audit` was unavailable and npm registry access failed, so a full audit is pending. |
| Logging | IMPLEMENTED | Unexpected API errors produce a JSON event without exception text, submitted input, URL, or traceback. Analyzer data may contain user source and remains in API responses/reports. |
| Error handling | IMPLEMENTED | Validation and unexpected API failures have consistent responses. Pipeline analyzers report timeouts/failures separately and continue when possible. Worker unavailability does not trigger host execution. |
| Backend reliability | PARTIALLY IMPLEMENTED | Analysis stages are isolated from one another and verification concurrency is bounded per process. There is no shared quota across instances, persistent job queue, or production worker host in this review environment. |
| Automated tests | PARTIALLY IMPLEMENTED | Backend and frontend suites cover validation, worker failures, evidence conflicts, and sanitized errors. Linux sandbox integration tests are skipped when Bubblewrap is unavailable; dependency audits are not part of the current test run. |
| Database handling | NOT APPLICABLE | The application has no database. Reports and analysis lookup use local files and process memory. |
| Deployment readiness | NOT IMPLEMENTED | Public deployment is blocked until dependencies are installed from the patched manifest, token authentication is configured, production CORS is set, and a non-root Linux worker host passes the live sandbox health probe. |

## Required checks before public deployment

1. Build a clean backend environment from `backend/requirements.txt`; verify
   Python is at least 3.11, FastAPI is at least 0.163.2, and Starlette is at
   least 1.6.
2. Run `pip-audit` and `npm audit` against the resolved deployment dependency
   sets and resolve or document every finding.
3. Set a random `TRUSTCODE_API_TOKEN` with at least 32 characters and keep it
   only in the backend host's secret manager.
4. Set `TRUSTCODE_CORS_ORIGINS` to the exact production frontend origin(s).
5. Run the API under a dedicated non-root account on Linux, verify
   `/api/v1/health` reports `code_execution.enabled: true`, and exercise worker
   timeout, output, failure, and cleanup behavior in that isolation.
6. Put the API behind HTTPS, request/header limits, and a shared rate limiter
   when running multiple processes or instances. Configure browser security
   headers at the frontend host.
7. Restrict access to `TRUSTCODE_REPORT_DIR` and define report retention and
   deletion expectations for submitted source and results.

Public deployment without bearer authentication is not protected against
unauthenticated request and resource abuse. CORS does not change that. A
successful sandbox health probe confirms that the configured probe worked; it
does not establish that the kernel or isolation boundary is free of escape
vulnerabilities.
