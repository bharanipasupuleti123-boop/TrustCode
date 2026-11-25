"""Generate traceable JSON and HTML reports from TrustCode evidence.

The report builder does not inspect or execute submitted Python. Evidence is
associated to requirements only by explicit IDs already present in the
supplied records. Explanations are generated from the supplied assessment
status and evidence findings; arbitrary assessment prose is retained as
``fusion_explanation`` but is not used as the report's evidence-backed
explanation.
"""

from __future__ import annotations

import html
import json
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


_RELATIONSHIP_FIELDS = {
    "SUPPORTS": "supporting_evidence",
    "CONTRADICTS": "contradicting_evidence",
    "PARTIALLY_SUPPORTS": "partially_supporting_evidence",
    "INSUFFICIENT": "insufficient_evidence",
}
_ASSESSMENT_ID_FIELDS = {
    "SUPPORTS": "supporting_evidence_ids",
    "CONTRADICTS": "contradicting_evidence_ids",
    "PARTIALLY_SUPPORTS": "partially_supporting_evidence_ids",
    "INSUFFICIENT": "insufficient_evidence_ids",
}
_EVIDENCE_CATEGORIES = {
    "FUNCTIONAL": "functional_test_results",
    "STATIC": "static_analysis_findings",
    "AST": "static_analysis_findings",
    "QUALITY": "static_analysis_findings",
    "SECURITY": "security_findings",
    "SEMANTIC": "semantic_findings",
}
_VALID_STATUSES = {
    "SATISFIED",
    "PARTIALLY_SATISFIED",
    "NOT_SATISFIED",
    "UNKNOWN",
}
_REPORT_SCHEMA_VERSION = "1.0"


def _records(value: Any, label: str) -> list[Mapping[str, Any]]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        return [value]
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise TypeError(f"{label} must be a mapping or an iterable of mappings.")

    items = list(value)
    if any(not isinstance(item, Mapping) for item in items):
        raise TypeError(f"Every item in {label} must be a mapping.")
    return items


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _timestamp(metadata: Mapping[str, Any]) -> str:
    for key in ("run_datetime", "started_at", "timestamp"):
        value = metadata.get(key)
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, date):
            return datetime.combine(value, datetime.min.time()).isoformat()
        if isinstance(value, str) and value.strip():
            return value
    return datetime.now(timezone.utc).isoformat()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    raise TypeError(
        f"Report input contains a non-JSON-compatible value: {type(value).__name__}"
    )


def _reference_label(record: Mapping[str, Any]) -> str:
    evidence_id = _text(record.get("evidence_id"))
    finding = _text(record.get("finding"))
    if evidence_id and finding:
        return f"{evidence_id}: {finding}"
    if evidence_id:
        return f"{evidence_id} (finding text unavailable)"
    if finding:
        return finding
    return "Evidence record (ID and finding text unavailable)"


