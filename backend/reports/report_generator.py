"""Generate traceable JSON and HTML reports from TrustCode evidence.

The report builder does not inspect or execute submitted Python. Evidence is
associated to requirements only by explicit IDs already present in the
supplied records. Explanations are generated from the supplied assessment
status only when it agrees with the status derived from those evidence
records; arbitrary assessment prose is retained as ``fusion_explanation`` but
is not used as the report's evidence-backed explanation.
"""

from __future__ import annotations

import html
import json
import math
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from backend.evidence.fusion import decide_status, evidence_relationship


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
_TRUST_SCORE_POINTS = {
    "SATISFIED": 100,
    "PARTIALLY_SATISFIED": 50,
    "NOT_SATISFIED": 0,
}
_REPORT_SCHEMA_VERSION = "2.0"
_STATUS_ORDER = (
    "SATISFIED",
    "PARTIALLY_SATISFIED",
    "NOT_SATISFIED",
    "UNKNOWN",
)
_CATEGORY_FIELDS = (
    "functional_test_results",
    "static_analysis_findings",
    "security_findings",
    "semantic_findings",
)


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
    requirement: Mapping[str, Any],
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
        relationship = evidence_relationship(record, requirement)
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
    if tool_status is not None:
        tool_status = {
            "PASS": "PASSED",
            "FAIL": "FAILED",
            "NOT_EXECUTED": "NOT_RUN",
        }.get(tool_status, tool_status)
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
        "analyzer": evidence.get("source_tool"),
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
        "test_id": (
            tool_finding.get("test_id")
            if isinstance(tool_finding, Mapping)
            else None
        ),
        "test_status": (
            tool_finding.get("status")
            if isinstance(tool_finding, Mapping)
            else None
        ),
        "expected_output": (
            tool_finding.get("expected_output")
            if isinstance(tool_finding, Mapping)
            else None
        ),
        "actual_output": (
            tool_finding.get("actual_output")
            if isinstance(tool_finding, Mapping)
            else None
        ),
        "execution_duration_seconds": (
            tool_finding.get("execution_duration_seconds")
            if isinstance(tool_finding, Mapping)
            else None
        ),
    }


