"""HTTP API tests exercising the existing verification pipeline."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from backend.api import app as api_module
from backend.api.app import app
from backend.verification import pipeline as pipeline_module
from backend.verification import test_runner

_SANDBOX_AVAILABLE = test_runner.execution_sandbox_status()["enabled"]


def _client(
    remote_ip: str = "127.0.0.1",
    *,
    raise_server_exceptions: bool = True,
) -> TestClient:
    return TestClient(
        app,
        raise_server_exceptions=raise_server_exceptions,
        client=(remote_ip, 50000),
    )


def _request_body() -> dict[str, object]:
    return {
        "project_name": "api-test",
        "requirements": "Sort values in descending order.",
        "source_code": (
            "def sort_values(values):\n"
            "    return sorted(values, reverse=True)\n"
        ),
        "test_cases": [
            {
                "test_id": "TEST-SORT",
                "requirement_id": "REQ-001",
                "function": "sort_values",
                "args": [[2, 5, 1]],
                "expected": [5, 2, 1],
            }
        ],
    }


def test_health_endpoint_and_openapi_are_available() -> None:
    client = _client()

    health = client.get("/api/health")
    openapi = client.get("/openapi.json")

    assert health.status_code == 200
    assert health.json()["status"] == "healthy"
    assert health.json()["pipeline"] == "available"
    assert health.json()["authentication_required"] is (
        api_module._API_TOKEN is not None
    )
    assert health.json()["api"] == "available"
    assert health.json()["sandbox_available"] is health.json()["code_execution"]["enabled"]
    assert health.json()["code_execution"]["enabled"] is test_runner.execution_sandbox_status()["enabled"]
    assert health.json()["code_execution"]["operational"] is health.json()["code_execution"]["enabled"]
    assert health.json()["code_execution"]["isolation"] == test_runner.execution_sandbox_status()["isolation"]
    assert "security_analyzer" in health.json()
    assert openapi.status_code == 200
    assert "/sandbox-check" not in openapi.json()["paths"]
    assert "/api/analyze" in openapi.json()["paths"]
    assert "/api/verify" in openapi.json()["paths"]


def test_health_reports_execution_disabled_without_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        api_module,
        "execution_sandbox_status",
        lambda: {
            "enabled": False,
            "operational": False,
            "isolation": "disabled-no-supported-sandbox",
            "reason": "Isolated code execution is unavailable on this service.",
        },
    )

    response = _client().get("/api/health")

    assert response.status_code == 200
    assert response.json()["sandbox_available"] is False
    assert response.json()["code_execution"]["enabled"] is False
    assert response.json()["code_execution"]["isolation"] == "disabled-no-supported-sandbox"


def test_public_clients_can_submit_verification_without_loopback_restriction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_verification = Mock(return_value={"status": "verified"})
    monkeypatch.setenv("TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION", "1")
    monkeypatch.setattr(api_module, "_run_verification", run_verification)

    response = _client("203.0.113.10").post(
        "/api/analyze",
        json=_request_body(),
        headers={"Origin": "https://trustcode-frontend.onrender.com"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == (
        "https://trustcode-frontend.onrender.com"
    )
    run_verification.assert_called_once()


def test_configured_bearer_token_protects_api_but_not_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = b"test-api-token-that-is-long-enough-123456"
    run_verification = Mock(return_value={"status": "verified"})
    monkeypatch.setattr(api_module, "_API_TOKEN", token)
    monkeypatch.setattr(api_module, "_run_verification", run_verification)
    client = _client()

    health = client.get("/api/health")
    preflight = client.options(
        "/api/analyze",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    unauthorized = client.post("/api/analyze", json=_request_body())
    authorized = client.post(
        "/api/analyze",
        json=_request_body(),
        headers={"Authorization": f"Bearer {token.decode('utf-8')}"},
    )

    assert health.status_code == 200
    assert health.json()["authentication_required"] is True
    assert preflight.status_code == 200
    assert "authorization" in preflight.headers[
        "access-control-allow-headers"
    ].lower()
    assert unauthorized.status_code == 401
    assert unauthorized.json()["error"]["code"] == "authentication_required"
    assert unauthorized.headers["www-authenticate"] == "Bearer"
    assert authorized.status_code == 200
    assert run_verification.call_count == 1


def test_configured_bearer_token_protects_public_api_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_verification = Mock(return_value={"status": "verified"})
    monkeypatch.setattr(api_module, "_API_TOKEN", b"test-api-token-that-is-long-enough-123456")
    monkeypatch.setattr(api_module, "_run_verification", run_verification)

    unauthorized = _client("203.0.113.10").post(
        "/api/analyze",
        json=_request_body(),
        headers={"Origin": "https://trustcode-frontend.onrender.com"},
    )
    authorized = _client("203.0.113.10").post(
        "/api/analyze",
        json=_request_body(),
        headers={
            "Origin": "https://trustcode-frontend.onrender.com",
            "Authorization": "Bearer test-api-token-that-is-long-enough-123456",
        },
    )

    assert unauthorized.status_code == 401
    assert unauthorized.json()["error"]["code"] == "authentication_required"
    assert unauthorized.headers["access-control-allow-origin"] == (
        "https://trustcode-frontend.onrender.com"
    )
    assert authorized.status_code == 200
    assert run_verification.call_count == 1


def test_verification_rate_limit_returns_retry_after_and_cors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "_MAX_VERIFICATIONS_PER_MINUTE", 1)
    run_verification = Mock(return_value={"status": "verified"})
    monkeypatch.setattr(api_module, "_run_verification", run_verification)
    with api_module._RATE_LIMIT_LOCK:
        api_module._VERIFICATION_REQUEST_TIMESTAMPS.clear()

    try:
        client = _client("203.0.113.10")
        headers = {"Origin": "https://trustcode-frontend.onrender.com"}
        first = client.post("/api/analyze", json=_request_body(), headers=headers)
        limited = client.post("/api/analyze", json=_request_body(), headers=headers)
    finally:
        with api_module._RATE_LIMIT_LOCK:
            api_module._VERIFICATION_REQUEST_TIMESTAMPS.clear()

    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "verification_rate_limit"
    assert int(limited.headers["retry-after"]) >= 1
    assert limited.headers["access-control-allow-origin"] == (
        "https://trustcode-frontend.onrender.com"
    )
    run_verification.assert_called_once()


def test_verification_concurrency_limit_returns_service_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FullCapacity:
        def acquire(self, blocking: bool = True) -> bool:
            return False

        def release(self) -> None:
            raise AssertionError("a slot that was not acquired must not be released")

    run_verification = Mock(
        side_effect=AssertionError("verification must not start at full capacity"),
    )
    monkeypatch.setattr(api_module, "_VERIFY_SLOTS", FullCapacity())
    monkeypatch.setattr(api_module, "_run_verification", run_verification)

    response = _client("203.0.113.10").post("/api/analyze", json=_request_body())

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "verification_capacity_reached"
    run_verification.assert_not_called()


def test_api_does_not_enable_execution_from_legacy_unsandboxed_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "_REPORT_ROOT", tmp_path)
    monkeypatch.setattr(test_runner.shutil, "which", lambda _: None)
    monkeypatch.setenv("TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION", "1")

    response = _client().post("/api/analyze", json=_request_body())

    assert response.status_code == 200
    result = response.json()
    functional = result["raw_analyzer_results"]["functional"][0]
    assert functional["status"] == "NOT_RUN"
    assert "Execution disabled" in functional["error_message"]


def test_unknown_report_is_not_disclosed_to_public_clients() -> None:
    response = _client("203.0.113.10").get(f"/api/reports/{'a' * 32}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "report_not_found"


def test_public_report_access_uses_opaque_ids_and_no_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report_id = "a" * 32
    monkeypatch.setattr(api_module, "_REPORT_ROOT", tmp_path)
    (tmp_path / f"{report_id}.json").write_text(
        json.dumps({"run_id": report_id}),
        encoding="utf-8",
    )

    response = _client("203.0.113.10").get(f"/api/reports/{report_id}")

    assert response.status_code == 200
    assert response.json()["run_id"] == report_id
    assert response.headers["cache-control"] == "no-store"


def test_report_retention_removes_oldest_generated_reports(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "_REPORT_ROOT", tmp_path)
    monkeypatch.setattr(api_module, "_MAX_REPORTS", 2)
    report_ids = ["1" * 32, "2" * 32, "3" * 32]
    for index, report_id in enumerate(report_ids):
        (tmp_path / f"{report_id}.json").write_text("{}", encoding="utf-8")
        (tmp_path / f"{report_id}.html").write_text("<html></html>", encoding="utf-8")
        os.utime(
            tmp_path / f"{report_id}.json",
            (index + 1, index + 1),
        )

    api_module._prune_old_reports(report_ids[-1])

    assert not (tmp_path / f"{report_ids[0]}.json").exists()
    assert not (tmp_path / f"{report_ids[0]}.html").exists()
    assert (tmp_path / f"{report_ids[1]}.json").exists()
    assert (tmp_path / f"{report_ids[2]}.json").exists()


@pytest.mark.skipif(not _SANDBOX_AVAILABLE, reason="Linux Bubblewrap sandbox is unavailable")
def test_verify_runs_pipeline_and_all_report_analysis_endpoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "_REPORT_ROOT", tmp_path)
    client = _client()

    verification = client.post("/api/analyze", json=_request_body())

    assert verification.status_code == 200
    result = verification.json()
    assert result["status"] == "completed"
    assert result["analysis_id"] == result["report_id"]
    assert result["analyzer_summaries"]["functional"]["status"] == "COMPLETED"
    assert result["raw_analyzer_results"]["functional"][0]["status"] == "PASSED"
    assert result["raw_analyzer_results"]["functional"][0]["function"] == "sort_values"
    assert result["requirement_assessments"][0]["requirement_id"] == "REQ-001"
    assert result["requirement_assessments"][0]["status"] == "SATISFIED"
    assert result["analyzer_summaries"]["mapping"]["status"] == "COMPLETED"
    assert result["requirement_mappings"]["mappings"][0]["requirement_id"] == "REQ-001"
    assert result["raw_analyzer_results"]["functional"][0]["source_file"] == "submission.py"

    report_id = result["report_id"]
    assert client.get(f"/api/analysis/{report_id}").json()["analysis_id"] == report_id

    report = client.get(f"/api/reports/{report_id}")
    json_download = client.get(f"/api/reports/{report_id}/json")
    html_report = client.get(f"/api/reports/{report_id}/html")

    assert report.status_code == 200
    assert report.json()["requirements"][0]["status"] == "SATISFIED"
    assert report.json()["requirement_mappings"]["mappings"][0]["requirement_id"] == "REQ-001"
    assert report.json()["run_metadata"]["source_file"] == "submission.py"
    assert json_download.status_code == 200
    assert json.loads(json_download.text)["run_id"] == report_id
    assert "attachment" in json_download.headers["content-disposition"]
    assert html_report.status_code == 200
    assert "TrustCode Verification Report" in html_report.text
    assert "Requirement-to-code mapping" in html_report.text
    assert str(tmp_path).replace("\\", "\\\\") not in json_download.text


def test_api_distinguishes_unavailable_security_analysis_from_empty_scan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "_REPORT_ROOT", tmp_path)
    unavailable = {
        "status": "NOT_INSTALLED",
        "finding_status": "NOT_AVAILABLE",
        "source_tool": "Bandit",
        "source_tool_version": "unknown",
        "file": "submission.py",
        "findings": [],
        "error_message": "Bandit is not installed or its executable was not found.",
        "warnings": [],
    }
    no_findings = {
        **unavailable,
        "status": "COMPLETED",
        "finding_status": "NO_FINDINGS",
        "source_tool_version": "1.9.4",
        "error_message": None,
    }
    analyze_security = Mock(side_effect=[unavailable, no_findings])
    monkeypatch.setattr(
        pipeline_module.security_analyzer,
        "analyze_source",
        analyze_security,
    )
    client = _client()

    unavailable_response = client.post("/api/analyze", json=_request_body())
    empty_response = client.post("/api/analyze", json=_request_body())

    assert unavailable_response.status_code == 200
    unavailable_result = unavailable_response.json()
    unavailable_summary = unavailable_result["analyzer_summaries"]["security"]
    unavailable_raw = unavailable_result["raw_analyzer_results"]["security"]
    assert unavailable_summary["status"] == "NOT_INSTALLED"
    assert unavailable_summary["finding_status"] == "NOT_AVAILABLE"
    assert unavailable_raw["finding_status"] == "NOT_AVAILABLE"
    assert any("Bandit is not installed" in error for error in unavailable_result["errors"])

    assert empty_response.status_code == 200
    empty_result = empty_response.json()
    empty_summary = empty_result["analyzer_summaries"]["security"]
    empty_raw = empty_result["raw_analyzer_results"]["security"]
    assert empty_summary["status"] == "COMPLETED"
    assert empty_summary["finding_status"] == "NO_FINDINGS"
    assert empty_raw["finding_status"] == "NO_FINDINGS"
    assert not any("security:" in error for error in empty_result["errors"])
    assert analyze_security.call_count == 2


@pytest.mark.skipif(not _SANDBOX_AVAILABLE, reason="Linux Bubblewrap sandbox is unavailable")
def test_analyze_explicit_scope_support_yields_partial_and_report_preserves_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "_REPORT_ROOT", tmp_path)
    body = _request_body()
    body["requirements"] = "Sort values in ascending and descending order."
    body["source_code"] = (
        "def sort_values(values, descending=True):\n"
        "    return sorted(values, reverse=descending)\n"
    )
    body["requirement_scopes"] = {
        "REQ-001": ["ascending", "descending"],
    }
    body["test_cases"] = [
        {
            "test_id": "TEST-ASCENDING",
            "requirement_id": "REQ-001",
            "sub_requirement_id": "ascending",
            "function": "sort_values",
            "args": [[2, 5, 1], False],
            "expected": [1, 2, 5],
        },
    ]

    response = _client().post("/api/analyze", json=body)

    assert response.status_code == 200
    result = response.json()
    assert result["requirement_assessments"][0]["status"] == "PARTIALLY_SATISFIED"
    assert result["raw_analyzer_results"]["functional"][0]["sub_requirement_id"] == "ascending"
    assert result["requirement_mappings"]["mappings"]
    report = _client().get(f"/api/reports/{result['report_id']}").json()
    assert report["requirements"][0]["sub_requirements"] == ["ascending", "descending"]
    assert result["requirement_assessments"][0]["sub_requirements"] == [
        "ascending",
        "descending",
    ]


def test_analyze_rejects_test_scope_not_declared_for_requirement() -> None:
    body = _request_body()
    body["requirement_scopes"] = {"REQ-001": ["descending"]}
    body["test_cases"][0]["sub_requirement_id"] = "ascending"

    response = _client().post("/api/analyze", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_verification_input"
    assert "declared scope" in response.json()["error"]["message"]


@pytest.mark.skipif(not _SANDBOX_AVAILABLE, reason="Linux Bubblewrap sandbox is unavailable")
def test_realistic_demo_runs_through_pipeline_and_returns_four_verdicts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "_REPORT_ROOT", tmp_path)
    demo_path = Path(__file__).parent.parent / "frontend" / "examples" / "evidence-demo.json"
    demo_request = json.loads(demo_path.read_text(encoding="utf-8"))
    client = _client()

    response = client.post("/api/analyze", json=demo_request)

    assert response.status_code == 200
    result = response.json()
    verdicts = {
        assessment["requirement_id"]: assessment["status"]
        for assessment in result["requirement_assessments"]
    }
    assert verdicts == {
        "REQ-001": "SATISFIED",
        "REQ-002": "PARTIALLY_SATISFIED",
        "REQ-003": "NOT_SATISFIED",
        "REQ-004": "UNKNOWN",
    }
    assert result["analyzer_summaries"]["security"]["status"] == "COMPLETED"
    assert any(
        finding["rule_id"] == "B307"
        for finding in result["raw_analyzer_results"]["security"]["findings"]
    )
    report = client.get(f"/api/reports/{result['report_id']}").json()
    assert {
        item["requirement_id"]: item["status"]
        for item in report["requirements"]
    } == verdicts
    assert report["original_requirements"] == demo_request["requirements"]
    assert report["analysis_summary"]["requirement_count"] == 4
    assert report["analysis_summary"]["evidence_record_count"] == len(report["evidence"])
    assert report["verdict_distribution"] == {
        "SATISFIED": 1,
        "PARTIALLY_SATISFIED": 1,
        "NOT_SATISFIED": 1,
        "UNKNOWN": 1,
    }
    assert all(
        requirement["category"] == "UNCLASSIFIED"
        and requirement["category_source"]
        == "not classified by the requirement extractor"
        for requirement in report["requirements"]
    )
    assert "Original natural-language requirements" in client.get(
        f"/api/reports/{result['report_id']}/html",
    ).text


@pytest.mark.skipif(not _SANDBOX_AVAILABLE, reason="Linux Bubblewrap sandbox is unavailable")
def test_report_records_failed_test_and_requirement_without_test_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "_REPORT_ROOT", tmp_path)
    body = {
        "project_name": "report-evidence-gaps",
        "requirements": (
            "Return the maximum value in a list. "
            "Return a greeting for the supplied name."
        ),
        "source_code": (
            "def maximum(values):\n"
            "    return min(values)\n\n"
            "def greeting(name):\n"
            "    return f'Hello, {name}'\n"
        ),
        "test_cases": [
            {
                "test_id": "TEST-MAXIMUM",
                "requirement_id": "REQ-001",
                "function": "maximum",
                "args": [[2, 5, 1]],
                "expected": 5,
            },
        ],
    }

    client = _client()
    response = client.post("/api/analyze", json=body)

    assert response.status_code == 200
    result = response.json()
    report_response = client.get(f"/api/reports/{result['report_id']}")
    json_download = client.get(f"/api/reports/{result['report_id']}/json")
    html_download = client.get(f"/api/reports/{result['report_id']}/html")

    assert report_response.status_code == 200
    report = report_response.json()
    assert report["original_requirements"] == body["requirements"]
    assert report["functional_test_results"][0]["test_status"] == "FAILED"
    assert report["functional_test_results"][0]["requirement_id"] == "REQ-001"
    assert report["requirements_without_test_evidence"] == [
        {
            "requirement_id": "REQ-002",
            "description": "Return a greeting for the supplied name.",
            "status": "UNKNOWN",
        }
    ]
    assert report["requirement_coverage"]["requirements_without_test_evidence"] == [
        "REQ-002",
    ]
    assert json.loads(json_download.text)["analysis_id"] == result["analysis_id"]
    assert "FAILED" in html_download.text
    assert "REQ-002" in html_download.text


def test_invalid_python_returns_structured_validation_error() -> None:
    client = _client()
    body = _request_body()
    body["source_code"] = "def broken(:"

    response = client.post("/api/verify", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_verification_input"
    assert "valid Python" in response.json()["error"]["message"]
    assert "Traceback" not in response.text


def test_request_validation_and_size_errors_are_structured() -> None:
    client = _client()
    invalid = _request_body()
    invalid["project_name"] = ""

    invalid_response = client.post("/api/verify", json=invalid)
    oversized_response = client.post(
        "/api/analyze",
        content=json.dumps(
            {
                **_request_body(),
                "source_code": "x" * 2_500_001,
            },
        ),
        headers={
            "content-type": "application/json",
            "Origin": "https://trustcode-frontend.onrender.com",
        },
    )

    assert invalid_response.status_code == 422
    assert invalid_response.json()["error"]["code"] == "validation_error"
    assert oversized_response.status_code == 413
    assert oversized_response.json()["error"]["code"] == "request_too_large"
    assert oversized_response.headers["access-control-allow-origin"] == (
        "https://trustcode-frontend.onrender.com"
    )


def test_whitespace_only_project_name_is_rejected_before_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_verification = Mock(
        side_effect=AssertionError("invalid project names must not start analysis"),
    )
    monkeypatch.setattr(api_module, "_run_verification", run_verification)
    body = _request_body()
    body["project_name"] = " \t\n "

    response = _client().post("/api/analyze", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert run_verification.call_count == 0


def test_unknown_or_invalid_report_and_analysis_ids_return_404() -> None:
    client = _client()

    assert client.get("/api/analysis/not-an-id").status_code == 404
    assert client.get("/api/reports/not-an-id").status_code == 404
    assert client.get("/api/reports/" + "a" * 32 + "/json").status_code == 404
    assert client.get("/api/reports/" + "a" * 32 + "/html").status_code == 404


@pytest.mark.parametrize(
    "origin",
    [
        "https://trustcode-frontend.onrender.com",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
)
def test_cors_allows_frontend_development_origins(origin: str) -> None:
    client = _client()

    response = client.options(
        "/api/verify",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_unexpected_error_does_not_expose_exception_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fail_verification = Mock(side_effect=RuntimeError("private-path-or-secret"))
    monkeypatch.setattr(api_module, "_run_verification", fail_verification)

    response = _client(raise_server_exceptions=False).post(
        "/api/verify",
        json=_request_body(),
    )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "private-path-or-secret" not in response.text
    assert "Traceback" not in response.text
