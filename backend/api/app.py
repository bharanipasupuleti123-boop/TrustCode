"""FastAPI application exposing the existing TrustCode verification engine."""

from __future__ import annotations

import ast
import hmac
import importlib.util
import json
import logging
import math
import os
import re
import tempfile
import threading
import time
import uuid
from collections import OrderedDict, deque
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from backend.api.models import (
    CodeAnalysisRequest,
    CodeAnalysisResponse,
    HealthResponse,
    RequirementExtractionRequest,
    VerificationResponse,
    VerifyRequest,
)
from backend.mapping.ast_mapper import (
    analyze_python_source,
    map_requirements_to_code_result,
)
from backend.requirements.extractor import extract_requirements
from backend.requirements.models import RequirementExtractionResult
from backend.reports.report_generator import (
    generate_html_report,
    generate_json_report,
)
from backend.verification.pipeline import run_pipeline
from backend.verification.test_runner import execution_sandbox_status


_LOGGER = logging.getLogger(__name__)
_MAX_ANALYSES = 100
_MAX_REPORTS = 100
_REPORT_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
_RATE_LIMIT_WINDOW_SECONDS = 60.0


def _bounded_integer_setting(name: str, default: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc
    if not 1 <= value <= maximum:
        raise RuntimeError(f"{name} must be between 1 and {maximum}.")
    return value


_MAX_REQUEST_BYTES = _bounded_integer_setting(
    "TRUSTCODE_MAX_REQUEST_BYTES",
    2_500_000,
    25_000_000,
)
_MAX_VERIFICATIONS_PER_MINUTE = _bounded_integer_setting(
    "TRUSTCODE_MAX_VERIFICATIONS_PER_MINUTE",
    30,
    600,
)
_MAX_CONCURRENT_VERIFICATIONS = _bounded_integer_setting(
    "TRUSTCODE_MAX_CONCURRENT_VERIFICATIONS",
    2,
    8,
)
_API_TOKEN: bytes | None = None
if "TRUSTCODE_API_TOKEN" in os.environ:
    _configured_token = os.environ["TRUSTCODE_API_TOKEN"].strip()
    if len(_configured_token) < 32:
        raise RuntimeError(
            "TRUSTCODE_API_TOKEN must contain at least 32 non-whitespace characters.",
        )
    _API_TOKEN = _configured_token.encode("utf-8")
_REPORT_ROOT = Path(
    os.environ.get(
        "TRUSTCODE_REPORT_DIR",
        str(Path.cwd() / "trustcode-reports"),
    ),
).expanduser().resolve()
_ANALYSES: OrderedDict[str, dict[str, Any]] = OrderedDict()
_ANALYSES_LOCK = threading.Lock()
_REPORT_LOCK = threading.Lock()
_VERIFY_SLOTS = threading.BoundedSemaphore(_MAX_CONCURRENT_VERIFICATIONS)
_RATE_LIMIT_LOCK = threading.Lock()
_VERIFICATION_REQUEST_TIMESTAMPS: deque[float] = deque()


class RequestSizeLimitMiddleware:
    """Bound verification request bodies before FastAPI parses their JSON."""

    def __init__(self, app: Any, maximum_bytes: int) -> None:
        self.app = app
        self.maximum_bytes = maximum_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope.get("path") not in {
            "/api/verify",
            "/api/analyze",
            "/api/v1/verify",
            "/api/v1/analyze",
            "/api/v1/requirements/extract",
        }:
            await self.app(scope, receive, send)
            return

        body = bytearray()
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.maximum_bytes:
                response = JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "request_too_large",
                            "message": (
                                f"API requests may not exceed "
                                f"{self.maximum_bytes} bytes."
                            ),
                        },
                    },
                )
                await response(scope, receive, send)
                return
            more_body = message.get("more_body", False)

        delivered = False

        async def replay_body() -> dict[str, Any]:
            nonlocal delivered
            if delivered:
                return {"type": "http.request", "body": b"", "more_body": False}
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay_body, send)


app = FastAPI(
    title="TrustCode API",
    description=(
        "Requirement-centred, evidence-based verification for Python software. "
        "Verification runs through TrustCode's existing backend pipeline."
    ),
    version="1.0.0",
)
app.add_middleware(RequestSizeLimitMiddleware, maximum_bytes=_MAX_REQUEST_BYTES)

