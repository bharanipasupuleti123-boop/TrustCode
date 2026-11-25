"""Normalize verification outputs into deterministic evidence records.

The public :func:`normalize_evidence` accepts functional, static, security,
AST, quality, and semantic findings and returns records with the shared
evidence fields. Source records are retained in ``tool_finding`` so analyzer-
specific data is not lost.

Requirement IDs are copied only from an explicit ``requirement_id`` field.
Functional passes support an explicitly mapped requirement. Functional
failures contradict a requirement only when ``expected_behavior_valid`` is
explicitly true and the result includes a requirement ID. Other relationships
are neutral (``INSUFFICIENT``); no static or security observation by itself
proves or contradicts functional requirements.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any


_EVIDENCE_TYPES = {
    "functional": "FUNCTIONAL",
    "static": "STATIC",
    "security": "SECURITY",
    "quality": "QUALITY",
    "ast": "AST",
    "semantic": "SEMANTIC",
}
_RELATIONSHIPS = {
    "SUPPORTS",
    "CONTRADICTS",
    "PARTIALLY_SUPPORTS",
    "INSUFFICIENT",
}
_RESULT_STATUSES = {"PASSED", "FAILED", "ERROR", "TIMEOUT", "NOT_RUN"}


def _optional_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _optional_line(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _source_records(value: Any, *, security_wrapper: bool = False) -> list[Any]:
    """Unwrap analyzer containers without turning status into a finding."""
    if value is None:
        return []
    if security_wrapper and isinstance(value, Mapping):
        findings = value.get("findings")
        if not isinstance(findings, list):
            return []
        inherited = {
            key: value[key]
            for key in ("source_tool", "source_tool_version", "file", "run_id")
            if key in value
        }
        return [
            {**inherited, **record} if isinstance(record, Mapping) else record
            for record in findings
        ]
    if isinstance(value, Mapping):
        return [value]
    if isinstance(value, (str, bytes)):
        return []
    if isinstance(value, Iterable):
        return list(value)
    return []


def _normalize_record(
    record: Any,
    *,
    evidence_type: str,
    sequence: int,
    functional: bool = False,
) -> dict[str, Any] | None:
    if not isinstance(record, Mapping):
        return None

    if record.get("evidence_type") == "analyzer_error":
        return None

    original = dict(record)
    explicit_requirement_id = _optional_text(record.get("requirement_id"))
    explicit_sub_requirement_id = _optional_text(record.get("sub_requirement_id"))
    relationship = "INSUFFICIENT"

    if functional:
        status_value = record.get("status")
        status = status_value.upper() if isinstance(status_value, str) else None
        if status not in _RESULT_STATUSES:
            return None
        if status == "PASSED" and explicit_requirement_id is not None:
            relationship = "SUPPORTS"
        elif (
            status == "FAILED"
            and explicit_requirement_id is not None
            and record.get("expected_behavior_valid") is True
        ):
            relationship = "CONTRADICTS"

    if relationship not in _RELATIONSHIPS:
        relationship = "INSUFFICIENT"

    finding = record.get("finding")
    if finding is None and functional:
        finding = record.get("error_message")
        if finding is None:
            status = record.get("status")
            expected = record.get("expected_output")
            actual = record.get("actual_output")
            if isinstance(status, str) and status.upper() in {"PASSED", "FAILED"}:
                finding = (
                    f"Test {status.lower()}: expected {expected!r}, "
                    f"got {actual!r}."
                )
            elif isinstance(status, str):
                finding = f"Test execution status: {status}."

    if not isinstance(finding, str):
        finding = None

    source_tool = _optional_text(record.get("source_tool"))
    if source_tool is None and functional:
        source_tool = "TrustCode test runner"
    source_tool_version = _optional_text(record.get("source_tool_version"))
    source_file = _optional_text(record.get("file"))
    if source_file is None:
        source_file = _optional_text(record.get("filename"))
    if source_file is None:
        source_file = _optional_text(record.get("source_file"))

    line_start = _optional_line(record.get("line_start"))
    if line_start is None:
        line_start = _optional_line(record.get("line_number"))
    line_end = _optional_line(record.get("line_end"))
    if line_end is None:
        line_end = _optional_line(record.get("end_line"))
    if line_end is None:
        line_end = line_start
    elif line_start is not None and line_end < line_start:
        line_end = None

    function = _optional_text(record.get("function"))
    if function is None:
        function = _optional_text(record.get("function_name"))

    evidence: dict[str, Any] = {
        "evidence_id": "",
        "requirement_id": explicit_requirement_id,
        "sub_requirement_id": explicit_sub_requirement_id,
        "evidence_type": evidence_type,
        "source_tool": source_tool,
        "finding": finding,
        "relationship": relationship,
        "file": source_file,
        "function": function,
        "line_start": line_start,
        "line_end": line_end,
        "severity": _optional_text(record.get("severity")),
        "confidence": _optional_text(record.get("confidence")),
        "run_id": _optional_text(record.get("run_id")),
        "source_tool_version": source_tool_version,
        "tool_finding": original,
    }

    identity = {key: value for key, value in evidence.items() if key != "evidence_id"}
    serialized = json.dumps(
        {"sequence": sequence, "evidence": identity},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )
    evidence["evidence_id"] = "EVD-" + hashlib.sha256(
        serialized.encode("utf-8"),
    ).hexdigest()[:16]
    return evidence


def normalize_evidence(
    functional_results: Any = None,
    static_findings: Any = None,
    security_findings: Any = None,
    ast_findings: Any = None,
    quality_findings: Any = None,
    semantic_findings: Any = None,
) -> list[dict[str, Any]]:
    """Convert supported analyzer outputs into a deterministic evidence list.

    Inputs may be a single mapping or an iterable of mappings. Security
    analyzer output may be passed as its result envelope (the findings are
    extracted; failed/no-finding envelopes create no fabricated evidence).
    Analyzer-specific source data is retained in each record's
    ``tool_finding`` field. Invalid optional values are normalized to ``None``.

    Static, security, AST, quality, and semantic records receive
    ``INSUFFICIENT`` unless a future explicit, justified mapping policy is
    added. For functional results, a ``PASSED`` test supports only when
    ``requirement_id`` is supplied. A ``FAILED`` test contradicts only when
    ``requirement_id`` is supplied and ``expected_behavior_valid`` is exactly
    ``True``. Failures without that confirmation, timeouts, errors, and
    unrun tests remain ``INSUFFICIENT``.
    """
    inputs = (
        (functional_results, "FUNCTIONAL", True, False),
        (static_findings, "STATIC", False, False),
        (security_findings, "SECURITY", False, True),
        (ast_findings, "AST", False, False),
        (quality_findings, "QUALITY", False, False),
        (semantic_findings, "SEMANTIC", False, False),
    )

    normalized: list[dict[str, Any]] = []
    sequence = 0
    for source, evidence_type, functional, security_wrapper in inputs:
        for record in _source_records(source, security_wrapper=security_wrapper):
            evidence = _normalize_record(
                record,
                evidence_type=evidence_type,
                sequence=sequence,
                functional=functional,
            )
            sequence += 1
            if evidence is not None:
                normalized.append(evidence)
    return normalized