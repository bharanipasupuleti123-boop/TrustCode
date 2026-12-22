# TrustCode

## FastAPI backend

Open PowerShell in the repository root. Create a Python virtual environment,
install the backend packages, and start the local API:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.api.app:app --reload --host 127.0.0.1 --port 8000
```

The API listens on `http://127.0.0.1:8000`. Keep this terminal open while
using the frontend. Functional tests run only when the host can establish the
configured isolated execution environment. Otherwise they are reported as
`NOT_RUN`; the remaining analysis can still complete. There is no setting that
enables unsandboxed execution. The public health endpoint runs a bounded
Bubblewrap startup probe that exercises the namespaces and Python runtime used
by the worker; merely finding the `bwrap` executable does not enable tests.
When the probe fails, health reports only a generic unavailable status.

For an optional shared bearer-token gate, set `TRUSTCODE_API_TOKEN` to a random
secret of at least 32 characters. The health endpoint indicates whether the
gate is enabled, and the frontend accepts a token manually and keeps it in
memory only for the current page session. Never put this token in frontend
source or a `VITE_*` environment variable. For example, generate a token in
PowerShell before starting the API:

```powershell
$env:TRUSTCODE_API_TOKEN = (python -c "import secrets; print(secrets.token_urlsafe(32))")
```

When the variable is unset, API requests are unauthenticated and protected by
request validation, request-size limits, a process-wide rate limit, and a
concurrency limit. CORS only controls browser access; it is not authentication.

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
kept in process memory. The newest 100 reports are retained and older generated
reports are removed. Render's default filesystem is ephemeral, so report files
can be lost after a restart or deploy. Report IDs are random, opaque identifiers
and report responses are marked `no-store`; anyone who obtains a report URL can
read it when bearer-token authentication is not configured.

### Untrusted-code execution boundary

On supported hosts, each test runs in an isolated worker with private user,
process, network, IPC, and UTS namespaces. The worker exposes the read-only
runtime and required system libraries, a read-only worker script, a private
writable job workspace, and a private temporary filesystem; the host home,
repository, environment secrets, and network are not mounted or inherited.
Worker processes run with CPU, address-space, file-size, open-file,
process-count, and core-dump limits. Wall-clock timeouts kill the isolated
process group, and its process namespace contains detached or forked children.
A 120-second aggregate execution budget bounds each verification request, in
addition to the per-test timeout. If isolation cannot be established, the
worker fails without executing submitted code.

Namespace and process isolation reduce exposure but are not an absolute
security guarantee. Keep the service patched, use dedicated worker hosts for
high-risk workloads, and do not treat a successful sandbox probe as proof that
all host or kernel escape risks are eliminated.

The API accepts bounded JSON source and test inputs, limits verification
requests to 30 per minute per server process and two concurrent verifications
by default, and uses private per-run temporary directories. The rate limiter
does not trust `X-Forwarded-For`; it is process-local, not shared across
multiple server instances. For horizontal scaling or higher-risk public
traffic, use a shared rate-limit service and a separately managed sandbox
service or microVM with aggregate resource quotas. Do not mount host
credentials or a container runtime socket into the service.

### Routes

- `GET /api/health` — API, pipeline, analyzer, sandbox, code-execution, and
  authentication status without internal runtime diagnostics.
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
30 and 120 seconds respectively. CORS allows the deployed Render frontend and
`http://localhost:5173` / `http://127.0.0.1:5173` by default; override with a
comma-separated `TRUSTCODE_CORS_ORIGINS` value. Concurrent verification
capacity defaults to two and can be changed with
`TRUSTCODE_MAX_CONCURRENT_VERIFICATIONS` (1–8). The process-wide per-minute
request limit defaults to 30 and can be changed with
`TRUSTCODE_MAX_VERIFICATIONS_PER_MINUTE` (1–600).
Each worker result is capped at 128,000 JSON bytes, and total returned
functional output is capped at 2,500,000 bytes per verification.

### Requirement intelligence and mapping interface

`backend.requirements.extractor.extract_requirements(text)` returns a
`RequirementExtractionResult`. It contains `original_input`, a `requirements`
list, `total_requirements`, `ambiguous_count`, and an optional `error`. Each
`Requirement` contains `requirement_id`, the complete `original_text`, one
`atomic_text`, `priority`, `is_ambiguous`, `ambiguity_reason`, and `keywords`.
The deterministic extractor splits common coordinated actions such as
“validate input and hash passwords”; it does not perform advanced semantic
analysis, so complex compound statements can still need review. Invalid
non-string input returns an empty result with an error. Empty string input
returns an empty result without an error.

