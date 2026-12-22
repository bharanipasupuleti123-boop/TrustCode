# TrustCode architecture

## Scope

TrustCode is a Python verification application with a React single-page
frontend. It accepts natural-language requirements, Python source, and
structured test cases. The pipeline produces requirement-level assessments and
JSON/HTML reports. It does not have a database or upload endpoint.

## Components and data flow

```mermaid
flowchart LR
    Browser[React 18 + TypeScript] -->|JSON /api/v1| API[FastAPI]
    API --> Extract[Requirement extractor]
    API --> AST[Python AST parser]
    Extract --> CodeMap[Requirement-to-code candidates]
    Extract --> TestMap[Test-to-requirement mapping]
    API --> Worker[Isolated functional worker]
    API --> Static[Structural static analyzer]
    API --> Bandit[Bandit security analyzer]
    CodeMap --> Pipeline[Verification pipeline]
    TestMap --> Pipeline
    Worker --> Pipeline
    Static --> Pipeline
    Bandit --> Pipeline
    Pipeline --> Normalize[Evidence normalization]
    Normalize --> Fusion[Requirement evidence fusion]
    Fusion --> Reports[JSON and HTML reports]
    Reports --> API
    API --> Browser
```

The frontend sends requests to `VITE_API_BASE_URL` with `/api/v1`. FastAPI
validates request size and fields before dispatching work. The extraction and
analysis endpoints do not execute submitted source. The verification endpoint
uses the pipeline in a thread pool, with a process-local semaphore and rate
limit.

`backend.requirements.extractor` makes deterministic atomic requirement
records. `backend.mapping.ast_mapper` parses source with Python's `ast` module
and uses identifier, docstring, and keyword overlap to return candidate
locations. `backend.mapping.test_mapper` preserves explicitly declared test
references and separately reports inferred keyword matches. These associations
are review aids and do not become functional evidence.

`backend.verification.test_runner` invokes each test in a separate worker. The
Linux execution path requires Bubblewrap, a non-root API account, a Python
runtime in `/usr`, and a successful runtime namespace probe. It creates private
user, mount, PID, network, IPC, and UTS namespaces and applies worker resource
and time limits. If prerequisites fail, the worker returns `NOT_RUN` and the
pipeline reports `NOT_EXECUTED`; it does not execute code in the API process.
The worker is not enabled on the current Windows review host.

`static_analyzer` inspects source structure; `security_analyzer` runs Bandit.
Analyzer errors and timeouts are represented distinctly from a clean scan.
Neither an AST candidate nor a static/security observation by itself proves a
functional requirement. `evidence.normalizer` validates common evidence
records, and `evidence.fusion` assesses only records explicitly tied to a
requirement ID. `reports.report_generator` builds traceable JSON and HTML
reports from those records and assessments.

## HTTP interface

| Method and path | Purpose |
|---|---|
| `GET /api/v1/health` | Module and worker availability for the frontend |
| `POST /api/v1/requirements/extract` | Deterministic requirement extraction |
| `POST /api/v1/analyze` | Extraction, AST parse, and candidate code mappings; no code execution |
| `POST /api/v1/verify` | Full pipeline and report generation |
| `GET /api/reports/{id}` | Read stored JSON report |
| `GET /api/reports/{id}/json` | Download JSON report |
| `GET /api/reports/{id}/html` | Read HTML report |

The app also retains compatibility routes under `/api`. Report files are
stored in `TRUSTCODE_REPORT_DIR`; the completed-analysis lookup is in process
memory. At most 100 recent report pairs are retained by the app, but a host
with ephemeral storage can lose all files after restart or redeploy.

## Trust Score

For requirements with conclusive verdicts, the report assigns 100 points to
`SATISFIED`, 50 to `PARTIALLY_SATISFIED`, and 0 to `NOT_SATISFIED`. It computes
the arithmetic mean and rounds to the nearest integer. `UNKNOWN` requirements
are excluded. If no requirement has a conclusive verdict, the score is `N/A`.
It describes evidence-backed requirement outcomes for that run; it is not a
general correctness, code-quality, or security score.

## Persistence and trust boundaries

There is no database, queue, or object store. Request data and report content
may include submitted source and test output. Temporary source files are
removed after the pipeline run; report files are local and unencrypted. API
process memory is not shared among multiple instances. For the security model,
worker limits, and deployment conditions, see [SECURITY.md](SECURITY.md) and
[DEPLOYMENT.md](DEPLOYMENT.md).

## Future improvements

These items are not implemented in the current application:

- Replace or augment the fixed extraction heuristics with reviewed semantic
  decomposition and an explicit user correction workflow.
- Evaluate mappings and verdicts on a larger, independently adjudicated set of
  real submissions, and calibrate confidence against observed outcomes.
- Add carefully validated evidence mappings for static/security findings;
  keep unconfirmed analyzer observations neutral.
- Move high-risk execution to a separately managed sandbox or microVM with
  maintained host isolation, aggregate quotas, and operational monitoring.
- Add durable report storage, explicit retention controls, shared rate limits,
  and user-scoped authentication before multi-instance public service.