def _requirement_report(
    requirement: Mapping[str, Any],
    assessment: Mapping[str, Any] | None,
    evidence_records: list[Mapping[str, Any]],
    mapping_record: Mapping[str, Any] | None,
    mapping_analysis: Mapping[str, Any] | None,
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
        relationship = evidence_relationship(evidence, requirement)
        field = _RELATIONSHIP_FIELDS[relationship]
        relationship_evidence[field].append(_traceable_evidence(
            evidence,
            relationship,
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
        relationship = evidence_relationship(evidence, requirement)
        if category is not None:
            categories[category].append(_traceable_evidence(
                evidence,
                relationship,
            ))

    functional_results = categories.get("functional_test_results", [])
    status_aliases = {
        "PASS": "PASSED",
        "FAIL": "FAILED",
        "NOT_EXECUTED": "NOT_RUN",
    }
    test_status_counts = {
        status: 0
        for status in ("PASSED", "FAILED", "ERROR", "TIMEOUT", "NOT_RUN", "UNKNOWN")
    }
    for test_result in functional_results:
        raw_status = _text(test_result.get("test_status"))
        status_key = raw_status.upper() if raw_status is not None else "UNKNOWN"
        status_key = status_aliases.get(status_key, status_key)
        if status_key not in test_status_counts:
            status_key = "UNKNOWN"
        test_status_counts[status_key] += 1

    relationship_counts = {
        relationship: len(relationship_evidence[field])
        for relationship, field in _RELATIONSHIP_FIELDS.items()
    }
    if mapping_analysis is None:
        mapping_status = "NOT_REPORTED"
    elif mapping_analysis.get("parsed") is not True:
        mapping_status = "ANALYSIS_FAILED"
    elif mapping_record is None or not isinstance(mapping_record.get("locations"), list) or not mapping_record["locations"]:
        mapping_status = "UNMAPPED"
    else:
        mapping_status = "CANDIDATE"

    raw_locations = mapping_record.get("locations", []) if mapping_record else []
    mapping_locations = [
        {
            "node_type": _text(location.get("node_type")),
            "name": _text(location.get("name")),
            "qualified_name": _text(location.get("qualified_name")),
            "file_path": _text(location.get("file_path")),
            "line": (
                location.get("line")
                if isinstance(location.get("line"), int)
                and not isinstance(location.get("line"), bool)
                else None
            ),
            "end_line": (
                location.get("end_line")
                if isinstance(location.get("end_line"), int)
                and not isinstance(location.get("end_line"), bool)
                else None
            ),
        }
        for location in raw_locations
        if isinstance(location, Mapping)
    ]
    raw_score = mapping_record.get("score") if mapping_record else None
    raw_confidence = mapping_record.get("confidence") if mapping_record else None
    code_mapping = {
        "status": mapping_status,
        "mapping_type": (
            _text(mapping_record.get("mapping_type")) if mapping_record else None
        ),
        "matched_keywords": (
            [
                keyword
                for keyword in mapping_record.get("matched_keywords", [])
                if isinstance(keyword, str)
            ]
            if mapping_record and isinstance(mapping_record.get("matched_keywords"), list)
            else []
        ),
        "score": (
            raw_score
            if isinstance(raw_score, int) and not isinstance(raw_score, bool)
            else None
        ),
        "confidence": (
            float(raw_confidence)
            if isinstance(raw_confidence, (int, float))
            and not isinstance(raw_confidence, bool)
            and math.isfinite(raw_confidence)
            else None
        ),
        "candidate_location_count": len(mapping_locations),
        "locations": mapping_locations,
        "error": (
            _text(mapping_analysis.get("error"))
            if mapping_status == "ANALYSIS_FAILED"
            else None
        ),
    }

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
    else:
        evidence_status = decide_status(requirement, selected)
        if status != evidence_status:
            evidence_gaps.append(
                f"Fusion assessment status {status} does not match the "
                f"evidence-derived status {evidence_status}; the report leaves "
                "this requirement UNKNOWN."
            )
            status = "UNKNOWN"
    if missing_references:
        evidence_gaps.append(
            "Assessment evidence IDs missing from supplied records: "
            + ", ".join(missing_references)
            + "."
        )

    explanation = _evidence_explanation(
        status,
        selected,
        missing_references,
        requirement,
    )
    if status == "UNKNOWN" and evidence_gaps:
        explanation += " Verification gaps: " + " ".join(evidence_gaps)

    verification_diagnostics = {
        "final_verdict": status,
        "associated_evidence_count": len(selected),
        "functional_test_count": len(functional_results),
        "functional_test_status_counts": test_status_counts,
        "passed_test_count": test_status_counts["PASSED"],
        "failed_test_count": test_status_counts["FAILED"],
        "not_run_test_count": test_status_counts["NOT_RUN"],
        "execution_error_count": test_status_counts["ERROR"],
        "timeout_count": test_status_counts["TIMEOUT"],
        "evidence_relationship_counts": relationship_counts,
        "code_mapping": code_mapping,
        "verdict_explanation": explanation,
    }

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

    raw_scopes = requirement.get("sub_requirements")
    sub_requirements: list[str] = []
    if isinstance(raw_scopes, (list, tuple, set, frozenset)):
        for scope in raw_scopes:
            if isinstance(scope, str) and scope.strip():
                sub_requirements.append(scope.strip())
            elif isinstance(scope, Mapping):
                scope_id = _text(
                    scope.get("sub_requirement_id", scope.get("id")),
                )
                if scope_id is not None:
                    sub_requirements.append(scope_id)

    return {
        "requirement_id": requirement_id,
        "index": (
            requirement.get("index")
            if isinstance(requirement.get("index"), int)
            and not isinstance(requirement.get("index"), bool)
            else None
        ),
        "category": _text(requirement.get("category")) or "UNCLASSIFIED",
        "category_source": (
            "provided"
            if _text(requirement.get("category")) is not None
            else "not classified by the requirement extractor"
        ),
        "ambiguous": (
            requirement.get("ambiguous")
            if isinstance(requirement.get("ambiguous"), bool)
            else None
        ),
        "description": _text(requirement.get("description"))
        or (_text(assessment.get("description")) if assessment is not None else None),
        "sub_requirements": sub_requirements,
        "status": status,
        **relationship_evidence,
        "functional_test_results": categories.get("functional_test_results", []),
        "static_analysis_findings": categories.get("static_analysis_findings", []),
        "security_findings": categories.get("security_findings", []),
        "semantic_findings": categories.get("semantic_findings", []),
        "verification_diagnostics": verification_diagnostics,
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
    requirement_mappings = metadata.pop("requirement_mappings", {})
    mapping_analysis = (
        requirement_mappings
        if isinstance(requirement_mappings, Mapping)
        else None
    )
    mapping_records = (
        mapping_analysis.get("mappings")
        if mapping_analysis is not None
        else None
    )
    mapping_by_requirement: dict[str, Mapping[str, Any]] = {}
    if isinstance(mapping_records, list):
        for mapping_record in mapping_records:
            if not isinstance(mapping_record, Mapping):
                continue
            requirement_id = _text(mapping_record.get("requirement_id"))
            if requirement_id is not None:
                mapping_by_requirement.setdefault(requirement_id, mapping_record)
    test_mappings = metadata.get("test_mappings", {})
    test_coverage = metadata.get("test_coverage", [])
    analyzer_statuses = metadata.get("analyzer_statuses", {})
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
            mapping_by_requirement.get(_text(requirement.get("requirement_id")) or ""),
            mapping_analysis,
        )
        for requirement in requirement_items
    ]

    known_requirement_ids = {
        requirement["requirement_id"] for requirement in report_requirements
    }
    traceable_evidence = []
    for evidence in evidence_items:
        relationship = evidence_relationship(evidence)
        traceable_evidence.append(_traceable_evidence(evidence, relationship))

    evidence_by_category = {
        category: [
            item
            for item in traceable_evidence
            if _EVIDENCE_CATEGORIES.get(
                (_text(item.get("evidence_type")) or "").upper(),
            ) == category
        ]
        for category in _CATEGORY_FIELDS
    }
    unmapped_or_unassociated = [
        item
        for item in traceable_evidence
        if item.get("requirement_id") not in known_requirement_ids
    ]

    mapping_records = (
        requirement_mappings.get("mappings")
        if isinstance(requirement_mappings, Mapping)
        else None
    )
    mapped_ids = set()
    if isinstance(mapping_records, list):
        for mapping in mapping_records:
            if not isinstance(mapping, Mapping):
                continue
            requirement_id = _text(mapping.get("requirement_id"))
            locations = mapping.get("locations")
            has_location = isinstance(locations, list) and bool(locations)
            if (
                requirement_id is not None
                and (mapping.get("has_evidence") is True or has_location)
            ):
                mapped_ids.add(requirement_id)
    declared_unmapped_ids = (
        requirement_mappings.get("unmapped_requirement_ids")
        if isinstance(requirement_mappings, Mapping)
        else None
    )
    if isinstance(declared_unmapped_ids, list):
        unmapped_ids = {
            item for item in declared_unmapped_ids
            if isinstance(item, str) and item in known_requirement_ids
        }
    elif (
        isinstance(requirement_mappings, Mapping)
        and requirement_mappings.get("parsed") is True
    ):
        unmapped_ids = known_requirement_ids - mapped_ids
    else:
        unmapped_ids = set()
    requirements_by_id = {
        item["requirement_id"]: item for item in report_requirements
    }
    unmapped_requirements = [
        {
            "requirement_id": requirement_id,
            "description": requirements_by_id[requirement_id]["description"],
            "category": requirements_by_id[requirement_id]["category"],
        }
        for requirement_id in sorted(unmapped_ids)
    ]

    verdict_distribution = {
        status: sum(item["status"] == status for item in report_requirements)
        for status in _STATUS_ORDER
    }
    requirements_without_test_evidence = [
        {
            "requirement_id": item["requirement_id"],
            "description": item["description"],
            "status": item["status"],
        }
        for item in report_requirements
        if not item["functional_test_results"]
    ]
    requirements_without_evidence = [
        item["requirement_id"]
        for item in report_requirements
        if not any(
            evidence.get("requirement_id") == item["requirement_id"]
            for evidence in traceable_evidence
        )
    ]
    requirements_with_evidence = len(report_requirements) - len(
        requirements_without_evidence,
    )
    requirement_count = len(report_requirements)
    evidence_coverage = (
        round(requirements_with_evidence * 100 / requirement_count, 1)
        if requirement_count
        else None
    )
    requirements_with_usable_evidence = 0
    requirements_with_only_insufficient_evidence = 0
    requirements_with_candidate_code_mappings = 0
    for item in report_requirements:
        diagnostics = item["verification_diagnostics"]
        relationship_counts = diagnostics["evidence_relationship_counts"]
        usable_count = sum(
            relationship_counts[relationship]
            for relationship in ("SUPPORTS", "CONTRADICTS", "PARTIALLY_SUPPORTS")
        )
        if usable_count:
            requirements_with_usable_evidence += 1
        elif diagnostics["associated_evidence_count"]:
            requirements_with_only_insufficient_evidence += 1
        if diagnostics["code_mapping"]["status"] == "CANDIDATE":
            requirements_with_candidate_code_mappings += 1
    unknown_requirement_count = verdict_distribution["UNKNOWN"]
    known_requirement_count = requirement_count - unknown_requirement_count
    known_status_coverage = (
        round(known_requirement_count * 100 / requirement_count, 1)
        if requirement_count
        else None
    )
    contradictory_finding_count = sum(
        len(item["contradicting_evidence"]) for item in report_requirements
    )

    conflicting_evidence = []
    for item in report_requirements:
        supporting_ids = [
            evidence.get("evidence_id")
            for evidence in item["supporting_evidence"]
            if evidence.get("evidence_id")
        ]
        contradicting_ids = [
            evidence.get("evidence_id")
            for evidence in item["contradicting_evidence"]
            if evidence.get("evidence_id")
        ]
        if supporting_ids and contradicting_ids:
            conflicting_evidence.append(
                {
                    "requirement_id": item["requirement_id"],
                    "supporting_evidence_ids": supporting_ids,
                    "contradicting_evidence_ids": contradicting_ids,
                },
            )

    unknown_requirements = [
        item for item in report_requirements if item["status"] == "UNKNOWN"
    ]
    insufficient_evidence = [
        item
        for item in traceable_evidence
        if item["relationship"] == "INSUFFICIENT"
    ]
    incomplete_analyzers = []
    if isinstance(analyzer_statuses, Mapping):
        for analyzer, status_value in analyzer_statuses.items():
            status = (
                _text(status_value.get("status"))
                if isinstance(status_value, Mapping)
                else _text(status_value)
            )
            if status is not None and status not in {
                "COMPLETED",
                "COMPLETED_WITH_FINDINGS",
                "NO_FINDINGS",
            }:
                incomplete_analyzers.append(
                    {"analyzer": str(analyzer), "status": status},
                )

    errors = metadata.get("errors", [])
    warnings = metadata.get("warnings", [])
    if not isinstance(errors, list):
        errors = []
    if not isinstance(warnings, list):
        warnings = []
    analysis_status = _text(metadata.get("analysis_status"))
    if analysis_status is None:
        analysis_status = (
            "COMPLETED_WITH_ERRORS"
            if errors or incomplete_analyzers
            else "COMPLETED"
        )

    recommended_next_actions = [
        {
            "requirement_id": item["requirement_id"],
            "action": item["recommended_developer_action"],
            "basis": "requirement assessment",
        }
        for item in report_requirements
        if item["recommended_developer_action"]
    ]
    recommended_next_actions.extend(
        {
            "requirement_id": item["requirement_id"],
            "action": (
                f"Add a functional test explicitly mapped to "
                f"{item['requirement_id']}."
            ),
            "basis": "no functional test evidence is associated with this requirement",
        }
        for item in requirements_without_test_evidence
    )
    recommended_next_actions.extend(
        {
            "requirement_id": None,
            "action": (
                f"Review the {item['analyzer']} analyzer status ({item['status']}) "
                "before drawing conclusions."
            ),
            "basis": "analyzer status",
        }
        for item in incomplete_analyzers
    )

    limitations = [
        (
            "Requirement-to-code mappings are heuristic navigation hints and do "
            "not contribute to verdicts."
        ),
        (
            "Static and security findings are observations; they do not by "
            "themselves establish functional correctness."
        ),
        (
            "Verdicts reflect only the supplied requirements, test cases, source, "
            "and analyzer outputs; they are not proof of correctness."
        ),
        "The Trust Score summarizes requirement verdicts; it is not a measure of code quality or a security guarantee.",
    ]
    if _text(metadata.get("original_requirements")) is None:
        limitations.append(
            "The original natural-language requirements were not supplied to the report generator.",
        )

    project_id = _text(metadata.get("project_id"))
    run_id = _text(metadata.get("run_id"))
    timestamp = _timestamp(metadata)
    coverage = {
        "requirement_count": requirement_count,
        "requirements_with_evidence": requirements_with_evidence,
        "requirements_without_evidence": requirements_without_evidence,
        "evidence_coverage_percent": evidence_coverage,
        "requirements_with_usable_evidence": requirements_with_usable_evidence,
        "requirements_with_only_insufficient_evidence": (
            requirements_with_only_insufficient_evidence
        ),
        "known_requirement_count": known_requirement_count,
        "unknown_requirement_count": unknown_requirement_count,
        "known_status_coverage_percent": known_status_coverage,
        "known_evidence_coverage_percent": known_status_coverage,
        "contradictory_finding_count": contradictory_finding_count,
        "requirements_with_functional_tests": (
            requirement_count - len(requirements_without_test_evidence)
        ),
        "requirements_without_test_evidence": [
            item["requirement_id"]
            for item in requirements_without_test_evidence
        ],
        "requirements_with_code_mapping": len(mapped_ids & known_requirement_ids),
        "requirements_with_candidate_code_mappings": (
            requirements_with_candidate_code_mappings
        ),
        "unmapped_requirement_ids": sorted(unmapped_ids),
    }
    functional_status_distribution: dict[str, int] = {}
    status_aliases = {
        "PASS": "PASSED",
        "FAIL": "FAILED",
        "NOT_EXECUTED": "NOT_RUN",
    }
    for evidence in evidence_by_category["functional_test_results"]:
        raw_status = _text(evidence.get("test_status"))
        status = raw_status.upper() if raw_status is not None else "UNKNOWN"
        status = status_aliases.get(status, status)
        functional_status_distribution[status] = (
            functional_status_distribution.get(status, 0) + 1
        )
    summary = {
        "analysis_status": analysis_status,
        "requirement_count": requirement_count,
        "evidence_record_count": len(traceable_evidence),
        "requirements_with_evidence": requirements_with_evidence,
        "requirements_without_evidence": len(requirements_without_evidence),
        "functional_test_count": len(evidence_by_category["functional_test_results"]),
        "functional_tests_passed": functional_status_distribution.get("PASSED", 0),
        "functional_tests_failed": functional_status_distribution.get("FAILED", 0),
        "functional_tests_not_run": functional_status_distribution.get("NOT_RUN", 0),
        "functional_test_execution_errors": functional_status_distribution.get("ERROR", 0),
        "functional_test_timeouts": functional_status_distribution.get("TIMEOUT", 0),
        "requirements_with_usable_evidence": requirements_with_usable_evidence,
        "requirements_with_only_insufficient_evidence": (
            requirements_with_only_insufficient_evidence
        ),
        "mapped_test_count": (
            test_mappings.get("total_test_cases", 0)
            if isinstance(test_mappings, Mapping)
            else 0
        ),
        "test_mapping_coverage_percent": (
            test_mappings.get("coverage_percent")
            if isinstance(test_mappings, Mapping)
            else None
        ),
        "static_finding_count": len(evidence_by_category["static_analysis_findings"]),
        "security_finding_count": len(evidence_by_category["security_findings"]),
        "known_requirement_count": known_requirement_count,
        "unknown_requirement_count": unknown_requirement_count,
        "known_status_coverage_percent": known_status_coverage,
        "known_evidence_coverage_percent": known_status_coverage,
        "contradictory_finding_count": contradictory_finding_count,
        "verdict_distribution": verdict_distribution,
        "functional_test_status_distribution": functional_status_distribution,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    scored_requirements = [
        item for item in report_requirements
        if item["status"] in _TRUST_SCORE_POINTS
    ]
    trust_score = (
        int(
            sum(_TRUST_SCORE_POINTS[item["status"]] for item in scored_requirements)
            / len(scored_requirements)
            + 0.5,
        )
        if scored_requirements
        else None
    )
    report = {
        "report_schema_version": _REPORT_SCHEMA_VERSION,
        "project_id": project_id,
        "project_name": project_id,
        "run_id": run_id,
        "analysis_id": run_id,
        "run_datetime": timestamp,
        "original_requirements": _text(metadata.get("original_requirements")),
        "run_metadata": _json_safe(metadata),
        "analysis_summary": summary,
        "requirement_coverage": coverage,
        "verdict_distribution": verdict_distribution,
        "requirements": report_requirements,
        "requirement_mappings": _json_safe(requirement_mappings),
        "test_mappings": _json_safe(test_mappings),
        "test_coverage": _json_safe(test_coverage),
        "evidence": traceable_evidence,
        **evidence_by_category,
        "unmapped_requirements": unmapped_requirements,
        "requirements_without_test_evidence": requirements_without_test_evidence,
        "unknown_or_incomplete_evidence": {
            "unknown_requirements": [
                {
                    "requirement_id": item["requirement_id"],
                    "description": item["description"],
                    "evidence_gaps": item["evidence_gaps"],
                }
                for item in unknown_requirements
            ],
            "insufficient_evidence": insufficient_evidence,
            "incomplete_analyzers": incomplete_analyzers,
            "analysis_errors": _json_safe(errors),
            "analysis_warnings": _json_safe(warnings),
        },
        "conflicting_evidence": conflicting_evidence,
        "contradictory_finding_count": contradictory_finding_count,
        "unmapped_or_unassociated_evidence": unmapped_or_unassociated,
        "analyzer_statuses": _json_safe(analyzer_statuses),
        "limitations": limitations,
        "recommended_next_actions": recommended_next_actions,
        "known_requirement_count": known_requirement_count,
        "unknown_requirement_count": unknown_requirement_count,
        "known_status_coverage_percent": known_status_coverage,
        "known_evidence_coverage_percent": known_status_coverage,
        "trust_score": trust_score,
        "trust_score_note": (
            "Average of requirements with conclusive evidence: satisfied = 100, partially satisfied = 50, and not satisfied = 0. Unknown or unverified requirements are excluded. N/A means no requirement had a conclusive outcome. This is an evidence summary for the submitted requirements, not a general code quality or security rating."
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
        return '<p class="empty">None recorded.</p>'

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
        if record.get("test_id") is not None:
            details.extend(
                [
                    f"<strong>Test ID:</strong> {_html_escape(record.get('test_id'))}",
                    f"<strong>Test status:</strong> {_html_escape(record.get('test_status'))}",
                    f"<strong>Expected output:</strong> {_html_escape(record.get('expected_output'))}",
                    f"<strong>Actual output:</strong> {_html_escape(record.get('actual_output'))}",
                    (
                        "<strong>Duration (seconds):</strong> "
                        f"{_html_escape(record.get('execution_duration_seconds'))}"
                    ),
                ],
            )
        tool_finding = record.get("tool_finding")
        if tool_finding is not None:
            details.append(
                "<details><summary>Analyzer record</summary><pre>"
                f"{_html_escape(tool_finding)}</pre></details>"
            )
        evidence_id = _html_escape(record.get("evidence_id"))
        finding = _html_escape(record.get("finding"))
        items.append(
            "<details class=\"evidence-item\"><summary>"
            f"<strong>{evidence_id}</strong> &middot; {finding}</summary>"
            "<div class=\"evidence-details\">" + "<br>".join(details) + "</div>"
            "</details>"
        )
    return "".join(items)


def _evidence_table(
    records: list[Mapping[str, Any]],
    *,
    functional: bool = False,
) -> str:
    if not records:
        return '<p class="empty">None recorded.</p>'

    rows: list[str] = []
    for record in records:
        line_start = record.get("line_start")
        line_end = record.get("line_end")
        line_range = (
            f"{line_start}-{line_end}"
            if line_start is not None and line_end is not None and line_end != line_start
            else str(line_start) if line_start is not None else "Not available"
        )
        if functional:
            status = _text(record.get("test_status")) or "UNKNOWN"
            rows.append(
                "<tr>"
                f"<td>{_html_escape(record.get('test_id'))}</td>"
                f"<td>{_html_escape(record.get('requirement_id'))}</td>"
                f'<td><span class="badge status-{_html_escape(status.lower())}">'
                f"{_html_escape(status)}</span></td>"
                f"<td>{_html_escape(record.get('expected_output'))}</td>"
                f"<td>{_html_escape(record.get('actual_output'))}</td>"
                f"<td>{_html_escape(record.get('source_tool'))}</td>"
                f"<td>{_html_escape(record.get('finding'))}</td>"
                "</tr>"
            )
        else:
            rows.append(
                "<tr>"
                f"<td>{_html_escape(record.get('evidence_id'))}</td>"
                f"<td>{_html_escape(record.get('requirement_id'))}</td>"
                f"<td>{_html_escape(record.get('source_tool'))}</td>"
                f"<td>{_html_escape(record.get('severity'))}</td>"
                f"<td>{_html_escape(record.get('file'))}:{_html_escape(line_range)}</td>"
                f"<td>{_html_escape(record.get('finding'))}</td>"
                "</tr>"
            )
    if functional:
        headings = (
            "<th>Test ID</th><th>Requirement</th><th>Status</th>"
            "<th>Expected</th><th>Actual</th><th>Analyzer</th><th>Finding</th>"
        )
    else:
        headings = (
            "<th>Evidence ID</th><th>Requirement</th><th>Analyzer</th>"
            "<th>Severity</th><th>Location</th><th>Finding</th>"
        )
    return (
        '<div class="table-wrap"><table><thead><tr>'
        + headings
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def _requirement_mappings_html(value: Any) -> str:
    if not isinstance(value, Mapping):
        return "<p>Code mapping was not returned by the pipeline.</p>"
    if value.get("parsed") is not True:
        return (
            "<p>Code mapping was unavailable: "
            f"{_html_escape(value.get('error'))}</p>"
        )
    mappings = value.get("mappings")
    if not isinstance(mappings, list) or not mappings:
        return "<p>No keyword-matched code locations were found.</p>"

    items: list[str] = []
    for mapping in mappings:
        if not isinstance(mapping, Mapping):
            continue
        locations = mapping.get("locations")
        rendered_locations: list[str] = []
        if isinstance(locations, list):
            for location in locations:
                if not isinstance(location, Mapping):
                    continue
                rendered_locations.append(
                    f"{_html_escape(location.get('node_type'))} "
                    f"{_html_escape(location.get('name'))} "
                    f"(line {_html_escape(location.get('line'))})",
                )
        matched_keywords = mapping.get("matched_keywords")
        keyword_text = (
            ", ".join(
                _html_escape(keyword)
                for keyword in matched_keywords
                if isinstance(keyword, str)
            )
            if isinstance(matched_keywords, list)
            else ""
        )
        items.append(
            "<li><strong>"
            f"{_html_escape(mapping.get('requirement_id'))}</strong>: "
            f"matched keywords [{keyword_text}]. "
            + (
                "Locations: " + ", ".join(rendered_locations) + "."
                if rendered_locations
                else "No locations."
            )
            + "</li>"
        )
    return "<ul>" + "".join(items) + "</ul>"


def _test_mappings_html(value: Any, coverage: Any) -> str:
    if not isinstance(value, Mapping):
        return "<p>Test-to-requirement mapping was not returned by the pipeline.</p>"
    mappings = value.get("mappings")
    if not isinstance(mappings, list) or not mappings:
        mapping_table = '<p class="empty">No test cases were supplied.</p>'
    else:
        rows: list[str] = []
        for mapping in mappings:
            if not isinstance(mapping, Mapping):
                continue
            requirement_ids = mapping.get("requirement_ids")
            linked_ids = (
                ", ".join(_html_escape(item) for item in requirement_ids)
                if isinstance(requirement_ids, list) and requirement_ids
                else "Unmapped"
            )
            rows.append(
                "<tr>"
                f"<td>{_html_escape(mapping.get('test_id'))}</td>"
                f"<td>{linked_ids}</td>"
                f"<td>{_html_escape(mapping.get('mapping_type'))}</td>"
                f"<td>{_html_escape(mapping.get('confidence'))}</td>"
                "</tr>"
            )
        mapping_table = (
            '<div class="table-wrap"><table><thead><tr>'
            "<th>Test ID</th><th>Candidate requirement IDs</th>"
            "<th>Mapping type</th><th>Confidence</th>"
            "</tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table></div>"
        )

    coverage_rows: list[str] = []
    if isinstance(coverage, list):
        for item in coverage:
            if not isinstance(item, Mapping):
                continue
            test_ids = item.get("test_ids")
            rendered_ids = (
                ", ".join(_html_escape(test_id) for test_id in test_ids)
                if isinstance(test_ids, list) and test_ids
                else "None"
            )
            coverage_rows.append(
                "<tr>"
                f"<td>{_html_escape(item.get('requirement_id'))}</td>"
                f"<td>{_html_escape(item.get('mapping_status'))}</td>"
                f"<td>{rendered_ids}</td>"
                "</tr>"
            )
    coverage_table = (
        '<div class="table-wrap"><table><thead><tr>'
        "<th>Requirement ID</th><th>Coverage mapping</th><th>Test IDs</th>"
        "</tr></thead><tbody>"
        + "".join(coverage_rows)
        + "</tbody></table></div>"
        if coverage_rows
        else '<p class="empty">No requirement coverage records are available.</p>'
    )
    return (
        f"<p>Candidate coverage: {_html_escape(value.get('coverage_percent', 0))}% "
        f"({_html_escape(value.get('total_test_cases', 0))} test cases).</p>"
        + mapping_table
        + "<h3>Requirement-level test coverage</h3>"
        + coverage_table
    )


def generate_html_report(
    requirements: Any,
    evidence_records: Any,
    assessments: Any,
    run_metadata: Mapping[str, Any] | None = None,
) -> str:
    """Generate an HTML report, escaping all untrusted record content."""
    report = generate_report(requirements, evidence_records, assessments, run_metadata)
    summary = report["analysis_summary"]
    coverage = report["requirement_coverage"]
    metadata_rows = "".join(
        "<tr>"
        f"<th>{_html_escape(label)}</th><td>{_html_escape(value)}</td>"
        "</tr>"
        for label, value in (
            ("Project", report["project_name"]),
            ("Analysis ID", report["analysis_id"]),
            ("Run date", report["run_datetime"]),
            ("Analysis status", summary["analysis_status"]),
            ("Source file", report["run_metadata"].get("source_file")),
        )
    )
    original_requirements = report["original_requirements"]
    original_requirements_html = (
        f"<pre>{_html_escape(original_requirements)}</pre>"
        if original_requirements is not None
        else '<p class="empty">Original natural-language requirements were not provided.</p>'
    )

    verdict_rows = "".join(
        "<tr>"
        f'<td><span class="badge status-{_html_escape(status.lower())}">'
        f"{_html_escape(status)}</span></td><td>{count}</td></tr>"
        for status, count in report["verdict_distribution"].items()
    )
    requirement_rows = "".join(
        "<tr>"
        f"<td>{_html_escape(item['requirement_id'])}</td>"
        f"<td>{_html_escape(item['category'])}</td>"
        f"<td>{_html_escape(item['description'])}</td>"
        f'<td><span class="badge status-{_html_escape(item["status"].lower())}">'
        f"{_html_escape(item['status'])}</span></td>"
        f"<td>{item['verification_diagnostics']['functional_test_count']}</td>"
        f"<td>{item['verification_diagnostics']['passed_test_count']}</td>"
        f"<td>{item['verification_diagnostics']['failed_test_count']}</td>"
        f"<td>{item['verification_diagnostics']['not_run_test_count']}</td>"
        f"<td>{item['verification_diagnostics']['associated_evidence_count']}</td>"
        f"<td>{item['verification_diagnostics']['code_mapping']['candidate_location_count']}</td>"
        "</tr>"
        for item in report["requirements"]
    )
    if not requirement_rows:
        requirement_rows = '<tr><td colspan="10" class="empty">No atomic requirements were supplied.</td></tr>'

    requirement_details = []
    category_sections = (
        ("Supporting evidence", "supporting_evidence"),
        ("Contradicting evidence", "contradicting_evidence"),
        ("Partially supporting evidence", "partially_supporting_evidence"),
        ("Insufficient evidence", "insufficient_evidence"),
    )
    for requirement in report["requirements"]:
        status = requirement["status"]
        diagnostics = requirement["verification_diagnostics"]
        test_counts = diagnostics["functional_test_status_counts"]
        mapping = diagnostics["code_mapping"]
        mapping_locations = [
            f"{location.get('qualified_name') or location.get('name') or 'unknown'}"
            + (
                f" (line {location['line']})"
                if location.get("line") is not None
                else ""
            )
            for location in mapping["locations"]
        ]
        mapping_summary = (
            f"{mapping['status']}: "
            + (", ".join(mapping_locations) if mapping_locations else "no candidate locations")
        )
        if mapping["error"]:
            mapping_summary += f" ({mapping['error']})"
        relation_counts = diagnostics["evidence_relationship_counts"]
        diagnostics_html = (
            "<section><h4>Verification diagnostics</h4><ul>"
            f"<li>Associated evidence records: {diagnostics['associated_evidence_count']}</li>"
            f"<li>Functional tests: {diagnostics['functional_test_count']} total; "
            f"{test_counts['PASSED']} passed, {test_counts['FAILED']} failed, "
            f"{test_counts['NOT_RUN']} not run, {test_counts['ERROR']} execution errors, "
            f"{test_counts['TIMEOUT']} timed out.</li>"
            f"<li>Evidence relationships: supports {relation_counts['SUPPORTS']}, "
            f"contradicts {relation_counts['CONTRADICTS']}, "
            f"partially supports {relation_counts['PARTIALLY_SUPPORTS']}, "
            f"insufficient {relation_counts['INSUFFICIENT']}.</li>"
            f"<li>Code mapping (candidate only): {_html_escape(mapping_summary)}; "
            f"matched keywords: {_html_escape(', '.join(mapping['matched_keywords']) or 'none')}.</li>"
            "</ul></section>"
        )
        evidence_sections = "".join(
            "<details><summary>"
            f"{title} ({len(requirement[key])})</summary>"
            f"{_evidence_html(requirement[key])}</details>"
            for title, key in category_sections
        )
        gaps = (
            "<ul>"
            + "".join(
                f"<li>{_html_escape(gap)}</li>"
                for gap in requirement["evidence_gaps"]
            )
            + "</ul>"
            if requirement["evidence_gaps"]
            else '<p class="empty">None recorded.</p>'
        )
        requirement_details.append(
            "<article class=\"requirement-card\">"
            "<header><div>"
            f"<p class=\"eyebrow\">{_html_escape(requirement['requirement_id'])} "
            f"&middot; {_html_escape(requirement['category'])}</p>"
            f"<h3>{_html_escape(requirement['description'])}</h3>"
            "</div>"
            f'<span class="badge status-{_html_escape(status.lower())}">'
            f"{_html_escape(status)}</span></header>"
            f"<p>{_html_escape(requirement['explanation'])}</p>"
            f"<p><strong>Recommended next action:</strong> "
            f"{_html_escape(requirement['recommended_developer_action'])}</p>"
            f"{diagnostics_html}"
            f"<section><h4>Evidence gaps</h4>{gaps}</section>"
            f"{evidence_sections}</article>"
        )

    def id_table(items: list[Mapping[str, Any]], columns: tuple[tuple[str, str], ...]) -> str:
        if not items:
            return '<p class="empty">None recorded.</p>'
        headings = "".join(f"<th>{_html_escape(title)}</th>" for title, _ in columns)
        rows = "".join(
            "<tr>"
            + "".join(
                f"<td>{_html_escape(item.get(key))}</td>"
                for _, key in columns
            )
            + "</tr>"
            for item in items
        )
        return (
            '<div class="table-wrap"><table><thead><tr>'
            + headings
            + "</tr></thead><tbody>"
            + rows
            + "</tbody></table></div>"
        )

    unmapped_requirements_html = id_table(
        report["unmapped_requirements"],
        (("Requirement ID", "requirement_id"), ("Category", "category"), ("Requirement", "description")),
    )
    no_test_evidence_html = id_table(
        report["requirements_without_test_evidence"],
        (("Requirement ID", "requirement_id"), ("Status", "status"), ("Requirement", "description")),
    )
    unknown_data = report["unknown_or_incomplete_evidence"]
    unknown_requirements_html = id_table(
        unknown_data["unknown_requirements"],
        (("Requirement ID", "requirement_id"), ("Requirement", "description"), ("Evidence gaps", "evidence_gaps")),
    )
    incomplete_analyzers_html = id_table(
        unknown_data["incomplete_analyzers"],
        (("Analyzer", "analyzer"), ("Status", "status")),
    )
    conflict_rows = "".join(
        "<tr>"
        f"<td>{_html_escape(item['requirement_id'])}</td>"
        f"<td>{_html_escape(item['supporting_evidence_ids'])}</td>"
        f"<td>{_html_escape(item['contradicting_evidence_ids'])}</td>"
        "</tr>"
        for item in report["conflicting_evidence"]
    ) or '<tr><td colspan="3" class="empty">No requirement has both supporting and contradicting evidence.</td></tr>'
    conflict_table = (
        '<div class="table-wrap"><table><thead><tr><th>Requirement ID</th>'
        "<th>Supporting evidence IDs</th><th>Contradicting evidence IDs</th>"
        "</tr></thead><tbody>"
        + conflict_rows
        + "</tbody></table></div>"
    )
    limitations_html = "".join(
        f"<li>{_html_escape(item)}</li>" for item in report["limitations"]
    )
    actions_html = "".join(
        "<li>"
        + (
            f"<strong>{_html_escape(item['requirement_id'])}:</strong> "
            if item["requirement_id"]
            else ""
        )
        + f"{_html_escape(item['action'])} "
        + f"<span class=\"muted\">({_html_escape(item['basis'])})</span></li>"
        for item in report["recommended_next_actions"]
    ) or '<li class="empty">No additional next actions were generated from the analysis data.</li>'
    analysis_errors_html = "".join(
        f"<li>{_html_escape(item)}</li>" for item in unknown_data["analysis_errors"]
    ) or '<li class="empty">None recorded.</li>'
    analysis_warnings_html = "".join(
        f"<li>{_html_escape(item)}</li>" for item in unknown_data["analysis_warnings"]
    ) or '<li class="empty">None recorded.</li>'

    mappings_html = _requirement_mappings_html(report["requirement_mappings"])
    test_mappings_html = _test_mappings_html(
        report["test_mappings"],
        report["test_coverage"],
    )
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>TrustCode Verification Report</title>"
        "<style>"
        ":root{color-scheme:light;--ink:#17243a;--muted:#607087;--line:#dce4ee;"
        "--panel:#fff;--canvas:#f3f6fa;--accent:#3758a5}"
        "*{box-sizing:border-box}body{margin:0;background:var(--canvas);color:var(--ink);"
        "font:14px/1.55 Inter,ui-sans-serif,system-ui,-apple-system,'Segoe UI',sans-serif}"
        "main{max-width:1180px;margin:0 auto;padding:36px 24px 64px}"
        "h1{font-size:32px;line-height:1.15;margin:6px 0 10px}h2{font-size:20px;margin:0 0 14px}"
        "h3{font-size:16px;margin:4px 0}h4{font-size:13px;margin:12px 0 6px}"
        "p{margin:8px 0}.eyebrow{color:var(--accent);font-size:11px;font-weight:750;"
        "letter-spacing:.11em;text-transform:uppercase;margin:0 0 6px}"
        ".hero,.panel,.requirement-card{background:var(--panel);border:1px solid var(--line);"
        "border-radius:12px;box-shadow:0 3px 14px rgba(30,48,75,.045)}"
        ".hero{padding:24px;margin-bottom:16px}.hero-meta{color:var(--muted);font-size:12px}"
        ".panel{padding:20px;margin:16px 0}.metrics{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));"
        "gap:12px;margin:16px 0}.metric{background:#fff;border:1px solid var(--line);"
        "border-radius:10px;padding:14px}.metric strong{display:block;font-size:23px}"
        ".metric span,.muted,.empty{color:var(--muted)}pre{white-space:pre-wrap;overflow-wrap:anywhere;"
        "background:#f6f8fb;border:1px solid var(--line);border-radius:8px;padding:14px;"
        "font:13px/1.6 ui-monospace,SFMono-Regular,Consolas,monospace}"
        ".table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:12px}"
        "th,td{text-align:left;vertical-align:top;padding:10px;border-bottom:1px solid var(--line)}"
        "th{background:#f5f7fa;color:#53627a;font-size:10px;letter-spacing:.06em;text-transform:uppercase}"
        ".badge{display:inline-block;padding:3px 8px;border-radius:999px;font-size:10px;font-weight:750}"
        ".status-satisfied,.status-passed{color:#176b45;background:#e6f5ec}"
        ".status-partially_satisfied,.status-timeout{color:#89600a;background:#fff2cf}"
        ".status-not_satisfied,.status-failed,.status-error{color:#a2343d;background:#fde9e8}"
        ".status-unknown,.status-insufficient,.status-not_run{color:#59677b;background:#edf1f6}"
        ".requirement-card{padding:18px;margin:12px 0;break-inside:avoid}"
        ".requirement-card header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}"
        "details{border:1px solid var(--line);border-radius:8px;padding:9px 12px;margin:8px 0;background:#fff}"
        "summary{cursor:pointer;font-weight:650}summary:focus-visible{outline:2px solid var(--accent)}"
        ".evidence-item{background:#f8fafc}.evidence-details{padding:10px 4px;color:#33445c}"
        ".evidence-details pre{font-size:11px}.actions li,.limitations li{margin:7px 0}"
        ".split{display:grid;grid-template-columns:1fr 1fr;gap:16px}"
        "footer{margin-top:24px;padding-top:14px;border-top:1px solid var(--line);"
        "color:var(--muted);font-size:11px}"
        "@media(max-width:720px){main{padding:18px 12px 36px}.metrics{grid-template-columns:repeat(2,1fr)}"
        ".split{grid-template-columns:1fr}h1{font-size:25px}.panel{padding:15px}}"
        "@media print{body{background:#fff;font-size:10pt}main{max-width:none;padding:0}"
        ".hero,.panel,.requirement-card,.metric{box-shadow:none;background:#fff}"
        "details{break-inside:avoid}details:not([open])>*:not(summary){display:block}"
        "a{color:inherit;text-decoration:none}.table-wrap{overflow:visible}th,td{padding:6px}}"
        "</style></head><body><main>"
        "<header class=\"hero\"><p class=\"eyebrow\">TrustCode &middot; Evidence-based verification</p>"
        "<h1>Verification report</h1>"
        f"<p class=\"hero-meta\">{_html_escape(report['project_name'])} | "
        f"Analysis {_html_escape(report['analysis_id'])} | "
        f"{_html_escape(report['run_datetime'])}</p>"
        '<div class="table-wrap"><table><tbody>'
        + metadata_rows
        + "</tbody></table></div></header>"
        '<section class="panel"><h2>Original natural-language requirements</h2>'
        + original_requirements_html
        + "</section>"
        '<section class="metrics">'
        f'<div class="metric"><strong>{summary["requirement_count"]}</strong><span>Atomic requirements</span></div>'
        f'<div class="metric"><strong>{coverage["evidence_coverage_percent"] if coverage["evidence_coverage_percent"] is not None else "N/A"}'
        f'{ "%" if coverage["evidence_coverage_percent"] is not None else ""}</strong><span>Requirements with evidence</span></div>'
        f'<div class="metric"><strong>{summary["functional_test_count"]}</strong><span>Functional test results</span></div>'
        f'<div class="metric"><strong>{summary["evidence_record_count"]}</strong><span>Total evidence records</span></div>'
        f'<div class="metric"><strong>{_html_escape(report["trust_score"] if report["trust_score"] is not None else "N/A")}{"/100" if report["trust_score"] is not None else ""}</strong><span>Trust score</span></div>'
        "</section>"
        '<section class="panel"><h2>Overall analysis summary</h2>'
        f"<p><strong>Analysis status:</strong> {_html_escape(summary['analysis_status'])}</p>"
        f"<p><strong>Trust score method:</strong> {_html_escape(report['trust_score_note'])}</p>"
        f"<p>{summary['requirements_with_evidence']} of {summary['requirement_count']} "
        f"requirements have associated evidence; {summary['requirements_with_usable_evidence']} have "
        "supporting, contradicting, or partial relationships. Associated evidence can be insufficient, "
        "such as a test that was not run; these counts are not a correctness score.</p>"
        '<div class="split"><div><h3>Requirement verdict distribution</h3>'
        '<div class="table-wrap"><table><thead><tr><th>Verdict</th><th>Count</th></tr></thead><tbody>'
        + verdict_rows
        + "</tbody></table></div></div><div><h3>Requirement coverage</h3>"
        '<div class="table-wrap"><table><tbody>'
        f"<tr><th>Total requirements</th><td>{coverage['requirement_count']}</td></tr>"
        f"<tr><th>With associated evidence</th><td>{coverage['requirements_with_evidence']}</td></tr>"
        f"<tr><th>With usable evidence relationships</th><td>{coverage['requirements_with_usable_evidence']}</td></tr>"
        f"<tr><th>With only insufficient evidence</th><td>{coverage['requirements_with_only_insufficient_evidence']}</td></tr>"
        f"<tr><th>Without associated evidence</th><td>{coverage['requirements_without_evidence']}</td></tr>"
        f"<tr><th>With functional tests</th><td>{coverage['requirements_with_functional_tests']}</td></tr>"
        f"<tr><th>With code mapping</th><td>{coverage['requirements_with_code_mapping']}</td></tr>"
        "</tbody></table></div></div></div></section>"
        '<section class="panel"><h2>Extracted atomic requirements</h2>'
        '<div class="table-wrap"><table><thead><tr><th>ID</th><th>Category</th>'
        "<th>Requirement</th><th>Verdict</th><th>Tests</th><th>Passed</th>"
        "<th>Failed</th><th>Not run</th><th>Evidence</th><th>Code candidates</th>"
        "</tr></thead><tbody>"
        + requirement_rows
        + "</tbody></table></div></section>"
        '<section class="panel"><h2>Requirement-level findings and evidence</h2>'
        + (
            "".join(requirement_details)
            if requirement_details
            else '<p class="empty">No atomic requirements were supplied.</p>'
        )
        + "</section>"
        '<section class="panel"><h2>Functional test results</h2>'
        f"<p>{_html_escape(summary['functional_test_status_distribution'])}</p>"
        + _evidence_table(report["functional_test_results"], functional=True)
        + "</section>"
        '<section class="panel"><h2>Test-to-requirement mapping and coverage</h2>'
        + test_mappings_html
        + "</section>"
        '<section class="panel"><h2>Static analysis findings</h2>'
        + _evidence_table(report["static_analysis_findings"])
        + "</section>"
        '<section class="panel"><h2>Security findings</h2>'
        + _evidence_table(report["security_findings"])
        + "</section>"
        '<section class="panel"><h2>Unmapped requirements</h2>'
        + unmapped_requirements_html
        + "</section>"
        '<section class="panel"><h2>Requirements without test evidence</h2>'
        + no_test_evidence_html
        + "</section>"
        '<section class="panel"><h2>Unknown or incomplete evidence</h2>'
        "<h3>Unknown requirements</h3>"
        + unknown_requirements_html
        + "<h3>Insufficient evidence records</h3>"
        + _evidence_table(unknown_data["insufficient_evidence"])
        + "<h3>Incomplete analyzers</h3>"
        + incomplete_analyzers_html
        + "<div class=\"split\"><div><h3>Analysis errors</h3><ul>"
        + analysis_errors_html
        + "</ul></div><div><h3>Analysis warnings</h3><ul>"
        + analysis_warnings_html
        + "</ul></div></div></section>"
        '<section class="panel"><h2>Conflicting evidence</h2>'
        + conflict_table
        + "</section>"
        '<section class="panel"><h2>Unmapped or unassociated evidence</h2>'
        + _evidence_table(report["unmapped_or_unassociated_evidence"])
        + "</section>"
        '<section class="panel"><h2>Requirement-to-code mapping</h2>'
        "<p>Keyword-matched AST locations are navigation hints only; they are "
        "not functional evidence or verdict inputs.</p>"
        + mappings_html
        + "</section>"
        '<section class="split"><div class="panel"><h2>Limitations</h2><ul class="limitations">'
        + limitations_html
        + "</ul></div><div class=\"panel\"><h2>Recommended next actions</h2>"
        '<ul class="actions">'
        + actions_html
        + "</ul></div></section>"
        "<footer>Generated from the supplied TrustCode pipeline analysis. "
        "Evidence IDs and analyzer provenance are preserved in the JSON report.</footer>"
        "</main></body></html>"
    )