def _parse_cors_origins(value: str) -> list[str]:
    """Parse exact CORS origins and reject wildcard access at startup."""
    origins = [origin.strip() for origin in value.split(",") if origin.strip()]
    if "*" in origins:
        raise RuntimeError(
            "TRUSTCODE_CORS_ORIGINS must list exact origins; wildcard CORS is disabled.",
        )
    return origins


_cors_origins = _parse_cors_origins(
    os.environ.get(
        "TRUSTCODE_CORS_ORIGINS",
        (
            "https://trustcode-frontend.onrender.com,"
            "https://trustcode.netlify.app,"
            "http://localhost:5173,http://127.0.0.1:5173"
        ),
    ),
)


def _verification_rate_limit_retry_after() -> int | None:
    now = time.monotonic()
    with _RATE_LIMIT_LOCK:
        while (
            _VERIFICATION_REQUEST_TIMESTAMPS
            and now - _VERIFICATION_REQUEST_TIMESTAMPS[0]
            >= _RATE_LIMIT_WINDOW_SECONDS
        ):
            _VERIFICATION_REQUEST_TIMESTAMPS.popleft()
        if len(_VERIFICATION_REQUEST_TIMESTAMPS) >= _MAX_VERIFICATIONS_PER_MINUTE:
            return max(
                1,
                math.ceil(
                    _RATE_LIMIT_WINDOW_SECONDS
                    - (now - _VERIFICATION_REQUEST_TIMESTAMPS[0]),
                ),
            )
        _VERIFICATION_REQUEST_TIMESTAMPS.append(now)
    return None


@app.middleware("http")
async def protect_api_access(request: Request, call_next: Any) -> Any:
    # Use the ASGI routing path, not request.url.path. Older Starlette
    # versions could let a malformed Host header alter the reconstructed URL
    # path and bypass path-based middleware checks.
    request_path = request.scope.get("path", "")
    if request_path.startswith("/api/") and request.method != "OPTIONS":
        if _API_TOKEN is not None and request_path not in {
            "/api/health",
            "/api/v1/health",
        }:
            scheme, separator, token = request.headers.get(
                "authorization",
                "",
            ).partition(" ")
            if (
                separator != " "
                or scheme.lower() != "bearer"
                or not hmac.compare_digest(token.encode("utf-8"), _API_TOKEN)
            ):
                return JSONResponse(
                    status_code=401,
                    content={
                        "error": {
                            "code": "authentication_required",
                            "message": "A valid bearer token is required.",
                        },
                    },
                    headers={
                        "WWW-Authenticate": "Bearer",
                        "Cache-Control": "no-store",
                    },
                )
        if (
            request.method == "POST"
            and request_path in {
                "/api/analyze",
                "/api/verify",
                "/api/v1/analyze",
                "/api/v1/verify",
            }
        ):
            retry_after = _verification_rate_limit_retry_after()
            if retry_after is not None:
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": "verification_rate_limit",
                            "message": (
                                "The verification request limit has been reached. "
                                "Retry after the indicated delay."
                            ),
                        },
                    },
                    headers={
                        "Retry-After": str(retry_after),
                        "Cache-Control": "no-store",
                    },
                )
    response = await call_next(request)
    if request_path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# Keep CORS outside auth, rate-limit, and body-size middleware so browser clients
# can read structured error responses as well as successful API responses.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=["Retry-After"],
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    del request
    details = [
        {
            "location": [str(part) for part in error.get("loc", ())],
            "message": error.get("msg", "Invalid value."),
            "type": error.get("type", "value_error"),
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "The verification request is invalid.",
                "details": details,
            },
        },
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Emit a machine-readable diagnostic without input, exception text, URL,
    # or traceback data that could contain user content or secrets.
    _LOGGER.error(
        json.dumps(
            {
                "event": "api.unhandled_exception",
                "method": request.method,
                "exception_type": type(exc).__name__,
            },
            separators=(",", ":"),
        ),
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "internal_error",
                "message": "The request could not be completed.",
            },
        },
    )


def _remember_analysis(analysis_id: str, result: dict[str, Any]) -> None:
    with _ANALYSES_LOCK:
        _ANALYSES[analysis_id] = result
        _ANALYSES.move_to_end(analysis_id)
        while len(_ANALYSES) > _MAX_ANALYSES:
            _ANALYSES.popitem(last=False)


def _report_paths(report_id: str) -> tuple[Path, Path]:
    if _REPORT_ID_PATTERN.fullmatch(report_id) is None:
        raise FileNotFoundError("Report not found.")
    return (
        _REPORT_ROOT / f"{report_id}.json",
        _REPORT_ROOT / f"{report_id}.html",
    )