def _evidence_explanation(
    status: str,
    evidence: list[Mapping[str, Any]],
    missing_ids: list[str],
) -> str:
    if not evidence:
        if missing_ids:
            return (
                "The assessment references evidence IDs that are not present in the "
                "supplied evidence records; the requirement cannot be verified."
            )
        return (
            "No evidence was supplied for this requirement; its status is UNKNOWN "
            "and no conclusion about correctness can be drawn."
        )

    grouped: dict[str, list[str]] = {
        relationship: []
        for relationship in _RELATIONSHIP_FIELDS
    }
    for record in evidence:
        relationship = _text(record.get("relationship"))
        if relationship is not None:
            relationship = relationship.upper()
        if relationship not in _RELATIONSHIP_FIELDS:
            relationship = "INSUFFICIENT"
        grouped[relationship].append(_reference_label(record))

    if status == "UNKNOWN":
        types = {
            (_text(record.get("evidence_type")) or "").upper()
            for record in evidence
        }
        if "SECURITY" in types:
            explanation = (
                "A security finding is present, but it does not by itself verify "
                "the functional requirement."
            )
        elif "STATIC" in types or "AST" in types or "QUALITY" in types:
            explanation = (
                "Static-analysis observations do not by themselves establish "
                "the functional requirement."
            )
        else:
            explanation = (
                "The available evidence does not establish this requirement; "
                "review the listed evidence and evidence gaps."
            )
    elif status == "SATISFIED":
        if not grouped["SUPPORTS"]:
            available = "; ".join(
                f"{relationship}: {', '.join(references)}"
                for relationship, references in grouped.items()
                if references
            )
            return (
                "The supplied fusion assessment says SATISFIED, but no evidence "
                "record with relationship SUPPORTS was supplied; the status cannot "
                "be independently substantiated from these records. "
                f"Available evidence: {available}."
            )
        explanation = (
            "The available evidence supports this requirement within the verified "
            "scope; this status is not proof of correctness."
        )
    elif status == "NOT_SATISFIED":
        if not grouped["CONTRADICTS"]:
            available = "; ".join(
                f"{relationship}: {', '.join(references)}"
                for relationship, references in grouped.items()
                if references
            )
            return (
                "The supplied fusion assessment says NOT_SATISFIED, but no evidence "
                "record with relationship CONTRADICTS was supplied; the status cannot "
                "be independently substantiated from these records. "
                f"Available evidence: {available}."
            )
        explanation = "The available evidence directly contradicts this requirement."
    else:
        if not grouped["PARTIALLY_SUPPORTS"] and not (
            grouped["SUPPORTS"] and grouped["CONTRADICTS"]
        ):
            available = "; ".join(
                f"{relationship}: {', '.join(references)}"
                for relationship, references in grouped.items()
                if references
            )
            return (
                "The supplied fusion assessment says PARTIALLY_SATISFIED, but the "
                "supplied evidence does not identify partial support or a supported/"
                "contradicted split; the status cannot be independently substantiated. "
                f"Available evidence: {available}."
            )
        explanation = "The available evidence supports only part of this requirement."

    relevant = (
        grouped["SUPPORTS"]
        if status == "SATISFIED"
        else grouped["CONTRADICTS"]
        if status == "NOT_SATISFIED"
        else grouped["PARTIALLY_SUPPORTS"] + grouped["SUPPORTS"] + grouped["CONTRADICTS"]
    )
    explanation += " Evidence: " + "; ".join(relevant) + "."
    other_relationships = [
        f"{relationship}: {', '.join(references)}"
        for relationship, references in grouped.items()
        if references and relationship not in {"SUPPORTS", "CONTRADICTS", "PARTIALLY_SUPPORTS"}
    ]
    if other_relationships:
        explanation += " Other records: " + "; ".join(other_relationships) + "."
    if missing_ids:
        explanation += (
            " The assessment also references evidence not supplied here: "
            + ", ".join(missing_ids)
            + "."
        )
    return explanation


def _assessment_status(assessment: Mapping[str, Any] | None) -> str:
    if assessment is None:
        return "UNKNOWN"
    status = _text(assessment.get("status"))
    if status is None:
        return "UNKNOWN"
    status = status.upper()
    return status if status in _VALID_STATUSES else "UNKNOWN"


def _bucket_ids(assessment: Mapping[str, Any] | None, key: str) -> set[str]:
    if assessment is None:
        return set()
    raw_ids = assessment.get(key)
    if not isinstance(raw_ids, (list, tuple, set)):
        return set()
    return {item for item in raw_ids if isinstance(item, str) and item.strip()}


def _traceable_evidence(
    evidence: Mapping[str, Any],
    relationship: str,
) -> dict[str, Any]:
    tool_finding = evidence.get("tool_finding")
    tool_status = (
        _text(tool_finding.get("status")).upper()
        if isinstance(tool_finding, Mapping)
        and _text(tool_finding.get("status")) is not None
        else None
    )
    evidence_type = (_text(evidence.get("evidence_type")) or "").upper()
    if evidence_type == "FUNCTIONAL" and tool_status == "FAILED":
        classification = "FUNCTIONAL_FAILURE"
    elif evidence_type == "FUNCTIONAL" and tool_status in {
        "ERROR",
        "TIMEOUT",
        "NOT_RUN",
    }:
        classification = "TEST_EXECUTION_FAILURE"
    elif evidence_type == "SECURITY":
        classification = "SECURITY_WARNING"
    elif evidence_type in {"STATIC", "AST", "QUALITY"}:
        classification = "STATIC_ANALYSIS_WARNING"
    else:
        classification = "EVIDENCE"
    return {
        "evidence_id": evidence.get("evidence_id"),
        "requirement_id": evidence.get("requirement_id"),
        "evidence_type": evidence.get("evidence_type"),
        "classification": classification,
        "relationship": relationship,
        "source_tool": evidence.get("source_tool"),
        "source_tool_version": evidence.get("source_tool_version"),
        "finding": evidence.get("finding"),
        "file": evidence.get("file"),
        "function": evidence.get("function"),
        "line_start": evidence.get("line_start"),
        "line_end": evidence.get("line_end"),
        "severity": evidence.get("severity"),
        "confidence": evidence.get("confidence"),
        "run_id": evidence.get("run_id"),
        "tool_finding": evidence.get("tool_finding"),
    }


