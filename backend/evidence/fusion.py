"""Deterministic, requirement-centred assessment of normalized evidence.

Decision table (evaluated per input requirement; evidence for other
requirements is never considered):

==============================  ==============================================
Mapped evidence                 Assessment
==============================  ==============================================
No evidence                      UNKNOWN
CONTRADICTS only                 NOT_SATISFIED
SUPPORTS only, with no gaps      SATISFIED
PARTIALLY_SUPPORTS               PARTIALLY_SATISFIED
SUPPORTS plus incomplete scope   PARTIALLY_SATISFIED when explicit sub-scopes
                                 show distinct covered/incomplete portions;
                                 otherwise UNKNOWN
SUPPORTS and CONTRADICTS         PARTIALLY_SATISFIED only when both are tied
                                 to distinct declared sub-requirements;
                                 otherwise UNKNOWN (conflict retained)
INSUFFICIENT only                UNKNOWN
==============================  ==============================================

``SATISFIED`` means the available, mapped evidence supports the requirement
within the tested scope; it is not proof of correctness. A relationship is
trusted only when it is already present in the normalized evidence. This
module never infers mappings from names, text, file paths, or analyzer
findings. Analyzer failures/timeouts represented as INSUFFICIENT cannot
support or contradict a requirement. Trust Score is deliberately not
calculated here.

Requirements may optionally declare explicit sub-scopes in ``sub_requirements``
(a list of IDs or mappings containing ``sub_requirement_id``/``id``). Evidence
may identify one using ``sub_requirement_id``. This explicit relationship is
used only to distinguish partial coverage from a same-scope conflict.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


_RELATIONSHIP_ORDER = (
    "SUPPORTS",
    "CONTRADICTS",
    "PARTIALLY_SUPPORTS",
    "INSUFFICIENT",
)
_RELATIONSHIPS = set(_RELATIONSHIP_ORDER)
_TEST_STATUS_ALIASES = {
    "PASS": "PASSED",
    "FAIL": "FAILED",
    "NOT_EXECUTED": "NOT_RUN",
}
_RELATIONSHIP_BUCKETS = {
    "SUPPORTS": "supporting_evidence_ids",
    "CONTRADICTS": "contradicting_evidence_ids",
    "PARTIALLY_SUPPORTS": "partially_supporting_evidence_ids",
    "INSUFFICIENT": "insufficient_evidence_ids",
}
_ASSESSMENT_KEYS = (
    "supporting_evidence_ids",
    "contradicting_evidence_ids",
    "partially_supporting_evidence_ids",
    "insufficient_evidence_ids",
)


def _records(value: Any, label: str) -> list[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        return [value]
    if isinstance(value, (str, bytes)) or value is None:
        raise TypeError(f"{label} must be a mapping or an iterable of mappings.")
    if not isinstance(value, Iterable):
        raise TypeError(f"{label} must be a mapping or an iterable of mappings.")

    records = list(value)
    if any(not isinstance(record, Mapping) for record in records):
        raise TypeError(f"Every item in {label} must be a mapping.")
    return records


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _sub_requirement_ids(requirement: Mapping[str, Any]) -> set[str]:
    sub_requirements = requirement.get("sub_requirements")
    if not isinstance(sub_requirements, (list, tuple, set, frozenset)):
        return set()

    identifiers: set[str] = set()
    for sub_requirement in sub_requirements:
        if isinstance(sub_requirement, str):
            identifier = _text(sub_requirement)
        elif isinstance(sub_requirement, Mapping):
            identifier = _text(sub_requirement.get("sub_requirement_id"))
            if identifier is None:
                identifier = _text(sub_requirement.get("id"))
        else:
            identifier = None
        if identifier is not None:
            identifiers.add(identifier)
    return identifiers


def _evidence_sub_requirement_id(evidence: Mapping[str, Any]) -> str | None:
    identifier = _text(evidence.get("sub_requirement_id"))
    if identifier is None:
        identifier = _text(evidence.get("constraint_id"))
    return identifier


def evidence_relationship(
    evidence: Mapping[str, Any],
    requirement: Mapping[str, Any] | None = None,
) -> str:
    """Return a trustworthy relationship, rejecting malformed functional results."""
    if _text(evidence.get("evidence_id")) is None:
        return "INSUFFICIENT"
    relationship = _text(evidence.get("relationship"))
    if relationship is None:
        return "INSUFFICIENT"
    relationship = relationship.upper()
    evidence_type = (_text(evidence.get("evidence_type")) or "").upper()
    if evidence_type in {"STATIC", "AST", "QUALITY"}:
        return "INSUFFICIENT"
    if evidence_type == "SECURITY" and relationship != "INSUFFICIENT":
        category = (_text(evidence.get("requirement_category")) or "").upper()
        requirement_category = (
            (_text(requirement.get("category", requirement.get("requirement_category"))) or "").upper()
            if requirement is not None
            else ""
        )
        if (
            category != "SECURITY"
            or requirement_category != "SECURITY"
            or evidence.get("security_relevance_confirmed") is not True
        ):
            return "INSUFFICIENT"
    tool_finding = evidence.get("tool_finding")
    if isinstance(tool_finding, Mapping):
        evidence_type = _text(evidence.get("evidence_type"))
        if (
            evidence_type is not None
            and evidence_type.upper() == "FUNCTIONAL"
            and "status" in tool_finding
        ):
            status = _text(tool_finding.get("status"))
            if status is None:
                return "INSUFFICIENT"
            status = status.upper()
            status = _TEST_STATUS_ALIASES.get(status, status)
            if status not in {"PASSED", "FAILED", "ERROR", "TIMEOUT", "NOT_RUN"}:
                return "INSUFFICIENT"
            if status in {"ERROR", "TIMEOUT", "NOT_RUN"}:
                return "INSUFFICIENT"
            if status == "FAILED" and (
                relationship != "CONTRADICTS"
                or tool_finding.get("expected_behavior_valid") is not True
            ):
                return "INSUFFICIENT"
            if status == "PASSED" and relationship == "CONTRADICTS":
                return "INSUFFICIENT"
    return relationship if relationship in _RELATIONSHIPS else "INSUFFICIENT"


def _finding_text(evidence: Mapping[str, Any]) -> str:
    finding = _text(evidence.get("finding"))
    if finding is not None:
        return finding
    tool_finding = evidence.get("tool_finding")
    if isinstance(tool_finding, Mapping):
        finding = _text(tool_finding.get("finding"))
        if finding is not None:
            return finding
    return "No finding text was supplied."


def _evidence_reference(evidence: Mapping[str, Any]) -> str:
    evidence_id = _text(evidence.get("evidence_id"))
    if evidence_id is None:
        return f"[evidence without ID: {_finding_text(evidence)}]"
    return f"[{evidence_id}: {_finding_text(evidence)}]"


def decide_status(
    requirement: Mapping[str, Any],
    mapped_evidence: Iterable[Mapping[str, Any]],
) -> str:
    """Return one canonical status from evidence explicitly mapped to a requirement."""
    evidence = list(mapped_evidence)
    relationships = [evidence_relationship(item, requirement) for item in evidence]

    supports = [
        item for item, relationship in zip(evidence, relationships)
        if relationship == "SUPPORTS"
    ]
    contradicts = [
        item for item, relationship in zip(evidence, relationships)
        if relationship == "CONTRADICTS"
    ]
    partials = [
        item for item, relationship in zip(evidence, relationships)
        if relationship == "PARTIALLY_SUPPORTS"
    ]
    insufficient = [
        item for item, relationship in zip(evidence, relationships)
        if relationship == "INSUFFICIENT"
    ]

    declared_sub_requirements = _sub_requirement_ids(requirement)
    positive_evidence = [*supports, *partials]
    if contradicts and positive_evidence:
        positive_scopes = {
            sub_id
            for item in positive_evidence
            if (sub_id := _evidence_sub_requirement_id(item))
            in declared_sub_requirements
        }
        contradiction_scopes = {
            sub_id
            for item in contradicts
            if (sub_id := _evidence_sub_requirement_id(item))
            in declared_sub_requirements
        }
        if (
            positive_scopes
            and contradiction_scopes
            and positive_scopes.isdisjoint(contradiction_scopes)
        ):
            return "PARTIALLY_SATISFIED"
        return "UNKNOWN"

    if contradicts:
        return "NOT_SATISFIED"

    if partials:
        return "PARTIALLY_SATISFIED"

    if not supports:
        return "UNKNOWN"

    if insufficient:
        if declared_sub_requirements:
            supported_scopes = {
                sub_id
                for item in supports
                if (sub_id := _evidence_sub_requirement_id(item))
                in declared_sub_requirements
            }
            if supported_scopes and supported_scopes < declared_sub_requirements:
                return "PARTIALLY_SATISFIED"
        return "UNKNOWN"

    if declared_sub_requirements:
        supported_scopes = {
            sub_id
            for item in supports
            if (sub_id := _evidence_sub_requirement_id(item))
            in declared_sub_requirements
        }
        if supported_scopes == declared_sub_requirements:
            return "SATISFIED"
        if supported_scopes:
            return "PARTIALLY_SATISFIED"
        return "UNKNOWN"

    return "SATISFIED"


def _explanation(
    status: str,
    evidence: list[Mapping[str, Any]],
    requirement: Mapping[str, Any],
) -> str:
    references = [_evidence_reference(item) for item in evidence]
    if not references:
        return (
            "No evidence with an explicit matching requirement_id was provided; "
            "the requirement remains UNKNOWN."
        )

    relationship_groups: dict[str, list[str]] = {
        relationship: []
        for relationship in _RELATIONSHIP_ORDER
    }
    for item in evidence:
        relationship = evidence_relationship(item, requirement)
        relationship_groups[relationship].append(_evidence_reference(item))

    clauses = [
        f"{relationship}: {', '.join(items)}"
        for relationship in _RELATIONSHIP_ORDER
        for items in (relationship_groups[relationship],)
        if items
    ]
    summary = "; ".join(clauses)

    if status == "SATISFIED":
        return (
            "Available mapped evidence supports the requirement within the "
            f"tested scope ({summary}); this is not proof of correctness."
        )
    if status == "NOT_SATISFIED":
        return f"Mapped direct counter-evidence contradicts the requirement ({summary})."
    if status == "PARTIALLY_SATISFIED":
        return (
            "Mapped evidence supports only part of the requirement or explicitly "
            f"identifies incomplete sub-scope ({summary})."
        )
    if relationship_groups["CONTRADICTS"] and (
        relationship_groups["SUPPORTS"]
        or relationship_groups["PARTIALLY_SUPPORTS"]
    ):
        return (
            "Mapped evidence conflicts and cannot be resolved at this requirement "
            f"scope; both sides are retained ({summary})."
        )
    return (
        "Available mapped evidence is incomplete or insufficient to determine "
        f"the requirement status ({summary})."
    )


def _evidence_gaps(
    status: str,
    requirement: Mapping[str, Any],
    mapped_evidence: list[Mapping[str, Any]],
    all_evidence: list[Mapping[str, Any]],
) -> list[str]:
    gaps: list[str] = []
    requirement_id = _text(requirement.get("requirement_id"))
    has_mapping = any(
        _text(item.get("requirement_id")) == requirement_id
        for item in all_evidence
        if requirement_id is not None
    )

    if not mapped_evidence:
        gaps.append(
            "No evidence is explicitly mapped to this requirement; add a reliable "
            "requirement_id mapping and run relevant verification."
        )
        if all_evidence and not has_mapping:
            gaps.append(
                "Available evidence is unmapped or mapped to another requirement "
                "and was not associated by filename or text."
            )
        return gaps

    declared_sub_requirements = _sub_requirement_ids(requirement)
    if declared_sub_requirements:
        covered = {
            sub_id
            for item in mapped_evidence
            if (sub_id := _evidence_sub_requirement_id(item))
            in declared_sub_requirements
            and evidence_relationship(item, requirement) == "SUPPORTS"
        }
        missing = sorted(declared_sub_requirements - covered)
        if missing:
            gaps.append(
                "No supporting evidence explicitly covers sub-requirement(s): "
                + ", ".join(missing)
                + "."
            )

    for item in mapped_evidence:
        relationship = evidence_relationship(item, requirement)
        if relationship == "INSUFFICIENT":
            tool_finding = item.get("tool_finding")
            status_note = None
            if isinstance(tool_finding, Mapping):
                status_note = _text(tool_finding.get("status"))
            if status_note is not None:
                status_note = _TEST_STATUS_ALIASES.get(
                    status_note.upper(),
                    status_note.upper(),
                )
            if status_note is not None and status_note.upper() in {
                "TIMEOUT",
                "ERROR",
                "NOT_RUN",
                "FAILED",
            }:
                gaps.append(
                    f"{_evidence_reference(item)} is {status_note.upper()}, not a "
                    "verified assertion; rerun or resolve the analyzer/test failure."
                )
            else:
                gaps.append(
                    f"{_evidence_reference(item)} is insufficient; add relevant "
                    "verification or justify an explicit evidence relationship."
                )
        elif relationship == "PARTIALLY_SUPPORTS":
            gaps.append(
                f"{_evidence_reference(item)} supports only part of the requirement; "
                "verify the remaining scope."
            )

    if status == "UNKNOWN" and not gaps:
        relationships = {
            evidence_relationship(item, requirement) for item in mapped_evidence
        }
        if "CONTRADICTS" in relationships and relationships.intersection(
            {"SUPPORTS", "PARTIALLY_SUPPORTS"},
        ):
            gaps.append(
                "Resolve the conflicting mapped evidence, preferably by rerunning "
                "a valid test against the same explicit requirement or sub-scope."
            )
        else:
            gaps.append(
                "Obtain additional relevant tests or explicit requirement-to-evidence "
                "mappings before drawing a conclusion."
            )

    return gaps


def _recommended_action(status: str, gaps: list[str]) -> str:
    if status == "SATISFIED":
        return "Review coverage boundaries; no status here proves correctness."
    if status == "NOT_SATISFIED":
        return "Inspect the contradicting evidence and correct the unmet requirement."
    if status == "PARTIALLY_SATISFIED":
        return "Complete verification for unsupported sub-scopes and resolve any gaps."
    if gaps:
        return gaps[0]
    return "Add requirement-mapped verification evidence."


def assess_requirements(
    requirements: Any,
    evidence_records: Any,
) -> list[dict[str, Any]]:
    """Produce exactly one assessment per requirement, in input order.

    Evidence is associated only through an exact, non-empty ``requirement_id``
    match. Unknown relationships are retained in the insufficient bucket.
    Evidence with missing IDs is listed in the matching relationship bucket
    only when it has a valid ``evidence_id``; absent IDs are called out in the
    explanation and gaps without synthesizing identifiers.

    Requirement records require a non-empty ``requirement_id``. ``description``
    is optional and is returned as ``None`` when not supplied as non-empty text.
    """
    requirement_records = _records(requirements, "requirements")
    evidence = _records(evidence_records, "evidence_records")

    for requirement in requirement_records:
        if _text(requirement.get("requirement_id")) is None:
            raise ValueError("Every requirement must have a non-empty requirement_id.")

    assessments: list[dict[str, Any]] = []
    for requirement in requirement_records:
        requirement_id = _text(requirement.get("requirement_id"))
        if requirement_id is None:
            raise ValueError("Every requirement must have a non-empty requirement_id.")
        mapped = [
            item
            for item in evidence
            if _text(item.get("requirement_id")) == requirement_id
        ]
        status = decide_status(requirement, mapped)

        grouped_ids: dict[str, list[str]] = {
            key: []
            for key in _ASSESSMENT_KEYS
        }
        missing_evidence_ids: list[Mapping[str, Any]] = []
        for item in mapped:
            relationship = evidence_relationship(item, requirement)
            bucket = _RELATIONSHIP_BUCKETS[relationship]
            evidence_id = _text(item.get("evidence_id"))
            if evidence_id is not None:
                grouped_ids[bucket].append(evidence_id)
            else:
                missing_evidence_ids.append(item)

        gaps = _evidence_gaps(status, requirement, mapped, evidence)
        if missing_evidence_ids:
            gaps.append(
                f"{len(missing_evidence_ids)} mapped evidence record(s) lack "
                "evidence_id; identifiers were not synthesized."
            )

        description = _text(requirement.get("description"))
        explanation = _explanation(status, mapped, requirement)
        if missing_evidence_ids:
            explanation += " " + " ".join(
                _evidence_reference(item) for item in missing_evidence_ids
            )

        assessments.append(
            {
                "requirement_id": requirement_id,
                "description": description,
                "status": status,
                **grouped_ids,
                "explanation": explanation,
                "evidence_gaps": gaps,
                "recommended_action": _recommended_action(status, gaps),
            }
        )
    return assessments