`backend.mapping.ast_mapper.analyze_python_source(source, file_path)` returns
an `ASTAnalysisResult` with `parsed`, `error`, `file_path`, and `locations`.
Each `CodeLocation` includes the node type and name, qualified name, start and
end lines, docstring, and searchable identifiers. This parser uses Python's
AST and does not execute source code. Use
`map_requirements_to_code_result(source, extraction)` for a typed
`RequirementCodeMappingResult`; `map_requirements_to_code(...)` remains a
JSON-ready dictionary wrapper. Every location is labelled as a candidate, not
as proof that the requirement is implemented correctly.

`backend.mapping.test_mapper.load_test_cases(json_text)` accepts a JSON array
or an object containing `test_cases` or `tests`. Test records can use `test_id`
or `id`, `description`/`name`, and `requirement_ids` or `requirement_id`; the
original JSON object is retained as the case's `payload`. Malformed JSON raises
`json.JSONDecodeError`, while valid JSON with an unsupported shape raises
`ValueError`.

Use `map_tests_to_requirements_result(test_cases, extraction)` for the typed
`TestRequirementMappingResult`. Its `mappings` distinguish `explicit`,
`inferred`, and `unmapped` associations. `coverage` reports explicit test IDs
separately from inferred candidate test IDs. The aggregate `coverage_ratio`
counts either kind of association, so use the per-requirement statuses when
reporting the strength of coverage. An explicit reference or inferred keyword
match does not establish that the test passes or proves requirement behavior.
`map_tests_to_requirements(...)` keeps a JSON-ready dictionary interface for
existing consumers.

Example integration:

```python
from backend.mapping.ast_mapper import analyze_python_source, map_requirements_to_code_result
from backend.mapping.test_mapper import load_test_cases, map_tests_to_requirements_result
from backend.requirements.extractor import extract_requirements

extraction = extract_requirements("Validate user input and hash passwords.")
ast_result = analyze_python_source(source, file_path="submission.py")
code_candidates = map_requirements_to_code_result(source, extraction)
test_cases = load_test_cases(test_json)
test_coverage = map_tests_to_requirements_result(test_cases, extraction)
```

Each typed result can be serialized with Pydantic's `model_dump()` or
`model_dump_json()` methods.

## React frontend

With the backend still running, open a second PowerShell window and start the
frontend:

```powershell
Set-Location .\frontend
npm ci
npm run dev
```

Run `npm ci` the first time or after dependency changes. For later starts,
`npm run dev` is enough. Open `http://localhost:5173`; the frontend connects to
`http://127.0.0.1:8000` by default. To use a different API origin, create
`frontend/.env.local` from `frontend/.env.example` and set
`VITE_API_BASE_URL` to the backend origin. The Vite development origin is
`http://localhost:5173`, which is included in the API's default CORS list.
Production builds require `VITE_API_BASE_URL`; they never fall back to a
localhost API URL.

## Render deployment

The repository pins Python 3.13.11 in `.python-version` and Node 24.14.0 in
`frontend/.nvmrc`.

Frontend Static Site:

- Root Directory: `frontend`
- Build Command: `npm ci && npm run build`
- Publish Directory: `dist`
- Environment: `VITE_API_BASE_URL=https://trustcode-backend-gtuf.onrender.com`
- Add a rewrite in Render's Static Site settings: source `/*`, destination
  `/index.html`, action **Rewrite**. This supports refreshing React Router
  routes such as `/reports/<id>`.

Backend Web Service:

- Root Directory: repository root
- Build Command: `pip install -r backend/requirements.txt`
- Start Command: `uvicorn backend.api.app:app --host 0.0.0.0 --port $PORT`
- Health Check Path: `/api/health`
- Environment:
  `TRUSTCODE_CORS_ORIGINS=https://trustcode-frontend.onrender.com,http://localhost:5173,http://127.0.0.1:5173`
  and optionally `TRUSTCODE_MAX_CONCURRENT_VERIFICATIONS=2`,
  `TRUSTCODE_MAX_VERIFICATIONS_PER_MINUTE=30`.
- Leave `TRUSTCODE_API_TOKEN` unset for the public browser frontend unless
  users are intentionally expected to provide a token themselves.

After deploy, check `https://trustcode-backend-gtuf.onrender.com/api/health`.
The health response's `code_execution.operational` reflects a live isolated
startup probe. If it is false, functional tests remain `NOT_RUN`; verification
does not execute submitted code without that sandbox. Render's support for the
required namespaces must be confirmed by this probe on the actual service
before enabling public test execution.

### Run a verification in the app

1. Confirm the backend terminal is still running.
2. Open `http://localhost:5173` and select **New verification**.
3. Enter a project name, requirements, Python source code, and test cases as a
   JSON array. Test cases must include a `test_id`, `function`, `args` array,
   and `expected` value. Include the matching `requirement_id` to associate each
   case with a requirement.
4. Submit the verification. Review the requirement outcomes, functional test
   statuses, evidence, and Trust Score on the results page.
