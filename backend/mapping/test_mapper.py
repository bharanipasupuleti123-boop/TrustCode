"""Parse test-case JSON and report explicit or inferred requirement links.

Explicit references are recorded as declared associations. Keyword-overlap
matches are weaker candidates and must not be presented as proof of behavior.
Coverage summaries preserve that distinction for downstream consumers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, List, Mapping, Optional

from ..requirements.extractor import extract_keywords
from ..requirements.models import (
    AtomicRequirement,
    Requirement,
    RequirementExtractionResult,
    RequirementTestCoverage,
    TestRequirementMapping,
    TestRequirementMappingResult,
)

__test__ = False


@dataclass
class TestCase:
    """A normalized JSON test case with the original fields retained."""

    id: str
    name: str = ""
    requirement_ids: List[str] = field(default_factory=list)
    requirement_ids_declared: bool = False
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def test_id(self) -> str:
        """Preferred field-name alias for the legacy ``id`` attribute."""
        return self.id

    @property
    def description(self) -> str:
        """Preferred field-name alias for the legacy ``name`` attribute."""
        return self.name

    def to_dict(self) -> dict[str, Any]:
        """Serialize the normalized case, including its original JSON object."""
        return {
            "id": self.id,
            "test_id": self.id,
            "name": self.name,
            "description": self.name,
            "requirement_ids": list(self.requirement_ids),
            "requirement_ids_declared": self.requirement_ids_declared,
            "payload": dict(self.payload),
        }

    @staticmethod
    def from_dict(data: Mapping[str, Any], default_id: str = "") -> "TestCase":
        """Normalize common test-case field aliases without discarding payload."""
        raw_requirement_ids = data.get("requirement_ids", data.get("requirement_id"))
        if raw_requirement_ids is None:
            requirement_ids: List[str] = []
        elif isinstance(raw_requirement_ids, list):
            requirement_ids = [str(item) for item in raw_requirement_ids]
        else:
            requirement_ids = [str(raw_requirement_ids)]

        identifier = data.get(
            "test_id",
            data.get("id", data.get("name", data.get("description", default_id))),
        )
        declared = data.get("requirement_ids_declared")
        if not isinstance(declared, bool):
            declared = "requirement_ids" in data or "requirement_id" in data
        description = data.get("description", data.get("name", data.get("title", "")))
        return TestCase(
            id=str(identifier).strip() or default_id,
            name=str(description),
            requirement_ids=requirement_ids,
            requirement_ids_declared=declared,
            payload=dict(data),
        )


def load_test_cases(json_text: str | list[Any] | dict[str, Any]) -> List[TestCase]:
    """Parse a JSON string, bare array, or ``test_cases``/``tests`` wrapper.

    Invalid JSON text raises :class:`json.JSONDecodeError`. Valid JSON with an
    unsupported shape raises :class:`ValueError`. Missing test IDs receive a
    stable position-based ID, and source objects are retained in ``payload``.
    """
    if isinstance(json_text, str):
        if not json_text.strip():
            return []
        payload: Any = json.loads(json_text)
    else:
        payload = json_text

    if isinstance(payload, dict):
        items = payload.get("test_cases", payload.get("tests", []))
    elif isinstance(payload, list):
        items = payload
    else:
        raise ValueError("JSON test cases must be an array or an object containing an array.")
    if not isinstance(items, list):
        raise ValueError("JSON test cases must be an array.")
    if any(not isinstance(item, dict) for item in items):
        raise ValueError("Every JSON test case must be an object.")
    return [
        TestCase.from_dict(item, default_id=f"TEST-{index:03d}")
        for index, item in enumerate(items, start=1)
    ]


def _requirement_values(
    requirement: Requirement | AtomicRequirement | Mapping[str, Any],
) -> tuple[str, str, list[str]]:
    """Normalize requirement model/dictionary shapes for keyword comparison."""
    if isinstance(requirement, Mapping):
        requirement_id = str(
            requirement.get("requirement_id", requirement.get("id", ""))
        )
        text = str(
            requirement.get(
                "atomic_text",
                requirement.get("text", requirement.get("description", "")),
            )
        )
        keywords = requirement.get("keywords")
    else:
        requirement_id = requirement.id
        text = requirement.text
        keywords = getattr(requirement, "keywords", None)
    terms = (
        [str(keyword).lower() for keyword in keywords if str(keyword).strip()]
        if isinstance(keywords, list)
        else []
    )
    if not terms:
        terms = extract_keywords(text)
    return requirement_id, text, sorted(set(terms))


def _test_keywords(test_case: TestCase) -> set[str]:
    """Use the human-authored case label, not arbitrary input/output values."""
    return set(extract_keywords(test_case.name))


def _assign_explicit(test_case: TestCase, requirement_ids: Iterable[str]) -> List[str]:
    """Return declared IDs that exist in the current requirement set."""
    known = set(requirement_ids)
    return list(dict.fromkeys(rid for rid in test_case.requirement_ids if rid in known))


def map_tests_to_requirements_result(
    test_cases: Iterable[TestCase | Mapping[str, Any]],
    requirements: Iterable[Requirement | AtomicRequirement | Mapping[str, Any]]
    | RequirementExtractionResult,
) -> TestRequirementMappingResult:
    """Return typed associations and requirement-level coverage information.

    Explicit IDs are reported as declared references. Inferred links require
    keyword overlap and are labelled candidates. Neither type proves that the
    test passes or verifies the requirement.
    """
    cases: list[TestCase] = []
    for index, case in enumerate(test_cases, start=1):
        if isinstance(case, TestCase):
            cases.append(case)
        elif isinstance(case, Mapping):
            cases.append(TestCase.from_dict(case, default_id=f"TEST-{index:03d}"))
        else:
            raise TypeError("Each test case must be a TestCase or a mapping.")

    reqs = [_requirement_values(requirement) for requirement in requirements]
    requirement_ids = [requirement[0] for requirement in reqs]
    requirements_to_tests = {requirement_id: [] for requirement_id in requirement_ids}
    tests_to_requirements: dict[str, list[str]] = {}
    mappings: list[TestRequirementMapping] = []
    explicit_ids: set[str] = set()
    inferred_ids: set[str] = set()

    for test_case in cases:
        explicit = _assign_explicit(test_case, requirement_ids)
        matched_keywords: set[str] = set()
        confidence = 0.0
        if test_case.requirement_ids_declared or test_case.requirement_ids:
            linked = explicit
            mapping_type = "explicit" if linked else "unmapped"
            if linked:
                explicit_ids.update(linked)
                confidence = 1.0
        else:
            test_terms = _test_keywords(test_case)
            linked = []
            for requirement_id, _, requirement_terms in reqs:
                overlap = test_terms & set(requirement_terms)
                if overlap:
                    linked.append(requirement_id)
                    matched_keywords.update(overlap)
                    inferred_ids.add(requirement_id)
            mapping_type = "inferred" if linked else "unmapped"
            if linked:
                term_count = sum(len(requirement[2]) for requirement in reqs if requirement[0] in linked)
                overlap_count = len(matched_keywords)
                confidence = min(1.0, overlap_count / term_count) if term_count else 0.0

        tests_to_requirements[test_case.id] = linked
        for requirement_id in linked:
            requirements_to_tests[requirement_id].append(test_case.id)
        mappings.append(
            TestRequirementMapping(
                test_id=test_case.id,
                requirement_ids=linked,
                mapping_type=mapping_type,
                matched_keywords=sorted(matched_keywords),
                confidence=confidence,
            )
        )

    coverage: list[RequirementTestCoverage] = []
    for requirement_id in requirement_ids:
        explicit_test_ids = [
            case.id
            for case, mapping in zip(cases, mappings)
            if mapping.mapping_type == "explicit" and requirement_id in mapping.requirement_ids
        ]
        inferred_test_ids = [
            case.id
            for case, mapping in zip(cases, mappings)
            if mapping.mapping_type == "inferred" and requirement_id in mapping.requirement_ids
        ]
        if explicit_test_ids:
            mapping_status = "explicit_reference"
        elif inferred_test_ids:
            mapping_status = "candidate_only"
        else:
            mapping_status = "uncovered"
        coverage.append(
            RequirementTestCoverage(
                requirement_id=requirement_id,
                test_ids=list(dict.fromkeys([*explicit_test_ids, *inferred_test_ids])),
                explicit_test_ids=explicit_test_ids,
                inferred_candidate_test_ids=inferred_test_ids,
                mapping_status=mapping_status,
            )
        )

    covered_ids = explicit_ids | inferred_ids
    uncovered_ids = [rid for rid in requirement_ids if rid not in covered_ids]
    total = len(requirement_ids)
    ratio = len(covered_ids) / total if total else 0.0
    return TestRequirementMappingResult(
        total_requirements=total,
        total_test_cases=len(cases),
        mappings=mappings,
        requirements_to_tests=requirements_to_tests,
        tests_to_requirements=tests_to_requirements,
        coverage=coverage,
        explicitly_referenced_requirement_ids=[rid for rid in requirement_ids if rid in explicit_ids],
        candidate_only_requirement_ids=[
            rid for rid in requirement_ids if rid in inferred_ids and rid not in explicit_ids
        ],
        covered_requirement_ids=[rid for rid in requirement_ids if rid in covered_ids],
        uncovered_requirement_ids=uncovered_ids,
        coverage_ratio=ratio,
        coverage_percent=round(ratio * 100, 2),
    )


def map_tests_to_requirements(
    test_cases: Iterable[TestCase | Mapping[str, Any]],
    requirements: Iterable[Requirement | AtomicRequirement | Mapping[str, Any]]
    | RequirementExtractionResult,
) -> dict[str, Any]:
    """Compatibility wrapper returning a JSON-ready coverage dictionary.

    ``coverage_ratio`` counts linked requirement associations, including
    inferred candidates; use ``coverage`` and the explicit/candidate ID lists
    to distinguish their strength.
    """
    return map_tests_to_requirements_result(test_cases, requirements).model_dump()
