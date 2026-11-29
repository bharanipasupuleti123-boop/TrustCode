# TrustCode

## FastAPI backend

Install the API dependencies and start the development server from the
repository root:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn backend.api.app:app --reload --host 127.0.0.1 --port 8000
```

Functional test execution is enabled only on Linux hosts with Bubblewrap
(`bwrap`) available, a Python runtime under `/usr`, and the TrustCode
installation outside `/usr`. On other platforms or when Bubblewrap is
unavailable, test cases are reported as `NOT_RUN`; analysis continues without
executing submitted code. Installing Bubblewrap is an operating-system setup
step, not a Python dependency. There is no environment flag that enables
unsandboxed execution.

The API remains loopback-only. For additional protection against other local
clients, set `TRUSTCODE_API_TOKEN` to a random secret of at least 32 characters;
the public health endpoint will indicate that authentication is required. The
frontend prompts for the bearer token and keeps it in memory only for the
current page session. For example, generate a token in PowerShell before
starting the API:

```powershell
$env:TRUSTCODE_API_TOKEN = (python -c "import secrets; print(secrets.token_urlsafe(32))")
```

When the variable is unset, local development remains unauthenticated and
loopback-only. Configuring a token does not enable non-loopback access.

Swagger UI is available at `http://127.0.0.1:8000/docs`; OpenAPI JSON is at
`http://127.0.0.1:8000/openapi.json`. Verification requests call the existing
`backend.verification.pipeline.run_pipeline` engine in a worker thread. Source code is written to a temporary directory for the run and removed
afterward. Generated reports persist under the report directory and can include
analyzer findings, source excerpts, and functional test outputs; protect and
delete report files according to your data-retention requirements. Bandit is
installed with the backend requirements so security analysis is available on a
clean installation.
Reports are stored under `trustcode-reports/` by default; set
`TRUSTCODE_REPORT_DIR` to change the location. The completed analysis lookup is
kept in process memory, while reports remain available as files. The API is
intended for trusted local development only. It binds to loopback by default
and rejects non-loopback requests. The loopback restriction alone is not
authentication and may not remain a boundary behind a proxy; do not expose it
to untrusted clients.

### Untrusted-code execution boundary

On supported Linux hosts, each test runs in a Bubblewrap worker with private
user, process, network, IPC, and UTS namespaces. The sandbox exposes the
read-only `/usr` runtime and required system libraries, a read-only worker
script, a private writable job workspace, and a private temporary filesystem;
the host home, repository, environment secrets, and network are not mounted or
inherited. Worker processes run with CPU, address-space, file-size, open-file,
process-count, and core-dump limits. Wall-clock timeouts kill the sandbox
process group; Bubblewrap's PID namespace, `--as-pid-1`, and `--die-with-parent`
contain descendants that detach with `setsid()` or fork. A 120-second aggregate
execution budget bounds each verification request, in addition to the
per-test timeout. If Bubblewrap cannot establish the namespaces, the worker
fails without executing submitted code.

The API still accepts only bounded JSON source and test inputs, has a
two-verification concurrency limit by default, uses private per-run temporary
directories, and rejects non-loopback clients. Loopback-only access is not
authentication. Bubblewrap availability alone does not make the API suitable
for every production threat model; use a separately managed sandbox service
or microVM for stronger isolation and external aggregate resource quotas. Do
not mount host credentials or a container runtime socket into the service.

### Routes

- `GET /api/health` — API and analyzer availability, including code-execution
  policy and authentication state.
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
the running backend. Functional cases execute only on supported Linux hosts
where Bubblewrap isolation is available; otherwise they are honestly reported
as `NOT_RUN` while static analysis and the other pipeline stages continue. The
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