def _prune_old_reports(keep_report_id: str) -> None:
    with _REPORT_LOCK:
        reports = [
            (path.stat().st_mtime, path.stem)
            for path in _REPORT_ROOT.glob("*.json")
            if _REPORT_ID_PATTERN.fullmatch(path.stem) is not None
            and path.is_file()
        ]
        reports.sort()
        excess = max(0, len(reports) - _MAX_REPORTS)
        removed = 0
        for _, report_id in reports:
            if removed >= excess:
                break
            if report_id == keep_report_id:
                continue
            json_path, html_path = _report_paths(report_id)
            json_path.unlink(missing_ok=True)
            html_path.unlink(missing_ok=True)
            removed += 1


def _run_verification(request_data: VerifyRequest) -> dict[str, Any]:
    extraction = extract_requirements(request_data.requirements)
    requirements = extraction.requirements
    if not requirements:
        raise ValueError("requirements must contain at least one usable requirement.")
    requirement_ids = {requirement.id for requirement in requirements}
    unknown_scope_ids = set(request_data.requirement_scopes) - requirement_ids
    if unknown_scope_ids:
        raise ValueError(
            "requirement_scopes contains unknown requirement ID(s): "
            + ", ".join(sorted(unknown_scope_ids))
            + ".",
        )

    requirement_records: list[dict[str, Any]] = []
    for requirement in requirements:
        record = {
            "requirement_id": requirement.id,
            "description": requirement.text,
            "index": requirement.index,
            "ambiguous": requirement.ambiguous,
        }
        scopes = request_data.requirement_scopes.get(requirement.id)
        if scopes is not None:
            if (
                not scopes
                or any(not scope.strip() for scope in scopes)
                or len(scopes) != len(set(scopes))
            ):
                raise ValueError(
                    f"requirement_scopes[{requirement.id}] must contain unique, "
                    "non-empty scope IDs.",
                )
            record["sub_requirements"] = scopes
        requirement_records.append(record)

    try:
        ast.parse(request_data.source_code, filename="submission.py")
    except (SyntaxError, ValueError, RecursionError) as exc:
        line = exc.lineno if isinstance(exc, SyntaxError) else None
        message = exc.msg if isinstance(exc, SyntaxError) else str(exc)
        location = f"line {line}" if line is not None else "unknown line"
        raise ValueError(
            f"source_code is not valid Python ({location}): {message}",
        ) from exc

    analysis_id = uuid.uuid4().hex
    config = request_data.configuration.model_dump(exclude_none=True)
    config.update(
        {
            "project_id": request_data.project_name.strip(),
            "original_requirements": request_data.requirements,
            "report_dir": str(_REPORT_ROOT),
        },
    )

    with tempfile.TemporaryDirectory(prefix="trustcode-api-") as source_directory:
        source_file = Path(source_directory) / "submission.py"
        source_file.write_text(request_data.source_code, encoding="utf-8")
        pipeline_result = run_pipeline(
            source_file=source_file,
            requirements=requirement_records,
            test_cases=[
                test_case.model_dump()
                for test_case in request_data.test_cases
            ],
            run_id=analysis_id,
            execution_config=config,
        )

    if pipeline_result["json_report_path"] is None or pipeline_result["html_report_path"] is None:
        raise RuntimeError("The verification pipeline did not generate both reports.")

    def redact_source_path(value: Any) -> Any:
        if isinstance(value, str):
            return value.replace(str(source_file), "submission.py")
        if isinstance(value, dict):
            return {key: redact_source_path(item) for key, item in value.items()}
        if isinstance(value, list):
            return [redact_source_path(item) for item in value]
        return value

    raw_results = redact_source_path(pipeline_result["raw_analyzer_results"])
    normalized_evidence = redact_source_path(pipeline_result["normalized_evidence"])
    report_metadata = {
        "project_id": request_data.project_name.strip(),
        "run_id": analysis_id,
        "source_file": "submission.py",
        "original_requirements": request_data.requirements,
        "analysis_status": (
            "COMPLETED_WITH_ERRORS"
            if pipeline_result["errors"]
            else "COMPLETED"
        ),
        "analyzer_statuses": pipeline_result["analyzer_summaries"],
        "errors": pipeline_result["errors"],
        "warnings": pipeline_result["warnings"],
    }
    try:
        existing_report = json.loads(
            Path(pipeline_result["json_report_path"]).read_text(encoding="utf-8"),
        )
        report_metadata["run_datetime"] = existing_report.get("run_datetime")
    except (OSError, json.JSONDecodeError):
        raise RuntimeError("The verification pipeline produced an unreadable JSON report.")
    requirement_mappings = redact_source_path(
        pipeline_result["requirement_mappings"],
    )
    report_metadata["requirement_mappings"] = requirement_mappings
    report_metadata["test_mappings"] = pipeline_result["test_mappings"]
    report_metadata["test_coverage"] = pipeline_result["test_coverage"]
    assessment_records = []
    requirements_by_id = {
        requirement["requirement_id"]: requirement
        for requirement in requirement_records
    }
    for assessment in pipeline_result["requirement_assessments"]:
        requirement = requirements_by_id.get(assessment["requirement_id"], {})
        assessment_records.append(
            {
                **assessment,
                "sub_requirements": requirement.get("sub_requirements", []),
            },
        )
    json_report = generate_json_report(
        requirement_records,
        normalized_evidence,
        pipeline_result["requirement_assessments"],
        report_metadata,
    )
    report_document = json.loads(json_report)
    ast_analysis = {
        "file_path": "submission.py",
        "parsed": requirement_mappings.get("parsed", False),
        "error": requirement_mappings.get("error"),
        "locations": requirement_mappings.get("locations", []),
    }
    unmapped_ids = set(requirement_mappings.get("unmapped_requirement_ids", []))
    requirements_without_code_mappings = [
        requirement.model_dump()
        for requirement in requirements
        if requirement.requirement_id in unmapped_ids
    ]
    report_statuses = {
        item["requirement_id"]: item["status"]
        for item in report_document["requirements"]
    }
    for assessment in assessment_records:
        assessment["status"] = report_statuses.get(
            assessment["requirement_id"], assessment["status"],
        )
    Path(pipeline_result["json_report_path"]).write_text(
        json_report,
        encoding="utf-8",
    )
    Path(pipeline_result["html_report_path"]).write_text(
        generate_html_report(
            requirement_records,
            normalized_evidence,
            pipeline_result["requirement_assessments"],
            report_metadata,
        ),
        encoding="utf-8",
    )
    _prune_old_reports(analysis_id)

    result = {
        "analysis_id": analysis_id,
        "report_id": analysis_id,
        "status": "completed",
        "project_name": request_data.project_name.strip(),
        "extraction": extraction.model_dump(),
        "ast_analysis": ast_analysis,
        "analyzer_summaries": pipeline_result["analyzer_summaries"],
        "raw_analyzer_results": raw_results,
        "requirement_mappings": requirement_mappings,
        "requirements_without_code_mappings": requirements_without_code_mappings,
        "test_mappings": pipeline_result["test_mappings"],
        "test_coverage": pipeline_result["test_coverage"],
        "normalized_evidence": normalized_evidence,
        "requirement_assessments": assessment_records,
        "trust_score": report_document["trust_score"],
        "trust_score_note": report_document["trust_score_note"],
        "report": report_document,
        "errors": pipeline_result["errors"],
        "warnings": pipeline_result["warnings"],
        "reports": {
            "self": f"/api/reports/{analysis_id}",
            "json": f"/api/reports/{analysis_id}/json",
            "html": f"/api/reports/{analysis_id}/html",
        },
    }
    _remember_analysis(analysis_id, result)
    return result


