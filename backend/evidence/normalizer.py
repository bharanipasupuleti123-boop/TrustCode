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
import math
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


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
_STATUS_ALIASES = {
    "PASS": "PASSED",
    "FAIL": "FAILED",
    "NOT_EXECUTED": "NOT_RUN",
}


class EvidenceSource(str, Enum):
    """Origin of a normalized evidence record."""

    FUNCTIONAL_TEST = "FUNCTIONAL_TEST"
    STATIC_ANALYSIS = "STATIC_ANALYSIS"
    SECURITY_ANALYSIS = "SECURITY_ANALYSIS"
    AST_MAPPING = "AST_MAPPING"
    QUALITY_ANALYSIS = "QUALITY_ANALYSIS"
    SEMANTIC_ANALYSIS = "SEMANTIC_ANALYSIS"


class EvidenceRelationship(str, Enum):
    """How evidence relates to its explicitly linked requirement."""

    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    PARTIALLY_SUPPORTS = "PARTIALLY_SUPPORTS"
    INSUFFICIENT = "INSUFFICIENT"


class EvidenceRecord(BaseModel, Mapping[str, Any]):
    """Shared, validated evidence format with mapping-compatible access.

    Canonical fields describe origin, relation, location, confidence and
    details. Legacy analyzer fields remain available so existing reports and
    pipeline integrations can consume records without conversion.
    """

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    evidence_id: str = Field(min_length=1)
    requirement_id: str | None = None
    requirement_category: str | None = None
    security_relevance_confirmed: bool = False
    source: EvidenceSource
    evidence_type: str = Field(min_length=1)
    relationship: EvidenceRelationship
    summary: str = ""
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    file_path: str | None = None
    function_name: str | None = None
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime | None = None
    sub_requirement_id: str | None = None
    source_tool: str | None = None
    source_tool_version: str | None = None
    finding: str | None = None
    file: str | None = None
    function: str | None = None
    severity: str | None = None
    confidence_label: str | None = None
    run_id: str | None = None
    tool_finding: dict[str, Any] = Field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        """Provide dictionary-style access for existing fusion/report code."""
        return self.model_dump()[key]

    def __iter__(self) -> Iterator[str]:
        """Iterate field names as required by :class:`collections.abc.Mapping`."""
        return iter(self.model_dump())

    def __len__(self) -> int:
        """Return the number of serialized fields."""
        return len(self.model_dump())


def _optional_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _optional_line(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _optional_timestamp(value: Any) -> datetime | None:
    """Return a valid timestamp value or omit malformed optional metadata."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _confidence_value(record: Mapping[str, Any], *, functional: bool) -> float | None:
    """Convert numeric or Bandit-style confidence labels into a bounded score."""
    value = record.get("confidence")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if math.isfinite(value):
            return min(1.0, max(0.0, float(value)))
    if isinstance(value, str):
        confidence = {
            "HIGH": 0.9,
            "MEDIUM": 0.6,
            "LOW": 0.3,
            "UNKNOWN": 0.0,
        }.get(value.upper())
        if confidence is not None:
            return confidence
    if functional:
        status = record.get("status")
        if isinstance(status, str):
            status = _STATUS_ALIASES.get(status.upper(), status.upper())
        if status in {"PASSED", "FAILED"}:
            return 1.0
    return None


def _evidence_source(evidence_type: str) -> EvidenceSource:
    """Map internal analyzer categories to the shared evidence source enum."""
    return {
        "FUNCTIONAL": EvidenceSource.FUNCTIONAL_TEST,
        "STATIC": EvidenceSource.STATIC_ANALYSIS,
        "SECURITY": EvidenceSource.SECURITY_ANALYSIS,
        "AST": EvidenceSource.AST_MAPPING,
        "QUALITY": EvidenceSource.QUALITY_ANALYSIS,
        "SEMANTIC": EvidenceSource.SEMANTIC_ANALYSIS,
    }[evidence_type]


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
) -> EvidenceRecord | None:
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
        if status is not None:
            status = _STATUS_ALIASES.get(status, status)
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
            status = status.upper() if isinstance(status, str) else None
            if status is not None:
                status = _STATUS_ALIASES.get(status, status)
            expected = record.get("expected_output")
            actual = record.get("actual_output")
            if status in {"PASSED", "FAILED"}:
                finding = (
                    f"Test {status.lower()}: expected {expected!r}, "
                    f"got {actual!r}."
                )
            elif status is not None:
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

    confidence_label = _optional_text(record.get("confidence"))
    evidence: dict[str, Any] = {
        "evidence_id": "",
        "requirement_id": explicit_requirement_id,
        "requirement_category": _optional_text(record.get("requirement_category")),
        "security_relevance_confirmed": (
            record.get("security_relevance_confirmed") is True
        ),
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
        "confidence": _confidence_value(record, functional=functional),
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
    return EvidenceRecord(
        **evidence,
        source=_evidence_source(evidence_type),
        summary=finding or "No finding text was supplied.",
        file_path=source_file,
        function_name=function,
        details=original,
        timestamp=_optional_timestamp(record.get("timestamp")),
        confidence_label=confidence_label,
    )


def normalize_evidence(
    functional_results: Any = None,
    static_findings: Any = None,
    security_findings: Any = None,
    ast_findings: Any = None,
    quality_findings: Any = None,
    semantic_findings: Any = None,
) -> list[EvidenceRecord]:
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

    normalized: list[EvidenceRecord] = []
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