5. Open **Reports** to revisit saved reports or download the JSON report.

The API health endpoint is available at `http://127.0.0.1:8000/api/health`.
In PowerShell, inspect it with:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health | ConvertTo-Json -Depth 5
```

### Trust Score

The Trust Score averages requirements with conclusive evidence: `SATISFIED` is
100, `PARTIALLY_SATISFIED` is 50, and `NOT_SATISFIED` is 0. `UNKNOWN`
requirements are excluded. The score is `N/A` when no requirement has a
conclusive outcome. For example, one satisfied requirement and one unknown
requirement produce a score of 100 based on one of two requirements.

### Example project with mapped test cases

Use this sample in **New verification**. The four requirement sentences map in
order to `REQ-001` through `REQ-004`:

**Requirements**

```text
The normalize_sku function trims surrounding whitespace and converts a product code to uppercase.
The calculate_line_total function multiplies unit_price by quantity and rounds the result to two decimal places.
The calculate_order_total function applies a percentage discount to the sum of item totals and rounds the result to two decimal places.
The validate_order function returns false for an empty order or any item with a nonpositive quantity or negative unit price.
```

**Source code**

```python
def normalize_sku(value):
    if not isinstance(value, str):
        raise TypeError("SKU must be a string.")
    return value.strip().upper()


def calculate_line_total(unit_price, quantity):
    return round(unit_price * quantity, 2)


def calculate_order_total(items, discount_percent=0):
    if not 0 <= discount_percent <= 100:
        raise ValueError("Discount must be between 0 and 100.")

    subtotal = sum(
        calculate_line_total(item["unit_price"], item["quantity"])
        for item in items
    )
    return round(subtotal * (1 - discount_percent / 100), 2)


def validate_order(items):
    if not isinstance(items, list) or not items:
        return False

    for item in items:
        if not isinstance(item, dict):
            return False

        quantity = item.get("quantity")
        unit_price = item.get("unit_price")

        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
            return False
        if not isinstance(unit_price, (int, float)) or isinstance(unit_price, bool):
            return False
        if unit_price < 0:
            return False

    return True
```

**Test cases** (paste into the JSON test cases field):

```json
[
  {
    "test_id": "ORDER-SKU-001",
    "requirement_id": "REQ-001",
    "function": "normalize_sku",
    "args": ["  ab-104  "],
    "expected": "AB-104"
  },
  {
    "test_id": "ORDER-LINE-001",
    "requirement_id": "REQ-002",
    "function": "calculate_line_total",
    "args": [12.5, 4],
    "expected": 50.0
  },
  {
    "test_id": "ORDER-TOTAL-001",
    "requirement_id": "REQ-003",
    "function": "calculate_order_total",
    "args": [
      [
        {"unit_price": 12.5, "quantity": 2},
        {"unit_price": 3.5, "quantity": 4}
      ],
      10
    ],
    "expected": 35.1
  },
  {
    "test_id": "ORDER-TOTAL-002",
    "requirement_id": "REQ-003",
    "function": "calculate_order_total",
    "args": [
      [
        {"unit_price": 12.5, "quantity": 2},
        {"unit_price": 3.5, "quantity": 4}
      ],
      0
    ],
    "expected": 39.0
  },
  {
    "test_id": "ORDER-VALID-001",
    "requirement_id": "REQ-004",
    "function": "validate_order",
    "args": [[{"unit_price": 12.5, "quantity": 2}]],
    "expected": true
  },
  {
    "test_id": "ORDER-EMPTY-001",
    "requirement_id": "REQ-004",
    "function": "validate_order",
    "args": [[]],
    "expected": false
  },
  {
    "test_id": "ORDER-QUANTITY-001",
    "requirement_id": "REQ-004",
    "function": "validate_order",
    "args": [[{"unit_price": 12.5, "quantity": 0}]],
    "expected": false
  },
  {
    "test_id": "ORDER-PRICE-001",
    "requirement_id": "REQ-004",
    "function": "validate_order",
    "args": [[{"unit_price": -2, "quantity": 1}]],
    "expected": false
  }
]
```

When all four requirements have passing mapped test evidence, this example
should produce `100/100`. If the test runner cannot execute cases on the
current host, the results will show `NOT_RUN`; a run with no conclusive
requirement outcomes has a Trust Score of `N/A`.

Create a production bundle with `npm run build`; preview it with
`npm run preview`. Run frontend tests with `npm test`.

Run all unit and API tests:

```powershell
# Run these commands from the repository root.
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q
```

### Real pipeline demonstration

On the New Verification page, choose **Load evidence demo** and submit it to
the running API. Functional cases execute only when the configured isolated
runner is available; otherwise they are reported as `NOT_RUN` while static
analysis and the other analysis stages continue. The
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
