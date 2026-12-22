"""Orchestrate the TrustCode verification pipeline.

Example::

    result = run_pipeline(
        source_file="submission.py",
        requirements=[{
            "requirement_id": "REQ-001",
            "description": "Return orders by descending price.",
        }],
        test_cases=[{
            "test_id": "TEST-001",
            "requirement_id": "REQ-001",
            "function": "sort_orders",
            "args": [[100, 50, 80]],
            "expected": [100, 80, 50],
        }],
        run_id="RUN-2026-001",
        execution_config={
            "test_timeout": 5.0,
            "security_timeout": 30.0,
            "bandit_executable": None,
            "report_dir": "reports/generated",
            "project_id": "trustcode-example",
        },
    )

Submitted code is only executed by ``test_runner`` in its worker process;
static analysis, fusion, and report generation do not execute it. Functional
execution is enabled only when the runner can establish its supported
OS-level sandbox; otherwise test cases are reported as ``NOT_RUN``. Bandit is
an optional Python dependency and may be unavailable. The pipeline passes its
run ID to the functional runner, so evidence and report files share the same
run identifier.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.evidence.fusion import assess_requirements
from backend.evidence.normalizer import normalize_evidence
from backend.mapping.ast_mapper import map_requirements_to_code_result
from backend.mapping.test_mapper import map_tests_to_requirements_result
from backend.reports.report_generator import (
    generate_html_report,
    generate_json_report,
)
from backend.requirements.models import (
    AtomicRequirement,
    Requirement,
    RequirementExtractionResult,
)
from backend.verification import security_analyzer, static_analyzer, test_runner


_DEFAULT_TEST_TIMEOUT = 5.0
_DEFAULT_SECURITY_TIMEOUT = 30.0


def _validate_records(value: Any, label: str) -> list[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        records = [value]
    elif isinstance(value, (str, bytes)) or value is None:
        raise TypeError(f"{label} must be a mapping or an iterable of mappings.")
    elif isinstance(value, Iterable):
        records = list(value)
    else:
        raise TypeError(f"{label} must be a mapping or an iterable of mappings.")

    if any(not isinstance(record, Mapping) for record in records):
        raise TypeError(f"Every item in {label} must be a mapping.")
    return records


def _requirement_records(value: Any) -> list[Mapping[str, Any]]:
    """Accept Person 1's result/model types and legacy serialized fields."""
    if isinstance(value, RequirementExtractionResult):
        candidates = list(value.requirements)
    elif isinstance(value, (AtomicRequirement, Requirement)):
        candidates = [value]
    elif isinstance(value, Mapping):
        candidates = [value]
    elif isinstance(value, (str, bytes)) or value is None:
        return _validate_records(value, "requirements")
    elif isinstance(value, Iterable):
        candidates = list(value)
    else:
        return _validate_records(value, "requirements")

    records: list[Mapping[str, Any]] = []
    for candidate in candidates:
        if isinstance(candidate, AtomicRequirement):
            candidate = candidate.to_dict()
        elif isinstance(candidate, Requirement):
            record = candidate.model_dump()
            record["description"] = candidate.atomic_text
            record["ambiguous"] = candidate.is_ambiguous
            candidate = record
        if not isinstance(candidate, Mapping):
            raise TypeError(
                "Every item in requirements must be a mapping or an "
                "AtomicRequirement.",
            )
        record = dict(candidate)
        if "requirement_id" not in record and "id" in record:
            record["requirement_id"] = record["id"]
        if "description" not in record and "text" in record:
            record["description"] = record["text"]
        records.append(record)
    return records


