"""Map user-provided JSON test cases to requirement IDs and report coverage.

Test cases arrive as JSON -- either a bare array of objects or an object with
a ``test_cases`` key. Each test case may optionally declare the requirement ids
it covers (``requirement_ids`` / ``requirement_id``). When that declaration is
missing, the test's description/name is matched against requirement wording
using the shared keyword vocabulary.

The module supports multiple tests per requirement, identifies requirements
with no corresponding test, and reports requirement-level coverage.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from ..requirements.extractor import extract_keywords
from ..requirements.models import AtomicRequirement

__test__ = False


@dataclass
class TestCase:
    """A single test case supplied as JSON.

    Attributes:
        id:             Test identifier (e.g. ``T1``).
        name:           Human-readable name or description.
        requirement_ids: Ids of requirements this test verifies (may be empty
            when not declared in the input).
    """

    id: str
    name: str = ""
    requirement_ids: List[str] = field(default_factory=list)
    requirement_ids_declared: bool = False

    def to_dict(self) -> dict:
        """Serialize this test case to a plain dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "requirement_ids": list(self.requirement_ids),
            "requirement_ids_declared": self.requirement_ids_declared,
        }

    @staticmethod
    def from_dict(data: dict) -> "TestCase":
        """Build a ``TestCase`` from a dictionary, tolerating flexible keys."""
        def _as_list(value: object) -> List[str]:
            if value is None:
                return []
            if isinstance(value, list):
                return [str(item) for item in value]
            return [str(value)]

        identifier = data.get("id", data.get("test_id", data.get("name", "")))
        declared = data.get("requirement_ids_declared")
        if not isinstance(declared, bool):
            declared = "requirement_ids" in data or "requirement_id" in data
        return TestCase(
            id=str(identifier),
            name=str(data.get("name", data.get("description", data.get("title", "")))),
            requirement_ids=_as_list(data.get("requirement_ids", data.get("requirement_id"))),
            requirement_ids_declared=declared,
        )


def load_test_cases(json_text: str) -> List[TestCase]:
    """Parse ``json_text`` into a list of :class:`TestCase`.

    Accepts either a bare JSON array of test objects or an object containing a
    ``test_cases`` array.     Raises :class:`json.JSONDecodeError` for invalid JSON and :class:`ValueError`
    when the JSON does not contain an array of test-case objects.
    Returns an empty list when the source contains no test cases.
    """
    if not json_text or not json_text.strip():
        return []
    payload = json.loads(json_text)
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
    return [TestCase.from_dict(item) for item in items]


def _matches_free_form(test_case: TestCase, requirement: AtomicRequirement) -> bool:
    """Keyword-overlap match between a test description and a requirement."""
    test_keywords = set(extract_keywords(test_case.name))
    if not test_keywords:
        return False
    req_keywords = set(extract_keywords(requirement.text))
    return bool(test_keywords & req_keywords)


def _assign_explicit(test_case: TestCase, requirement_ids: Iterable[str]) -> List[str]:
    """Return declared requirement ids that are among ``requirement_ids``."""
    known = set(requirement_ids)
    return [rid for rid in test_case.requirement_ids if rid in known]


def map_tests_to_requirements(
    test_cases: Iterable[TestCase],
    requirements: Iterable[AtomicRequirement],
) -> Dict:
    """Map test cases onto requirement ids and report coverage.

    Returns a coverage report dictionary:

    * ``total_requirements``      -- number of tracked requirements.
    * ``total_test_cases``        -- number of test cases supplied.
    * ``requirements_to_tests``   -- ``{req_id: [test_id, ...]}``.
    * ``tests_to_requirements``   -- ``{test_id: [req_id, ...]}``.
    * ``covered_requirement_ids`` -- ids with at least one linked test.
    * ``uncovered_requirement_ids`` -- ids with no linked test.
    * ``coverage_ratio``          -- covered / total count.
    * ``coverage_percent``        -- ratio expressed as a percentage.
    """
    cases = list(test_cases)
    reqs = list(requirements)
    req_ids = [req.id for req in reqs]

    requirements_to_tests: Dict[str, List[str]] = {rid: [] for rid in req_ids}
    tests_to_requirements: Dict[str, List[str]] = {tc.id: [] for tc in cases}

    for test_case in cases:
        explicit = _assign_explicit(test_case, req_ids)
        if test_case.requirement_ids_declared or test_case.requirement_ids:
            linked = explicit
        else:
            # Fall back to free-form description matching.
            linked = [
                req.id
                for req in reqs
                if _matches_free_form(test_case, req)
            ]
        tests_to_requirements[test_case.id] = linked
        for rid in linked:
            requirements_to_tests[rid].append(test_case.id)

    covered = [rid for rid, tests in requirements_to_tests.items() if tests]
    uncovered = [rid for rid, tests in requirements_to_tests.items() if not tests]

    total = len(req_ids)
    ratio = (len(covered) / total) if total else 0.0
    return {
        "total_requirements": total,
        "total_test_cases": len(cases),
        "requirements_to_tests": requirements_to_tests,
        "tests_to_requirements": tests_to_requirements,
        "covered_requirement_ids": covered,
        "uncovered_requirement_ids": uncovered,
        "coverage_ratio": ratio,
        "coverage_percent": round(ratio * 100, 2),
    }