def _run_code_analysis(request_data: CodeAnalysisRequest) -> dict[str, Any]:
    extraction = extract_requirements(request_data.requirements)
    if extraction.error:
        raise ValueError(extraction.error)
    if not extraction.requirements:
        raise ValueError("requirements must contain at least one usable requirement.")

    ast_analysis = analyze_python_source(
        request_data.source_code,
        file_path="submission.py",
    )
    requirement_mappings = map_requirements_to_code_result(
        request_data.source_code,
        extraction,
        file_path="submission.py",
    )
    unmapped_ids = set(requirement_mappings.unmapped_requirement_ids)
    return {
        "extraction": extraction,
        "ast_analysis": ast_analysis,
        "requirement_mappings": requirement_mappings,
        "requirements_without_code_mappings": [
            requirement
            for requirement in extraction.requirements
            if requirement.requirement_id in unmapped_ids
        ],
    }


@app.get(
    "/api/v1/health",
    response_model=HealthResponse,
    tags=["system"],
)
def versioned_health() -> dict[str, Any]:
    """Return backend and analysis-module availability for frontend startup."""
    current = health()
    return {
        "backend_status": current["status"],
        "application_name": "TrustCode",
        "available_modules": [
            "requirement_extraction",
            "ast_analysis",
            "requirement_code_mapping",
            "test_requirement_mapping",
            "functional_verification",
            "static_analysis",
            "security_analysis",
            "evidence_normalization",
            "evidence_fusion",
            "report_generation",
        ],
        "authentication_required": current["authentication_required"],
        "code_execution": current["code_execution"],
        "security_analyzer": current["security_analyzer"],
    }