def _requirement_report(
    requirement: Mapping[str, Any],
    assessment: Mapping[str, Any] | None,
    evidence_records: list[Mapping[str, Any]],
) -> dict[str, Any]:
    requirement_id = _text(requirement.get("requirement_id"))
    if requirement_id is None:
        raise ValueError("Every requirement must have a non-empty requirement_id.")

    selected = [
        evidence
        for evidence in evidence_records
        if _text(evidence.get("requirement_id")) == requirement_id
    ]
    evidence_by_id = {
        evidence["evidence_id"]: evidence
        for evidence in selected
        if isinstance(evidence.get("evidence_id"), str)
        and evidence["evidence_id"].strip()
    }

    relationship_evidence: dict[str, list[dict[str, Any]]] = {
        field: []
        for field in _RELATIONSHIP_FIELDS.values()
    }
    known_ids_by_relationship: dict[str, set[str]] = {
        relationship: _bucket_ids(assessment, _ASSESSMENT_ID_FIELDS[relationship])
        for relationship in _RELATIONSHIP_FIELDS
    }
    for evidence in selected:
        relationship = _text(evidence.get("relationship"))
        if relationship is not None:
            relationship = relationship.upper()
        field = _RELATIONSHIP_FIELDS.get(relationship or "", "insufficient_evidence")
        relationship_evidence[field].append(_traceable_evidence(
            evidence,
            relationship if relationship in _RELATIONSHIP_FIELDS else "INSUFFICIENT",
        ))

    missing_references = sorted(
        evidence_id
        for evidence_ids in known_ids_by_relationship.values()
        for evidence_id in evidence_ids
        if evidence_id not in evidence_by_id
    )

    categories: dict[str, list[dict[str, Any]]] = {
        category: []
        for category in set(_EVIDENCE_CATEGORIES.values())
    }
    for evidence in selected:
        evidence_type = _text(evidence.get("evidence_type"))
        if evidence_type is None:
            continue
        category = _EVIDENCE_CATEGORIES.get(evidence_type.upper())
        relationship = _text(evidence.get("relationship"))
        if relationship is not None:
            relationship = relationship.upper()
        if relationship not in _RELATIONSHIP_FIELDS:
            relationship = "INSUFFICIENT"
        if category is not None:
            categories[category].append(_traceable_evidence(
                evidence,
                relationship,
            ))

    status = _assessment_status(assessment)
    raw_gaps = assessment.get("evidence_gaps") if assessment is not None else None
    evidence_gaps = (
        [gap for gap in raw_gaps if isinstance(gap, str)]
        if isinstance(raw_gaps, list)
        else []
    )
    if assessment is None:
        evidence_gaps.append(
            "No fusion assessment was supplied for this requirement."
        )
    if missing_references:
        evidence_gaps.append(
            "Assessment evidence IDs missing from supplied records: "
            + ", ".join(missing_references)
            + "."
        )

    explanation = _evidence_explanation(status, selected, missing_references)
    if status == "UNKNOWN" and evidence_gaps:
        explanation += " Verification gaps: " + " ".join(evidence_gaps)

    recommended_action = (
        _text(assessment.get("recommended_action"))
        if assessment is not None
        else None
    )
    if recommended_action is None:
        if status == "UNKNOWN":
            recommended_action = (
                "Add relevant evidence explicitly mapped to this requirement and "
                "resolve the listed verification gaps."
            )
        elif status == "NOT_SATISFIED":
            recommended_action = "Review contradicting evidence and address the unmet requirement."
        elif status == "PARTIALLY_SATISFIED":
            recommended_action = "Verify the remaining unsupported scope."
        else:
            recommended_action = "Review the scope and limitations of the available evidence."

    return {
        "requirement_id": requirement_id,
        "description": _text(requirement.get("description"))
        or (_text(assessment.get("description")) if assessment is not None else None),
        "status": status,
        **relationship_evidence,
        "functional_test_results": categories.get("functional_test_results", []),
        "static_analysis_findings": categories.get("static_analysis_findings", []),
        "security_findings": categories.get("security_findings", []),
        "semantic_findings": categories.get("semantic_findings", []),
        "evidence_gaps": evidence_gaps,
        "explanation": explanation,
        "fusion_explanation": (
            _text(assessment.get("explanation"))
            if assessment is not None
            else None
        ),
        "recommended_developer_action": recommended_action,
    }