def _required_text(record: Mapping[str, Any], key: str, label: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must have a non-empty {key}.")
    return value.strip()


def _validate_test_cases(test_cases: list[Mapping[str, Any]]) -> None:
    for index, case in enumerate(test_cases):
        label = f"test_cases[{index}]"
        _required_text(case, "test_id", label)
        _required_text(case, "function", label)
        if not isinstance(case.get("args"), list):
            raise ValueError(f"{label}.args must be a list.")
        if "expected" not in case:
            raise ValueError(f"{label}.expected is required.")
        requirement_id = case.get("requirement_id")
        if requirement_id is not None and (
            not isinstance(requirement_id, str) or not requirement_id.strip()
        ):
            raise ValueError(
                f"{label}.requirement_id must be a non-empty string when supplied.",
            )
        sub_requirement_id = case.get("sub_requirement_id")
        if sub_requirement_id is not None and (
            not isinstance(sub_requirement_id, str)
            or not sub_requirement_id.strip()
        ):
            raise ValueError(
                f"{label}.sub_requirement_id must be a non-empty string when supplied.",
            )
        if sub_requirement_id is not None and requirement_id is None:
            raise ValueError(
                f"{label}.sub_requirement_id requires a requirement_id.",
            )
        expected_behavior_valid = case.get("expected_behavior_valid")
        if expected_behavior_valid is not None and not isinstance(
            expected_behavior_valid,
            bool,
        ):
            raise ValueError(f"{label}.expected_behavior_valid must be a boolean.")


def _validate_timeout(value: Any, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{key} must be a positive finite number of seconds.")
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{key} must be a positive finite number of seconds.")
    return float(value)


def _exception_summary(stage: str, exc: Exception) -> dict[str, str]:
    return {
        "status": "FAILED",
        "error": f"{stage}: {type(exc).__name__}: {exc}",
    }


def _safe_analyzer_call(
    name: str,
    call: Any,
    errors: list[str],
    warnings: list[str],
) -> tuple[Any, dict[str, Any]]:
    try:
        raw_result = call()
    except Exception as exc:
        summary = _exception_summary(name, exc)
        errors.append(summary["error"])
        return None, summary

    if name == "functional":
        results = raw_result if isinstance(raw_result, list) else []
        statuses = [
            item.get("status")
            for item in results
            if isinstance(item, Mapping)
        ]
        not_run_results = [
            item for item in results
            if isinstance(item, Mapping) and item.get("status") == "NOT_RUN"
        ]
        failures = [
            status for status in statuses
            if status in {"ERROR", "TIMEOUT", "NOT_RUN"}
        ]
        for item in not_run_results:
            test_id = item.get("test_id", "unknown")
            message = item.get("error_message") or "Functional test was not run."
            errors.append(f"functional: {test_id} was not run: {message}")
        summary = {
            "status": "COMPLETED_WITH_ERRORS" if failures else "COMPLETED",
            "result_count": len(results),
            "result_statuses": statuses,
            "assertion_failure_count": sum(status == "FAILED" for status in statuses),
            "error_count": sum(status == "ERROR" for status in statuses),
            "timeout_count": sum(status == "TIMEOUT" for status in statuses),
            "not_run_count": sum(status == "NOT_RUN" for status in statuses),
        }
        return raw_result, summary

    if name == "static":
        findings = raw_result if isinstance(raw_result, list) else []
        failures = [
            item for item in findings
            if isinstance(item, Mapping)
            and item.get("evidence_type") == "analyzer_error"
        ]
        if failures:
            messages = [
                str(item.get("finding"))
                for item in failures
                if item.get("finding")
            ]
            errors.extend(f"static: {message}" for message in messages)
            summary = {
                "status": "FAILED",
                "finding_count": len(findings) - len(failures),
                "error_count": len(failures),
                "errors": messages,
            }
        else:
            summary = {
                "status": "COMPLETED",
                "finding_count": len(findings),
                "error_count": 0,
            }
        return raw_result, summary

    if name == "security":
        if not isinstance(raw_result, Mapping):
            message = "Security analyzer returned an invalid result envelope."
            errors.append(message)
            return raw_result, {"status": "FAILED", "error": message}
        status = raw_result.get("status")
        findings = raw_result.get("findings")
        count = len(findings) if isinstance(findings, list) else 0
        summary = {
            "status": status if isinstance(status, str) else "FAILED",
            "finding_status": raw_result.get("finding_status"),
            "finding_count": count,
            "error": raw_result.get("error_message"),
            "warnings": raw_result.get("warnings", []),
        }
        if status in {"FAILED", "TIMEOUT", "NOT_INSTALLED"}:
            message = raw_result.get("error_message")
            if isinstance(message, str) and message:
                errors.append(f"security: {message}")
            else:
                warnings.append(f"Security analyzer status: {status}.")
        raw_warnings = raw_result.get("warnings")
        if isinstance(raw_warnings, list):
            warnings.extend(
                f"security: {warning}"
                for warning in raw_warnings
                if isinstance(warning, str) and warning
            )
        return raw_result, summary

    return raw_result, {"status": "COMPLETED"}


def _jsonable(value: Any) -> Any:
    """Convert supported raw analyzer data to JSON-compatible values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    raise TypeError(f"Cannot serialize pipeline value: {type(value).__name__}")


def _write_report(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def run_pipeline(
    source_file: str | Path,
    requirements: Any,
    test_cases: Any,
    run_id: str,
    execution_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute the full verification flow and return its results and paths.

    Requirements may be mappings with non-empty ``requirement_id`` values,
    legacy :class:`AtomicRequirement` records, or Person 1's
    :class:`RequirementExtractionResult`. Test cases
    use the ``test_id``, ``function``, ``args`` and ``expected`` interface
    accepted by :func:`test_runner.run_tests`;
    ``requirement_id`` is optional and is never inferred.

    Configuration keys:
      * ``test_timeout``: runner timeout, default 5 seconds.
      * ``security_timeout``: Bandit timeout, default 30 seconds.
      * ``bandit_executable``: optional path passed to Bandit.
      * ``report_dir``: output directory, default ``./trustcode-reports``.
      * ``project_id``: optional report metadata.

    Invalid top-level structures/configuration raise ``TypeError`` or
    ``ValueError`` before analyzers run. Analyzer-specific failures are
    returned in summaries/errors while the remaining stages continue.
    """
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be a non-empty string.")
    run_id = run_id.strip()
    if run_id in {".", ".."} or re.fullmatch(r"[A-Za-z0-9_.-]+", run_id) is None:
        raise ValueError(
            "run_id may contain only letters, numbers, dots, underscores, and hyphens.",
        )

    requirement_records = _requirement_records(requirements)
    test_case_records = _validate_records(test_cases, "test_cases")
    requirement_ids = [
        _required_text(requirement, "requirement_id", f"requirements[{index}]")
        for index, requirement in enumerate(requirement_records)
    ]
    if len(requirement_ids) != len(set(requirement_ids)):
        raise ValueError("Requirement IDs must be unique within a pipeline run.")
    _validate_test_cases(test_case_records)
    requirement_ids_set = set(requirement_ids)
    declared_scopes: dict[str, set[str]] = {}
    for index, requirement in enumerate(requirement_records):
        raw_scopes = requirement.get("sub_requirements", [])
        if not isinstance(raw_scopes, (list, tuple, set, frozenset)):
            raise ValueError(
                f"requirements[{index}].sub_requirements must be a collection.",
            )
        scope_ids: list[str] = []
        for scope in raw_scopes:
            if isinstance(scope, str):
                scope_id = scope.strip()
            elif isinstance(scope, Mapping):
                raw_id = scope.get("sub_requirement_id", scope.get("id"))
                scope_id = raw_id.strip() if isinstance(raw_id, str) else ""
            else:
                scope_id = ""
            if not scope_id:
                raise ValueError(
                    f"requirements[{index}].sub_requirements must contain "
                    "non-empty scope IDs.",
                )
            scope_ids.append(scope_id)
        if len(scope_ids) != len(set(scope_ids)):
            raise ValueError(
                f"requirements[{index}].sub_requirements must be unique.",
            )
        declared_scopes[requirement_ids[index]] = set(scope_ids)

    for index, case in enumerate(test_case_records):
        scope_id = case.get("sub_requirement_id")
        if scope_id is None:
            continue
        requirement_id = case.get("requirement_id")
        allowed_scopes = declared_scopes.get(requirement_id, set())
        if scope_id not in allowed_scopes:
            raise ValueError(
                f"test_cases[{index}].sub_requirement_id must match a declared "
                "scope for its requirement.",
            )
    warnings: list[str] = [
        (
            f"Test case {case['test_id']} references unknown requirement_id "
            f"{case['requirement_id']!r}; its evidence will not be associated "
            "with an input requirement."
        )
        for case in test_case_records
        if case.get("requirement_id") is not None
        and case["requirement_id"] not in requirement_ids_set
    ]

    try:
        source_path = Path(source_file).expanduser().resolve()
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid source_file path: {exc}") from exc

    if execution_config is None:
        config: dict[str, Any] = {}
    elif isinstance(execution_config, Mapping):
        config = dict(execution_config)
    else:
        raise TypeError("execution_config must be a mapping when supplied.")

    test_timeout = _validate_timeout(
        config.get("test_timeout", _DEFAULT_TEST_TIMEOUT),
        "test_timeout",
    )
    security_timeout = _validate_timeout(
        config.get("security_timeout", _DEFAULT_SECURITY_TIMEOUT),
        "security_timeout",
    )
    bandit_executable = config.get("bandit_executable")
    if bandit_executable is not None and not isinstance(bandit_executable, (str, Path)):
        raise TypeError("bandit_executable must be a path string or Path.")
    output_dir = Path(
        config.get("report_dir", Path.cwd() / "trustcode-reports"),
    ).expanduser()
    if not output_dir.is_absolute():
        output_dir = Path.cwd() / output_dir
    output_dir = output_dir.resolve()


    raw: dict[str, Any] = {}
    summaries: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    try:
        source_text = source_path.read_text(encoding="utf-8")
        mapping_result = map_requirements_to_code_result(
            source_text,
            [
                AtomicRequirement(
                    id=_required_text(
                        requirement,
                        "requirement_id",
                        f"requirements[{index}]",
                    ),
                    text=str(requirement.get("description") or ""),
                )
                for index, requirement in enumerate(requirement_records)
            ],
            file_path=str(source_path),
        ).model_dump()
        mapping_status = "COMPLETED" if mapping_result["parsed"] else "FAILED"
        if not mapping_result["parsed"]:
            errors.append(
                f"mapping: {mapping_result.get('error') or 'Source parsing failed.'}",
            )
    except (OSError, UnicodeError, ValueError, TypeError, RecursionError) as exc:
        mapping_result = {
            "parsed": False,
            "error": f"{type(exc).__name__}: {exc}",
            "locations": [],
            "mappings": [],
            "unmapped_requirement_ids": requirement_ids,
        }
        mapping_status = "FAILED"
        errors.append(f"mapping: {mapping_result['error']}")
    raw["mapping"] = mapping_result
    summaries["mapping"] = {
        "status": mapping_status,
        "mapping_count": len(mapping_result["mappings"]),
        "unmapped_requirement_count": len(mapping_result["unmapped_requirement_ids"]),
        "location_count": len(mapping_result["locations"]),
    }

    test_mapping_result = map_tests_to_requirements_result(
        test_case_records,
        requirement_records,
    )
    test_mapping = test_mapping_result.model_dump()
    summaries["test_mapping"] = {
        "status": "COMPLETED",
        "test_case_count": test_mapping_result.total_test_cases,
        "explicitly_covered_requirement_count": len(
            test_mapping_result.explicitly_referenced_requirement_ids,
        ),
        "candidate_covered_requirement_count": len(
            test_mapping_result.candidate_only_requirement_ids,
        ),
        "uncovered_requirement_count": len(
            test_mapping_result.uncovered_requirement_ids,
        ),
        "coverage_percent": test_mapping_result.coverage_percent,
    }

    if not source_path.is_file():
        errors.append(
            f"Source file is missing or is not a regular file: {source_path}",
        )
    run_datetime = datetime.now(timezone.utc).isoformat()

    raw["functional"], summaries["functional"] = _safe_analyzer_call(
        "functional",
        lambda: test_runner.run_tests(
            source_path,
            test_case_records,
            timeout=test_timeout,
            run_id=run_id,
        ),
        errors,
        warnings,
    )
    raw["static"], summaries["static"] = _safe_analyzer_call(
        "static",
        lambda: static_analyzer.analyze_source(source_path),
        errors,
        warnings,
    )
    raw["security"], summaries["security"] = _safe_analyzer_call(
        "security",
        lambda: security_analyzer.analyze_source(
            source_path,
            timeout=security_timeout,
            bandit_executable=bandit_executable,
        ),
        errors,
        warnings,
    )

    functional_results = raw["functional"]
    if not isinstance(functional_results, list):
        functional_results = []
        errors.append("functional: no structured result list was returned.")
    static_findings = raw["static"] if isinstance(raw["static"], list) else []
    security_results = raw["security"] if isinstance(raw["security"], Mapping) else {}

    try:
        normalized = normalize_evidence(
            functional_results=functional_results,
            static_findings=static_findings,
            security_findings=security_results,
        )
        summaries["evidence_normalization"] = {
            "status": "COMPLETED",
            "evidence_record_count": len(normalized),
        }
    except Exception as exc:
        normalized = []
        summaries["evidence_normalization"] = {
            "status": "FAILED",
            "error_type": type(exc).__name__,
            "error": f"Evidence normalization failed ({type(exc).__name__}).",
        }
        errors.append(f"evidence normalization failed ({type(exc).__name__}).")

    try:
        assessments = assess_requirements(requirement_records, normalized)
        summaries["evidence_fusion"] = {
            "status": "COMPLETED",
            "assessment_count": len(assessments),
        }
    except Exception as exc:
        assessments = []
        summaries["evidence_fusion"] = {
            "status": "FAILED",
            "error_type": type(exc).__name__,
            "error": f"Evidence fusion failed ({type(exc).__name__}).",
        }
        errors.append(f"evidence fusion failed ({type(exc).__name__}).")

    report_metadata = {
        "project_id": config.get("project_id"),
        "run_id": run_id,
        "run_datetime": run_datetime,
        "source_file": str(source_path),
        "original_requirements": config.get("original_requirements"),
        "analysis_status": "COMPLETED_WITH_ERRORS" if errors else "COMPLETED",
        "analyzer_statuses": summaries,
        "requirement_mappings": mapping_result,
        "test_mappings": test_mapping,
        "test_coverage": test_mapping["coverage"],
        "errors": errors,
        "warnings": warnings,
    }
    json_report_path: str | None = None
    html_report_path: str | None = None

    try:
        json_report = generate_json_report(
            requirement_records,
            normalized,
            assessments,
            report_metadata,
        )
        html_report = generate_html_report(
            requirement_records,
            normalized,
            assessments,
            report_metadata,
        )
        json_path = output_dir / f"{run_id}.json"
        html_path = output_dir / f"{run_id}.html"
        _write_report(json_path, json_report)
        json_report_path = str(json_path)
        _write_report(html_path, html_report)
        html_report_path = str(html_path)
    except Exception as exc:
        errors.append(f"report generation: {type(exc).__name__}: {exc}")

    try:
        raw_output = _jsonable(raw)
    except (TypeError, ValueError) as exc:
        raw_output = {
            name: None
            for name in ("functional", "static", "security")
        }
        errors.append(f"raw analyzer result serialization: {exc}")

    return {
        "run_id": run_id,
        "analyzer_summaries": summaries,
        "raw_analyzer_results": raw_output,
        "requirement_mappings": mapping_result,
        "test_mappings": test_mapping,
        "test_coverage": test_mapping["coverage"],
        "normalized_evidence": normalized,
        "requirement_assessments": assessments,
        "json_report_path": json_report_path,
        "html_report_path": html_report_path,
        "errors": errors,
        "warnings": warnings,
    }