@app.post(
    "/api/v1/requirements/extract",
    response_model=RequirementExtractionResult,
    tags=["requirements"],
)
async def extract_requirements_endpoint(
    request_data: RequirementExtractionRequest,
) -> Any:
    """Extract atomic requirements without running code analysis."""
    extraction = await run_in_threadpool(
        extract_requirements,
        request_data.requirements,
    )
    if extraction.error:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_requirements",
                    "message": extraction.error,
                },
            },
        )
    if not extraction.requirements:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "requirements_not_found",
                    "message": "No usable software requirements were found.",
                },
            },
        )
    return extraction


@app.post(
    "/api/v1/analyze",
    response_model=CodeAnalysisResponse,
    tags=["analysis"],
)
async def analyze_code(request_data: CodeAnalysisRequest) -> Any:
    """Extract requirements and find candidate AST locations without execution."""
    try:
        return await run_in_threadpool(_run_code_analysis, request_data)
    except ValueError as exc:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_analysis_input",
                    "message": str(exc),
                },
            },
        )


@app.get("/api/health", tags=["system"])
def health() -> dict[str, Any]:
    """Return API, pipeline, and optional security analyzer availability."""
    try:
        bandit_available = importlib.util.find_spec("bandit") is not None
    except (ImportError, ValueError):
        bandit_available = False
    code_execution = execution_sandbox_status()
    return {
        "status": "healthy",
        "api": "available",
        "pipeline": "available",
        "authentication_required": _API_TOKEN is not None,
        "sandbox_available": code_execution["enabled"],
        "code_execution": code_execution,
        "security_analyzer": {
            "name": "Bandit",
            "available": bandit_available,
        },
    }


@app.post("/api/verify", status_code=200, tags=["verification"])
@app.post("/api/analyze", status_code=200, tags=["verification"])
@app.post(
    "/api/v1/verify",
    status_code=200,
    response_model=VerificationResponse,
    tags=["verification"],
)
async def verify(request_data: VerifyRequest) -> dict[str, Any]:
    """Run the real TrustCode pipeline without blocking the ASGI event loop."""
    if not _VERIFY_SLOTS.acquire(blocking=False):
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "verification_capacity_reached",
                    "message": "All verification workers are busy. Retry shortly.",
                },
            },
        )
    try:
        try:
            result = await run_in_threadpool(_run_verification, request_data)
        except ValueError as exc:
            return JSONResponse(
                status_code=422,
                content={
                    "error": {
                        "code": "invalid_verification_input",
                        "message": str(exc),
                    },
                },
            )
        return result
    finally:
        _VERIFY_SLOTS.release()


@app.get("/api/analysis/{analysis_id}", tags=["verification"])
def get_analysis(analysis_id: str) -> Any:
    """Return the completed analysis result for this API process."""
    if _REPORT_ID_PATTERN.fullmatch(analysis_id) is None:
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "analysis_not_found", "message": "Analysis not found."}},
        )
    with _ANALYSES_LOCK:
        result = _ANALYSES.get(analysis_id)
    if result is None:
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "analysis_not_found", "message": "Analysis not found."}},
        )
    return result


@app.get("/api/reports/{report_id}", tags=["reports"])
def get_report(report_id: str) -> Any:
    """Retrieve the generated JSON report document."""
    try:
        json_path, _ = _report_paths(report_id)
        report = json.loads(json_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "report_not_found", "message": "Report not found."}},
        )
    return report


@app.get("/api/reports/{report_id}/json", tags=["reports"])
def download_json_report(report_id: str) -> Response:
    """Download a generated TrustCode JSON report."""
    try:
        json_path, _ = _report_paths(report_id)
        content = json_path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "report_not_found", "message": "Report not found."}},
        )
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{report_id}.json"'},
    )


@app.get("/api/reports/{report_id}/html", tags=["reports"])
def get_html_report(report_id: str) -> Response:
    """Retrieve a generated TrustCode HTML report."""
    try:
        _, html_path = _report_paths(report_id)
        content = html_path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "report_not_found", "message": "Report not found."}},
        )
    return HTMLResponse(content=content)