def generate_report(
    requirements: Any,
    evidence_records: Any,
    assessments: Any,
    run_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a JSON-compatible report dictionary without executing code."""
    requirement_items = _records(requirements, "requirements")
    evidence_items = _records(evidence_records, "evidence_records")
    assessment_items = _records(assessments, "assessments")
    metadata = dict(run_metadata or {})
    assessments_by_id: dict[str, Mapping[str, Any]] = {}
    for assessment in assessment_items:
        requirement_id = _text(assessment.get("requirement_id"))
        if requirement_id is not None and requirement_id not in assessments_by_id:
            assessments_by_id[requirement_id] = assessment

    report_requirements = [
        _requirement_report(
            requirement,
            assessments_by_id.get(_text(requirement.get("requirement_id")) or ""),
            evidence_items,
        )
        for requirement in requirement_items
    ]

    known_requirement_ids = {
        _text(requirement.get("requirement_id"))
        for requirement in requirement_items
    }
    unmapped_or_unassociated = [
        _traceable_evidence(evidence, relationship)
        for evidence in evidence_items
        for relationship in (
            (_text(evidence.get("relationship")) or "INSUFFICIENT").upper(),
        )
        if _text(evidence.get("requirement_id")) not in known_requirement_ids
    ]
    project_id = _text(metadata.get("project_id"))
    run_id = _text(metadata.get("run_id"))
    report = {
        "report_schema_version": _REPORT_SCHEMA_VERSION,
        "project_id": project_id,
        "run_id": run_id,
        "run_datetime": _timestamp(metadata),
        "run_metadata": _json_safe(metadata),
        "requirements": report_requirements,
        "unmapped_or_unassociated_evidence": unmapped_or_unassociated,
        "analyzer_statuses": _json_safe(metadata.get("analyzer_statuses", [])),
        "trust_score": None,
        "trust_score_note": (
            "No agreed scoring implementation is available; no Trust Score is reported."
        ),
    }
    # Validate immediately so callers never receive an unserializable report.
    json.dumps(report, allow_nan=False)
    return report


def generate_json_report(
    requirements: Any,
    evidence_records: Any,
    assessments: Any,
    run_metadata: Mapping[str, Any] | None = None,
    *,
    indent: int = 2,
) -> str:
    """Generate a valid JSON string report."""
    report = generate_report(requirements, evidence_records, assessments, run_metadata)
    return json.dumps(report, ensure_ascii=False, indent=indent, allow_nan=False)


def _html_escape(value: Any) -> str:
    if value is None:
        return "Not available"
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, allow_nan=False)
    return html.escape(str(value), quote=True)


def _evidence_html(records: list[Mapping[str, Any]]) -> str:
    if not records:
        return "<p>None recorded.</p>"

    items: list[str] = []
    for record in records:
        line_start = record.get("line_start")
        line_end = record.get("line_end")
        line_range = (
            f"{line_start}-{line_end}"
            if line_start is not None and line_end is not None and line_end != line_start
            else str(line_start) if line_start is not None else "Not available"
        )
        details = [
            f"<strong>Evidence ID:</strong> {_html_escape(record.get('evidence_id'))}",
            f"<strong>Tool:</strong> {_html_escape(record.get('source_tool'))}",
            f"<strong>File:</strong> {_html_escape(record.get('file'))}",
            f"<strong>Function:</strong> {_html_escape(record.get('function'))}",
            f"<strong>Lines:</strong> {_html_escape(line_range)}",
            f"<strong>Classification:</strong> {_html_escape(record.get('classification'))}",
            f"<strong>Finding:</strong> {_html_escape(record.get('finding'))}",
            f"<strong>Severity:</strong> {_html_escape(record.get('severity'))}",
            f"<strong>Confidence:</strong> {_html_escape(record.get('confidence'))}",
        ]
        items.append("<li>" + "<br>".join(details) + "</li>")
    return "<ul>" + "".join(items) + "</ul>"


def generate_html_report(
    requirements: Any,
    evidence_records: Any,
    assessments: Any,
    run_metadata: Mapping[str, Any] | None = None,
) -> str:
    """Generate an HTML report, escaping all untrusted record content."""
    report = generate_report(requirements, evidence_records, assessments, run_metadata)
    sections: list[str] = []
    for requirement in report["requirements"]:
        status = _html_escape(requirement["status"])
        gaps = requirement["evidence_gaps"]
        gap_html = (
            "<ul>" + "".join(f"<li>{_html_escape(gap)}</li>" for gap in gaps) + "</ul>"
            if gaps
            else "<p>None recorded.</p>"
        )
        category_sections = [
            ("Supporting evidence", "supporting_evidence"),
            ("Contradicting evidence", "contradicting_evidence"),
            ("Partially supporting evidence", "partially_supporting_evidence"),
            ("Insufficient evidence", "insufficient_evidence"),
            ("Functional test results", "functional_test_results"),
            ("Static-analysis findings", "static_analysis_findings"),
            ("Security findings", "security_findings"),
            ("Semantic findings", "semantic_findings"),
        ]
        details = "".join(
            f"<section><h4>{title}</h4>{_evidence_html(requirement[key])}</section>"
            for title, key in category_sections
        )
        sections.append(
            "<article>"
            f"<h2>{_html_escape(requirement['requirement_id'])}: "
            f"{_html_escape(requirement['description'])}</h2>"
            f'<p class="status status-{status.lower()}">Status: {status}</p>'
            f"<p><strong>Explanation:</strong> {_html_escape(requirement['explanation'])}</p>"
            f"<p><strong>Recommended developer action:</strong> "
            f"{_html_escape(requirement['recommended_developer_action'])}</p>"
            f"<section><h4>Evidence gaps</h4>{gap_html}</section>"
            f"{details}</article>"
        )

    metadata = report["run_metadata"]
    unmapped = report["unmapped_or_unassociated_evidence"]
    unmapped_html = _evidence_html(unmapped)
    statuses = _html_escape(report["analyzer_statuses"])
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>TrustCode Verification Report</title>"
        "<style>"
        "body{font-family:system-ui,sans-serif;max-width:1100px;margin:2rem auto;"
        "padding:0 1rem;color:#222}article{border:1px solid #bbb;padding:1rem;"
        "margin:1rem 0;border-radius:.4rem}li{margin:.5rem 0}.status{font-weight:bold}"
        ".status-unknown{color:#7a4b00}.status-not_satisfied{color:#a00}"
        ".status-satisfied{color:#176b2c}"
        "</style></head><body>"
        "<h1>TrustCode Verification Report</h1>"
        f"<p><strong>Project:</strong> {_html_escape(report['project_id'])}</p>"
        f"<p><strong>Run:</strong> {_html_escape(report['run_id'])}</p>"
        f"<p><strong>Date and time:</strong> {_html_escape(report['run_datetime'])}</p>"
        f"<p><strong>Analyzer statuses:</strong> {statuses}</p>"
        f"<p><strong>Run metadata:</strong> {_html_escape(metadata)}</p>"
        + ("".join(sections) if sections else "<p>No requirements were supplied.</p>")
        + "<section><h2>Unmapped or unassociated evidence</h2>"
        + unmapped_html
        + "</section><p>No Trust Score is reported because no agreed scoring "
        "implementation is available. Status reflects available evidence only, "
        "not proof of correctness.</p></body></html>"
    )