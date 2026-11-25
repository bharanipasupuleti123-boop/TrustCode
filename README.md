# TrustCode

## FastAPI backend

Install the API dependencies and start the development server from the
repository root:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn backend.api.app:app --reload --host 127.0.0.1 --port 8000
```

Functional test execution is disabled by default because this project does not
provide an OS-level sandbox. To run only the repository's trusted local demo
code, explicitly opt in before starting the API:

```powershell
$env:TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION = "1"
python -m uvicorn backend.api.app:app --reload --host 127.0.0.1 --port 8000
```

This setting enables unsandboxed code execution; it does not make submitted
code safe. Do not use it for untrusted submissions or expose that server to
other users. After stopping the server, clear it with
`Remove-Item Env:TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION`.

Swagger UI is available at `http://127.0.0.1:8000/docs`; OpenAPI JSON is at
`http://127.0.0.1:8000/openapi.json`. Verification requests call the existing
`backend.verification.pipeline.run_pipeline` engine in a worker thread. Source
code is written to a temporary directory for the run and removed afterward.
Bandit is installed with the backend requirements so security analysis is
available on a clean installation.
Reports are stored under `trustcode-reports/` by default; set
`TRUSTCODE_REPORT_DIR` to change the location. The completed analysis lookup is
kept in process memory, while reports remain available as files. The API is
intended for trusted local development only. It binds to loopback by default;
the API also rejects non-loopback requests. This is not authentication and may
not remain a boundary behind a proxy; do not expose it to untrusted clients.

### Untrusted-code execution boundary

When explicitly enabled, functional tests execute Python in a separate worker
process, never inside the API process. The worker receives only a small
allowlist of runtime environment variables; the API's other environment
variables (including credentials) are not inherited. On Windows, a Job Object
applies a 512 MiB memory limit, a one-process limit, a CPU-time ceiling, and
kill-on-close cleanup. On POSIX, the worker applies CPU, address-space,
file-size, open-file, and core-dump limits before importing submitted code.
Wall-clock timeouts and process-tree cleanup remain enabled. When this
unsandboxed opt-in is active, the API rejects verification requests that do
not originate from a loopback client.

These are defense-in-depth limits, **not a security sandbox**. On Windows, a
standard Python worker process cannot reliably deny access to files available
to its service account or disable its network access. POSIX resource limits
also do not provide filesystem or network isolation, and a malicious process
may escape process-group cleanup. The API currently accepts source as a
validated JSON string (there is no arbitrary-path upload endpoint); request
body, field lengths, and test-case counts are bounded, and the worker always
uses a fixed submission filename. None of these controls make it safe to run
hostile submissions on a developer workstation or a server containing secrets.

For demonstrations with untrusted examples, run TrustCode in a disposable,
unprivileged VM or container with no host-home mounts, no credentials, outbound
network disabled, a read-only runtime, only the temporary job workspace
writable, and memory/CPU/process limits. Do not mount the Docker socket into
the analysis service. For production, use a dedicated sandbox service or
microVM per job, with authenticated API access, default-deny filesystem and
network policy, and external resource quotas. The current worker alone is not
production-secure.

### Routes

- `GET /api/health` — API and analyzer availability, including code-execution
  policy state.
- `POST /api/analyze` — validates requirements, Python source, optional test
  cases, explicit requirement scopes, and configuration, then returns real
  pipeline results and unique analysis and report IDs.
- `POST /api/verify` — backward-compatible alias for `/api/analyze`.
- `GET /api/analysis/{analysis_id}` — returns the completed result while this
  API process is running.
- `GET /api/reports/{report_id}` — reads the generated JSON report.
- `GET /api/reports/{report_id}/json` — downloads the JSON report.
- `GET /api/reports/{report_id}/html` — retrieves the HTML report.

Verification request example:

```json
{
  "project_name": "orders",
  "requirements": "Sort values in descending order.",
  "source_code": "def sort_values(values):\n    return sorted(values, reverse=True)\n",
  "test_cases": [
    {
      "test_id": "TEST-001",
      "requirement_id": "REQ-001",
      "function": "sort_values",
      "args": [[2, 5, 1]],
      "expected": [5, 2, 1]
    }
  ],
  "configuration": {
    "test_timeout": 5,
    "security_timeout": 30
  }
}
```

`requirement_scopes` is an optional object keyed by extracted requirement IDs,
for example `"requirement_scopes": {"REQ-001": ["create", "update"]}`.
Functional tests may specify `sub_requirement_id` alongside an explicit
`requirement_id`. These declared scopes are used by evidence fusion only when
normalized test evidence explicitly identifies a scope. AST keyword mappings
are returned as navigation hints and never count as supporting or contradicting
evidence.

The request body is capped at 2,500,000 bytes. Individual limits are 120
characters for project names, 50,000 for requirements, 1,000,000 for source
code, and 500 test cases. Test and security timeouts can be configured up to
30 and 120 seconds respectively. CORS allows `http://localhost:3000`,
`http://localhost:5173`, and `http://127.0.0.1:5173` by default; override with a comma-separated
`TRUSTCODE_CORS_ORIGINS` value. Concurrent verification capacity defaults to
two and can be changed with `TRUSTCODE_MAX_CONCURRENT_VERIFICATIONS`.

## React frontend

Start the backend as above, then open a second PowerShell window and run:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open `http://localhost:5173`. The frontend connects to
`http://127.0.0.1:8000` by default. To use a different backend, create
`frontend/.env.local` from `frontend/.env.example` and set
`VITE_API_BASE_URL` to the backend origin. The Vite development origin is
`http://localhost:5173`, which is included in the API's default CORS list.

Create a production bundle with `npm run build`; preview it with
`npm run preview`. Run frontend tests with `npm test`.

Run all unit and API tests:

```powershell
python -m pytest -q
```

### Real pipeline demonstration

On the New Verification page, choose **Load evidence demo** and submit it to
the running backend. To execute its functional cases, start the API with the
trusted-local opt-in above; without it, test cases are honestly reported as
`NOT_RUN` while static analysis and the other pipeline stages continue. The
fixture is also available at
[`frontend/examples/evidence-demo.json`](frontend/examples/evidence-demo.json).
It includes a passing total test, a user lookup with only one of two declared
scopes tested, an explicitly validated failing discount test, and an untested
customer-age requirement. The returned verdicts are produced by the real
verification pipeline; source-to-AST keyword matches do not contribute to
those verdicts. The submitted `eval` example exercises the installed Bandit
analyzer without being invoked by a functional test.

The completed-analysis lookup and recent browser history are lightweight
in-memory/localStorage state. Generated JSON and HTML reports are stored on
the backend and remain available after an API restart.