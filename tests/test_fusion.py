"""Unit tests for deterministic requirement-level evidence fusion."""

from __future__ import annotations

import unittest
from collections.abc import Mapping

from pydantic import ValidationError

from backend.evidence.fusion import assess_requirements, decide_status
from backend.evidence.normalizer import (
    EvidenceRecord,
    EvidenceRelationship,
    EvidenceSource,
    normalize_evidence,
)


class EvidenceFusionTests(unittest.TestCase):
    @staticmethod
    def requirement(**overrides: object) -> dict[str, object]:
        requirement: dict[str, object] = {
            "requirement_id": "REQ-1",
            "description": "Orders are sorted in descending order.",
        }
        requirement.update(overrides)
        return requirement

    @staticmethod
    def evidence(
        evidence_id: str,
        relationship: str,
        requirement_id: str | None = "REQ-1",
        **overrides: object,
    ) -> dict[str, object]:
        record: dict[str, object] = {
            "evidence_id": evidence_id,
            "requirement_id": requirement_id,
            "evidence_type": "FUNCTIONAL",
            "source_tool": "test-runner",
            "finding": f"Evidence finding {evidence_id}",
            "relationship": relationship,
            "file": "orders.py",
            "function": "sort_orders",
            "line_start": 1,
            "line_end": 4,
            "severity": None,
            "confidence": "HIGH",
            "run_id": "run-1",
        }
        record.update(overrides)
        return record

    def test_satisfied_when_mapped_support_is_complete(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [self.evidence("E-1", "SUPPORTS")],
        )[0]

        self.assertEqual(assessment["status"], "SATISFIED")
        self.assertEqual(assessment["supporting_evidence_ids"], ["E-1"])
        self.assertIn("E-1", assessment["explanation"])
        self.assertIn("tested scope", assessment["explanation"])
        self.assertIn("not proof", assessment["explanation"])

    def test_normalizer_returns_shared_pydantic_evidence_record(self) -> None:
        evidence = normalize_evidence(
            functional_results=[
                {
                    "test_id": "TEST-1",
                    "requirement_id": "REQ-1",
                    "status": "PASSED",
                    "expected_output": 4,
                    "actual_output": 4,
                    "file": "pricing.py",
                    "function": "calculate_total",
                    "line_start": 4,
                    "line_end": 8,
                    "run_id": "RUN-1",
                }
            ]
        )

        self.assertIsInstance(evidence[0], EvidenceRecord)
        self.assertIsInstance(evidence[0], Mapping)
        self.assertEqual(evidence[0].source, EvidenceSource.FUNCTIONAL_TEST.value)
        self.assertEqual(evidence[0].relationship, EvidenceRelationship.SUPPORTS.value)
        self.assertEqual(evidence[0]["requirement_id"], "REQ-1")
        self.assertEqual(evidence[0].file_path, "pricing.py")
        self.assertEqual(evidence[0].function_name, "calculate_total")
        self.assertEqual(evidence[0].confidence, 1.0)

    def test_unmapped_static_and_security_findings_remain_insufficient(self) -> None:
        evidence = normalize_evidence(
            static_findings=[
                {
                    "finding_id": "STA-1",
                    "finding": "eval call detected.",
                    "finding_type": "dynamic_code_execution",
                    "line_start": 12,
                }
            ],
            security_findings={"status": "COMPLETED", "findings": []},
        )

        self.assertEqual(len(evidence), 1)
        self.assertIsNone(evidence[0].requirement_id)
        self.assertEqual(evidence[0].source, EvidenceSource.STATIC_ANALYSIS.value)
        self.assertEqual(evidence[0].relationship, EvidenceRelationship.INSUFFICIENT.value)

    def test_evidence_model_rejects_invalid_confidence_or_relationship(self) -> None:
        base = {
            "evidence_id": "E-1",
            "source": "FUNCTIONAL_TEST",
            "evidence_type": "FUNCTIONAL",
            "relationship": "SUPPORTS",
        }

        with self.assertRaises(ValidationError):
            EvidenceRecord(**base, confidence=2.0)
        with self.assertRaises(ValidationError):
            EvidenceRecord(**{**base, "relationship": "MAYBE"})

    def test_not_satisfied_when_reliable_direct_counter_evidence_exists(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [self.evidence("E-2", "CONTRADICTS")],
        )[0]

        self.assertEqual(assessment["status"], "NOT_SATISFIED")
        self.assertEqual(assessment["contradicting_evidence_ids"], ["E-2"])
        self.assertIn("E-2", assessment["explanation"])
        self.assertIn("Evidence finding E-2", assessment["explanation"])

    def test_partially_satisfied_from_partial_relationship(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [self.evidence("E-3", "PARTIALLY_SUPPORTS")],
        )[0]

        self.assertEqual(assessment["status"], "PARTIALLY_SATISFIED")
        self.assertEqual(
            assessment["partially_supporting_evidence_ids"],
            ["E-3"],
        )
        self.assertTrue(assessment["evidence_gaps"])

    def test_unknown_when_evidence_is_missing(self) -> None:
        assessment = assess_requirements([self.requirement()], [])[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["supporting_evidence_ids"], [])
        self.assertIn("No evidence", assessment["explanation"])
        self.assertTrue(assessment["evidence_gaps"])
        self.assertTrue(assessment["recommended_action"])

    def test_conflicting_support_and_contradiction_are_both_preserved(self) -> None:
        evidence = [
            self.evidence("E-S", "SUPPORTS", evidence_type="SEMANTIC"),
            self.evidence("E-C", "CONTRADICTS"),
        ]
        assessment = assess_requirements([self.requirement()], evidence)[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["supporting_evidence_ids"], ["E-S"])
        self.assertEqual(assessment["contradicting_evidence_ids"], ["E-C"])
        self.assertIn("conflicts", assessment["explanation"])
        self.assertIn("E-S", assessment["explanation"])
        self.assertIn("E-C", assessment["explanation"])

    def test_distinct_explicit_subrequirements_allow_partial_status(self) -> None:
        requirement = self.requirement(
            sub_requirements=["sort-ascending", "sort-descending"],
        )
        evidence = [
            self.evidence(
                "E-S",
                "SUPPORTS",
                sub_requirement_id="sort-ascending",
            ),
            self.evidence(
                "E-C",
                "CONTRADICTS",
                sub_requirement_id="sort-descending",
            ),
        ]

        assessment = assess_requirements([requirement], evidence)[0]

        self.assertEqual(assessment["status"], "PARTIALLY_SATISFIED")
        self.assertEqual(assessment["supporting_evidence_ids"], ["E-S"])
        self.assertEqual(assessment["contradicting_evidence_ids"], ["E-C"])

    def test_partial_support_and_contradiction_conflict_is_unknown_without_scope_map(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [
                self.evidence("E-P", "PARTIALLY_SUPPORTS"),
                self.evidence("E-C", "CONTRADICTS"),
            ],
        )[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(
            assessment["partially_supporting_evidence_ids"],
            ["E-P"],
        )
        self.assertEqual(assessment["contradicting_evidence_ids"], ["E-C"])
        self.assertIn("conflicts", assessment["explanation"])

    def test_unrelated_security_warning_does_not_affect_requirement(self) -> None:
        evidence = [
            self.evidence(
                "E-SEC",
                "INSUFFICIENT",
                requirement_id="REQ-OTHER",
                evidence_type="SECURITY",
                finding="Potential shell injection",
            )
        ]
        assessment = assess_requirements([self.requirement()], evidence)[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["insufficient_evidence_ids"], [])
        self.assertIn("not associated", " ".join(assessment["evidence_gaps"]))

    def test_security_relationship_only_applies_to_confirmed_security_requirement(self) -> None:
        finding = self.evidence(
            "E-SEC-DIRECT",
            "CONTRADICTS",
            evidence_type="SECURITY",
            requirement_category="SECURITY",
            security_relevance_confirmed=True,
        )
        requirements = [
            self.requirement(
                requirement_id="REQ-FUNCTIONAL",
                category="FUNCTIONAL",
            ),
            self.requirement(
                requirement_id="REQ-SECURITY",
                category="SECURITY",
            ),
        ]
        finding["requirement_id"] = "REQ-FUNCTIONAL"
        unrelated = assess_requirements(requirements[:1], [finding])[0]

        finding["requirement_id"] = "REQ-SECURITY"
        relevant = assess_requirements(requirements[1:], [finding])[0]

        self.assertEqual(unrelated["status"], "UNKNOWN")
        self.assertEqual(unrelated["insufficient_evidence_ids"], ["E-SEC-DIRECT"])
        self.assertEqual(relevant["status"], "NOT_SATISFIED")
        self.assertEqual(relevant["contradicting_evidence_ids"], ["E-SEC-DIRECT"])

    def test_unmapped_test_is_not_associated_by_function_or_file(self) -> None:
        unmapped = self.evidence(
            "E-UNMAPPED",
            "SUPPORTS",
            requirement_id=None,
            function="sort_orders",
            file="orders.py",
        )
        assessment = assess_requirements([self.requirement()], [unmapped])[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["supporting_evidence_ids"], [])
        self.assertIn("unmapped", " ".join(assessment["evidence_gaps"]))

    def test_timeout_and_analyzer_failure_are_insufficient_not_failures(self) -> None:
        evidence = [
            self.evidence(
                "E-TIMEOUT",
                "INSUFFICIENT",
                tool_finding={"status": "TIMEOUT"},
            ),
            self.evidence(
                "E-ANALYZER",
                "INSUFFICIENT",
                evidence_type="SECURITY",
                tool_finding={"status": "FAILED"},
            ),
        ]

        assessment = assess_requirements([self.requirement()], evidence)[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(
            assessment["insufficient_evidence_ids"],
            ["E-TIMEOUT", "E-ANALYZER"],
        )
        self.assertEqual(assessment["contradicting_evidence_ids"], [])
        self.assertTrue(any("TIMEOUT" in gap for gap in assessment["evidence_gaps"]))
        self.assertTrue(any("FAILED" in gap for gap in assessment["evidence_gaps"]))

    def test_functional_timeout_cannot_be_promoted_to_contradiction(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [
                self.evidence(
                    "E-TIMEOUT-X",
                    "CONTRADICTS",
                    tool_finding={"status": "TIMEOUT"},
                )
            ],
        )[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["contradicting_evidence_ids"], [])
        self.assertEqual(
            assessment["insufficient_evidence_ids"],
            ["E-TIMEOUT-X"],
        )

    def test_functional_failure_without_valid_expected_behavior_is_not_contradiction(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [
                self.evidence(
                    "E-INVALID-FAIL",
                    "CONTRADICTS",
                    tool_finding={
                        "status": "FAILED",
                        "expected_behavior_valid": False,
                    },
                )
            ],
        )[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["contradicting_evidence_ids"], [])
        self.assertEqual(
            assessment["insufficient_evidence_ids"],
            ["E-INVALID-FAIL"],
        )

    def test_functional_failure_cannot_be_labelled_as_support(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [
                self.evidence(
                    "E-FAILED-SUPPORT",
                    "SUPPORTS",
                    tool_finding={
                        "status": "FAILED",
                        "expected_behavior_valid": True,
                    },
                )
            ],
        )[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["supporting_evidence_ids"], [])
        self.assertEqual(
            assessment["insufficient_evidence_ids"],
            ["E-FAILED-SUPPORT"],
        )

    def test_functional_success_cannot_be_labelled_as_contradiction(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [
                self.evidence(
                    "E-PASSED-CONTRADICTION",
                    "CONTRADICTS",
                    tool_finding={"status": "PASSED"},
                )
            ],
        )[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["contradicting_evidence_ids"], [])
        self.assertEqual(
            assessment["insufficient_evidence_ids"],
            ["E-PASSED-CONTRADICTION"],
        )

    def test_evidence_for_one_requirement_never_compensates_for_another(self) -> None:
        assessments = assess_requirements(
            [
                self.requirement(requirement_id="REQ-1"),
                self.requirement(requirement_id="REQ-2"),
            ],
            [self.evidence("E-1", "SUPPORTS", requirement_id="REQ-1")],
        )

        self.assertEqual(
            [item["status"] for item in assessments],
            ["SATISFIED", "UNKNOWN"],
        )
        self.assertEqual(assessments[1]["supporting_evidence_ids"], [])

    def test_one_assessment_is_returned_per_requirement_in_order(self) -> None:
        assessments = assess_requirements(
            [
                self.requirement(requirement_id="REQ-2", description="second"),
                self.requirement(requirement_id="REQ-1", description="first"),
            ],
            [],
        )

        self.assertEqual(len(assessments), 2)
        self.assertEqual(
            [item["requirement_id"] for item in assessments],
            ["REQ-2", "REQ-1"],
        )
        for assessment in assessments:
            self.assertEqual(
                set(assessment),
                {
                    "requirement_id",
                    "description",
                    "status",
                    "supporting_evidence_ids",
                    "contradicting_evidence_ids",
                    "partially_supporting_evidence_ids",
                    "insufficient_evidence_ids",
                    "explanation",
                    "evidence_gaps",
                    "recommended_action",
                },
            )

    def test_insufficient_evidence_prevents_satisfaction(self) -> None:
        assessment = assess_requirements(
            [self.requirement()],
            [
                self.evidence("E-S", "SUPPORTS"),
                self.evidence("E-I", "INSUFFICIENT"),
            ],
        )[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["supporting_evidence_ids"], ["E-S"])
        self.assertEqual(assessment["insufficient_evidence_ids"], ["E-I"])

    def test_explicit_partial_subscope_is_partially_satisfied(self) -> None:
        requirement = self.requirement(
            sub_requirements=["alpha", "beta"],
        )
        evidence = [
            self.evidence("E-A", "SUPPORTS", sub_requirement_id="alpha"),
        ]

        assessment = assess_requirements([requirement], evidence)[0]

        self.assertEqual(assessment["status"], "PARTIALLY_SATISFIED")
        self.assertTrue(any("beta" in gap for gap in assessment["evidence_gaps"]))

    def test_missing_evidence_ids_are_not_synthesized(self) -> None:
        record = self.evidence("E-X", "SUPPORTS")
        record["evidence_id"] = None
        assessment = assess_requirements(
            [self.requirement()],
            [record],
        )[0]

        self.assertEqual(assessment["status"], "UNKNOWN")
        self.assertEqual(assessment["supporting_evidence_ids"], [])
        self.assertEqual(assessment["insufficient_evidence_ids"], [])
        self.assertTrue(any("lack evidence_id" in gap for gap in assessment["evidence_gaps"]))

    def test_decide_status_is_independently_testable(self) -> None:
        self.assertEqual(
            decide_status(self.requirement(), [self.evidence("E-1", "SUPPORTS")]),
            "SATISFIED",
        )
        self.assertEqual(decide_status(self.requirement(), []), "UNKNOWN")

    def test_invalid_requirement_id_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            assess_requirements([{"description": "missing ID"}], [])


if __name__ == "__main__":
    unittest.main()
