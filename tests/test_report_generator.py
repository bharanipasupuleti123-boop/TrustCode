"""Tests for traceable JSON and safely escaped HTML reports."""

from __future__ import annotations

import html
import json
import unittest
from datetime import datetime, timezone

from backend.reports.report_generator import (
    generate_html_report,
    generate_json_report,
    generate_report,
)


class ReportGeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.requirements = [
            {
                "requirement_id": "REQ-1",
                "description": "Sort orders in descending order.",
            },
            {
                "requirement_id": "REQ-2",
                "description": "Reject unsafe input.",
            },
        ]
        self.evidence = [
            {
                "evidence_id": "E-1",
                "requirement_id": "REQ-1",
                "evidence_type": "FUNCTIONAL",
                "source_tool": "test-runner",
                "finding": "Test passed for [9, 4].",
                "relationship": "SUPPORTS",
                "file": "orders.py",
                "function": "sort_orders",
                "line_start": 10,
                "line_end": 12,
                "severity": None,
                "confidence": "HIGH",
                "run_id": "run-1",
                "tool_finding": {"status": "PASSED"},
            },
            {
                "evidence_id": "E-2",
                "requirement_id": "REQ-2",
                "evidence_type": "SECURITY",
                "source_tool": "Bandit",
                "finding": "Potential shell injection.",
                "relationship": "INSUFFICIENT",
                "file": "orders.py",
                "function": None,
                "line_start": 20,
                "line_end": 20,
                "severity": "HIGH",
                "confidence": "MEDIUM",
                "run_id": "run-1",
                "tool_finding": {"test_id": "B602"},
            },
        ]
        self.assessments = [
            {
                "requirement_id": "REQ-1",
                "description": "Sort orders in descending order.",
                "status": "SATISFIED",
                "supporting_evidence_ids": ["E-1"],
                "contradicting_evidence_ids": [],
                "partially_supporting_evidence_ids": [],
                "insufficient_evidence_ids": [],
                "explanation": "Fusion explanation cites [E-1].",
                "evidence_gaps": [],
                "recommended_action": "Review broader input coverage.",
            },
            {
                "requirement_id": "REQ-2",
                "description": "Reject unsafe input.",
                "status": "UNKNOWN",
                "supporting_evidence_ids": [],
                "contradicting_evidence_ids": [],
                "partially_supporting_evidence_ids": [],
                "insufficient_evidence_ids": ["E-2"],
                "explanation": "Security finding is insufficient.",
                "evidence_gaps": ["No functional security test supplied."],
                "recommended_action": "Add a mapped security test.",
            },
        ]
        self.metadata = {
            "project_id": "trustcode-sample",
            "run_id": "run-1",
            "original_requirements": (
                "Sort orders in descending order.\nReject unsafe input."
            ),
            "run_datetime": datetime(2026, 11, 25, 4, 0, tzinfo=timezone.utc),
            "analysis_status": "COMPLETED_WITH_ERRORS",
            "analyzer_statuses": {
                "functional": {"status": "COMPLETED", "result_count": 1},
                "static": {"status": "COMPLETED", "finding_count": 0},
                "security": {"status": "NOT_INSTALLED"},
            },
            "errors": ["security analyzer unavailable"],
            "warnings": ["input was not fully tested"],
            "requirement_mappings": {
                "parsed": True,
                "mappings": [
                    {
                        "requirement_id": "REQ-1",
                        "matched_keywords": ["sort"],
                        "locations": [
                            {"node_type": "function", "name": "sort_orders", "line": 1},
                        ],
                    },
                ],
            },
        }

    def test_report_contains_one_entry_per_requirement_and_traceable_evidence(self) -> None:
        report = generate_report(
            self.requirements,
            self.evidence,
            self.assessments,
            self.metadata,
        )

        self.assertEqual(len(report["requirements"]), 2)
        first = report["requirements"][0]
        self.assertEqual(first["requirement_id"], "REQ-1")
        self.assertEqual(first["status"], "SATISFIED")
        self.assertEqual(first["supporting_evidence"][0]["evidence_id"], "E-1")
        self.assertEqual(first["functional_test_results"][0]["source_tool"], "test-runner")
        self.assertEqual(first["functional_test_results"][0]["file"], "orders.py")
        self.assertEqual(first["functional_test_results"][0]["function"], "sort_orders")
        self.assertEqual(first["functional_test_results"][0]["line_start"], 10)
        self.assertEqual(first["functional_test_results"][0]["line_end"], 12)

    def test_unknown_status_and_security_warning_are_distinguished(self) -> None:
        report = generate_report(
            self.requirements,
            self.evidence,
            self.assessments,
            self.metadata,
        )
        second = report["requirements"][1]

        self.assertEqual(second["status"], "UNKNOWN")
        self.assertEqual(second["security_findings"][0]["severity"], "HIGH")
        self.assertEqual(second["insufficient_evidence"][0]["evidence_id"], "E-2")
        self.assertIn("does not by itself verify", second["explanation"])
        self.assertEqual(second["security_findings"][0]["classification"], "SECURITY_WARNING")
        self.assertIn("No functional security test supplied.", second["evidence_gaps"])

    def test_report_explanation_is_grounded_in_supplied_evidence_not_free_text(self) -> None:
        altered_assessments = [dict(item) for item in self.assessments]
        altered_assessments[0]["explanation"] = "Unsubstantiated success claim."
        report = generate_report(
            self.requirements,
            self.evidence,
            altered_assessments,
            self.metadata,
        )
        first = report["requirements"][0]

        self.assertNotIn("Unsubstantiated success claim", first["explanation"])
        self.assertIn("E-1", first["explanation"])
        self.assertIn("Test passed for [9, 4].", first["explanation"])
        self.assertEqual(first["fusion_explanation"], "Unsubstantiated success claim.")

    def test_functional_failure_cannot_substantiate_support_assessment(self) -> None:
        evidence = [
            {
                **self.evidence[0],
                "tool_finding": {
                    "status": "FAILED",
                    "expected_behavior_valid": True,
                },
            }
        ]
        report = generate_report(
            [self.requirements[0]], evidence, [self.assessments[0]], self.metadata
        )
        requirement = report["requirements"][0]

        self.assertEqual(requirement["status"], "UNKNOWN")
        self.assertEqual(requirement["supporting_evidence"], [])
        self.assertEqual(requirement["insufficient_evidence"][0]["evidence_id"], "E-1")
        self.assertTrue(
            any(
                "does not match the evidence-derived status" in gap
                for gap in requirement["evidence_gaps"]
            )
        )

        json_report = json.loads(
            generate_json_report(
                [self.requirements[0]], evidence, [self.assessments[0]], self.metadata
            )
        )
        html_report = generate_html_report(
            [self.requirements[0]], evidence, [self.assessments[0]], self.metadata
        )
        self.assertEqual(json_report["requirements"][0]["status"], "UNKNOWN")
        self.assertIn('<span class="badge status-unknown">UNKNOWN</span>', html_report)

    def test_evidence_without_id_cannot_support_a_forged_assessment(self) -> None:
        evidence = [
            {
                key: value
                for key, value in self.evidence[0].items()
                if key != "evidence_id"
            }
        ]
        report = generate_report(
            [self.requirements[0]], evidence, [self.assessments[0]], self.metadata
        )
        requirement = report["requirements"][0]

        self.assertEqual(requirement["status"], "UNKNOWN")
        self.assertEqual(requirement["supporting_evidence"], [])
        self.assertEqual(requirement["insufficient_evidence"][0]["evidence_id"], None)

    def test_distinct_declared_subscopes_preserve_partial_verdict(self) -> None:
        requirement = {
            **self.requirements[0],
            "sub_requirements": ["ascending", "descending"],
        }
        supporting = {
            **self.evidence[0],
            "sub_requirement_id": "ascending",
        }
        contradicting = {
            **self.evidence[0],
            "evidence_id": "E-3",
            "relationship": "CONTRADICTS",
            "sub_requirement_id": "descending",
            "tool_finding": {
                "status": "FAILED",
                "expected_behavior_valid": True,
            },
        }
        assessment = {
            **self.assessments[0],
            "status": "PARTIALLY_SATISFIED",
            "supporting_evidence_ids": ["E-1"],
            "contradicting_evidence_ids": ["E-3"],
        }

        report = generate_report(
            [requirement],
            [supporting, contradicting],
            [assessment],
            self.metadata,
        )
        self.assertEqual(report["requirements"][0]["status"], "PARTIALLY_SATISFIED")

    def test_missing_evidence_and_missing_assessment_remain_unknown(self) -> None:
        report = generate_report(
            [self.requirements[0]],
            [],
            [],
            self.metadata,
        )
        requirement = report["requirements"][0]

        self.assertEqual(requirement["status"], "UNKNOWN")
        self.assertIn("No evidence was supplied", requirement["explanation"])
        self.assertTrue(requirement["evidence_gaps"])
        self.assertEqual(requirement["functional_test_results"], [])
        self.assertIsNone(report["trust_score"])
        self.assertEqual(report["known_requirement_count"], 0)
        self.assertEqual(report["unknown_requirement_count"], 1)
        self.assertEqual(report["known_evidence_coverage_percent"], 0.0)

    def test_assessment_evidence_ids_absent_from_records_are_not_fabricated(self) -> None:
        assessment = dict(self.assessments[0])
        assessment["supporting_evidence_ids"] = ["E-DOES-NOT-EXIST"]

        report = generate_report(
            [self.requirements[0]],
            [],
            [assessment],
            self.metadata,
        )
        requirement = report["requirements"][0]

        self.assertEqual(requirement["supporting_evidence"], [])
        self.assertIn("E-DOES-NOT-EXIST", " ".join(requirement["evidence_gaps"]))
        self.assertIn("not present", requirement["explanation"])

    def test_json_is_valid_and_preserves_run_metadata(self) -> None:
        result = generate_json_report(
            self.requirements,
            self.evidence,
            self.assessments,
            self.metadata,
        )
        parsed = json.loads(result)

        self.assertEqual(parsed["project_id"], "trustcode-sample")
        self.assertEqual(parsed["run_id"], "run-1")
        self.assertEqual(parsed["run_datetime"], "2026-11-25T04:00:00+00:00")
        self.assertEqual(
            parsed["original_requirements"],
            "Sort orders in descending order.\nReject unsafe input.",
        )
        self.assertEqual(parsed["trust_score"], 100)
        self.assertEqual(
            parsed["requirement_mappings"]["mappings"][0]["requirement_id"],
            "REQ-1",
        )

    def test_summary_categorizes_coverage_verdicts_and_missing_tests(self) -> None:
        requirements = [dict(item) for item in self.requirements]
        requirements[0]["category"] = "FUNCTIONAL"
        report = generate_report(
            requirements,
            self.evidence,
            self.assessments,
            self.metadata,
        )

        self.assertEqual(
            report["analysis_summary"]["analysis_status"],
            "COMPLETED_WITH_ERRORS",
        )
        self.assertEqual(report["verdict_distribution"]["SATISFIED"], 1)
        self.assertEqual(report["verdict_distribution"]["UNKNOWN"], 1)
        self.assertEqual(report["requirement_coverage"]["evidence_coverage_percent"], 100)
        self.assertEqual(report["known_requirement_count"], 1)
        self.assertEqual(report["unknown_requirement_count"], 1)
        self.assertEqual(report["known_evidence_coverage_percent"], 50.0)
        self.assertEqual(report["contradictory_finding_count"], 0)
        self.assertEqual(report["requirements"][0]["category"], "FUNCTIONAL")
        self.assertEqual(report["requirements"][1]["category"], "UNCLASSIFIED")
        self.assertEqual(report["functional_test_results"][0]["test_status"], "PASSED")
        self.assertEqual(
            report["functional_test_results"][0]["analyzer"],
            "test-runner",
        )
        self.assertEqual(report["security_findings"][0]["source_tool"], "Bandit")
        self.assertEqual(
            report["unmapped_requirements"][0]["requirement_id"],
            "REQ-2",
        )
        self.assertEqual(
            report["requirements_without_test_evidence"][0]["requirement_id"],
            "REQ-2",
        )
        self.assertEqual(
            report["unknown_or_incomplete_evidence"]["unknown_requirements"][0][
                "requirement_id"
            ],
            "REQ-2",
        )
        self.assertEqual(
            report["unknown_or_incomplete_evidence"]["incomplete_analyzers"][0],
            {"analyzer": "security", "status": "NOT_INSTALLED"},
        )

    def test_conflicting_evidence_lists_support_and_contradiction_ids(self) -> None:
        contradictory = {
            **self.evidence[0],
            "evidence_id": "E-3",
            "relationship": "CONTRADICTS",
            "tool_finding": {
                "status": "FAILED",
                "expected_behavior_valid": True,
            },
        }
        assessment = {
            **self.assessments[0],
            "status": "PARTIALLY_SATISFIED",
            "contradicting_evidence_ids": ["E-3"],
        }
        report = generate_report(
            [self.requirements[0]],
            [self.evidence[0], contradictory],
            [assessment],
            self.metadata,
        )

        self.assertEqual(
            report["conflicting_evidence"],
            [
                {
                    "requirement_id": "REQ-1",
                    "supporting_evidence_ids": ["E-1"],
                    "contradicting_evidence_ids": ["E-3"],
                }
            ],
        )
        self.assertEqual(report["contradictory_finding_count"], 1)
        self.assertEqual(report["requirements"][0]["status"], "UNKNOWN")

    def test_html_escapes_all_untrusted_content(self) -> None:
        requirements = [{"requirement_id": "<REQ>", "description": "<script>alert(1)</script>"}]
        evidence = [
            {
                "evidence_id": "E-X",
                "requirement_id": "<REQ>",
                "evidence_type": "SECURITY",
                "source_tool": "<img src=x onerror=alert(1)>",
                "finding": "<script>unsafe()</script>",
                "relationship": "INSUFFICIENT",
                "file": "<file>.py",
                "function": None,
                "line_start": None,
                "line_end": None,
            }
        ]
        assessments = [
            {
                "requirement_id": "<REQ>",
                "status": "UNKNOWN",
                "evidence_gaps": ["<b>missing</b>"],
                "recommended_action": "<script>action()</script>",
            }
        ]

        result = generate_html_report(
            requirements,
            evidence,
            assessments,
            {"project_id": "<project>"},
        )

        self.assertNotIn("<script>", result)
        self.assertNotIn("<img src=x", result)
        self.assertIn(html.escape("<script>alert(1)</script>"), result)
        self.assertIn(html.escape("<script>unsafe()</script>"), result)
        self.assertIn("status-unknown", result)

    def test_html_report_displays_code_mapping_as_non_verdict_provenance(self) -> None:
        result = generate_html_report(
            self.requirements,
            self.evidence,
            self.assessments,
            self.metadata,
        )

        self.assertIn("Requirement-to-code mapping", result)
        self.assertIn("Keyword-matched AST locations", result)
        self.assertIn("sort_orders (line 1)", result)

    def test_html_report_contains_traceable_sections_and_print_styles(self) -> None:
        result = generate_html_report(
            self.requirements,
            self.evidence,
            self.assessments,
            self.metadata,
        )

        for expected in (
            "Original natural-language requirements",
            "Overall analysis summary",
            "Requirement verdict distribution",
            "Functional test results",
            "Static analysis findings",
            "Security findings",
            "Requirements without test evidence",
            "Unknown or incomplete evidence",
            "Conflicting evidence",
            "Limitations",
            "Recommended next actions",
            "<details",
            "@media print",
        ):
            self.assertIn(expected, result)

    def test_empty_requirements_and_evidence_are_valid(self) -> None:
        report = generate_report([], [], [], {})
        json_output = generate_json_report([], [], [], {})
        html_output = generate_html_report([], [], [], {})

        self.assertEqual(report["requirements"], [])
        self.assertEqual(json.loads(json_output)["requirements"], [])
        self.assertIn("No atomic requirements were supplied.", html_output)

    def test_unmapped_evidence_is_visible_but_not_associated(self) -> None:
        evidence = [
            {
                **self.evidence[0],
                "requirement_id": None,
            }
        ]
        report = generate_report(
            [self.requirements[0]],
            evidence,
            [self.assessments[0]],
            self.metadata,
        )

        self.assertEqual(report["requirements"][0]["functional_test_results"], [])
        self.assertEqual(
            report["unmapped_or_unassociated_evidence"][0]["evidence_id"],
            "E-1",
        )

    def test_analyzer_execution_status_is_distinct_from_findings(self) -> None:
        report = generate_report(
            [],
            [],
            [],
            {"analyzer_statuses": {"security": "TIMEOUT"}},
        )

        self.assertEqual(report["analyzer_statuses"], {"security": "TIMEOUT"})
        self.assertEqual(report["unmapped_or_unassociated_evidence"], [])

    def test_report_preserves_test_mapping_and_requirement_coverage(self) -> None:
        metadata = {
            **self.metadata,
            "test_mappings": {
                "total_test_cases": 1,
                "coverage_percent": 50.0,
                "mappings": [
                    {
                        "test_id": "TEST-1",
                        "requirement_ids": ["REQ-1"],
                        "mapping_type": "explicit",
                        "confidence": 1.0,
                    }
                ],
            },
            "test_coverage": [
                {
                    "requirement_id": "REQ-1",
                    "test_ids": ["TEST-1"],
                    "mapping_status": "explicit_reference",
                }
            ],
        }
        report = generate_report(
            self.requirements,
            self.evidence,
            self.assessments,
            metadata,
        )
        html_report = generate_html_report(
            self.requirements,
            self.evidence,
            self.assessments,
            metadata,
        )

        self.assertEqual(report["test_mappings"]["total_test_cases"], 1)
        self.assertEqual(report["test_coverage"][0]["mapping_status"], "explicit_reference")
        self.assertEqual(report["analysis_summary"]["test_mapping_coverage_percent"], 50.0)
        self.assertIn("Test-to-requirement mapping and coverage", html_report)
        self.assertIn("TEST-1", html_report)

    def test_requirement_diagnostics_distinguish_test_and_evidence_states(self) -> None:
        functional_evidence = [
            {
                **self.evidence[0],
                "evidence_id": "E-PASS",
                "finding": "Declared test passed.",
                "tool_finding": {"test_id": "TEST-PASS", "status": "PASSED"},
            },
            {
                **self.evidence[0],
                "evidence_id": "E-FAIL",
                "finding": "Declared test failed.",
                "relationship": "CONTRADICTS",
                "tool_finding": {
                    "test_id": "TEST-FAIL",
                    "status": "FAILED",
                    "expected_behavior_valid": True,
                },
            },
            {
                **self.evidence[0],
                "evidence_id": "E-NOT-RUN",
                "finding": "Sandbox unavailable.",
                "relationship": "INSUFFICIENT",
                "tool_finding": {
                    "test_id": "TEST-NOT-RUN",
                    "status": "NOT_RUN",
                },
            },
        ]
        assessment = {
            **self.assessments[0],
            "status": "UNKNOWN",
            "supporting_evidence_ids": ["E-PASS"],
            "contradicting_evidence_ids": ["E-FAIL"],
            "insufficient_evidence_ids": ["E-NOT-RUN"],
        }
        metadata = {
            **self.metadata,
            "requirement_mappings": {
                "parsed": True,
                "mappings": [
                    {
                        "requirement_id": "REQ-1",
                        "mapping_type": "candidate",
                        "matched_keywords": ["sort"],
                        "score": 1,
                        "confidence": 0.5,
                        "locations": [
                            {
                                "node_type": "function",
                                "name": "sort_orders",
                                "qualified_name": "sort_orders",
                                "file_path": "orders.py",
                                "line": 10,
                                "end_line": 12,
                            },
                        ],
                    },
                ],
            },
        }

        report = generate_report(
            [self.requirements[0]],
            functional_evidence,
            [assessment],
            metadata,
        )
        requirement = report["requirements"][0]
        diagnostics = requirement["verification_diagnostics"]

        self.assertEqual(requirement["status"], "UNKNOWN")
        self.assertEqual(diagnostics["associated_evidence_count"], 3)
        self.assertEqual(diagnostics["functional_test_count"], 3)
        self.assertEqual(diagnostics["passed_test_count"], 1)
        self.assertEqual(diagnostics["failed_test_count"], 1)
        self.assertEqual(diagnostics["not_run_test_count"], 1)
        self.assertEqual(
            diagnostics["evidence_relationship_counts"],
            {"SUPPORTS": 1, "CONTRADICTS": 1, "PARTIALLY_SUPPORTS": 0, "INSUFFICIENT": 1},
        )
        self.assertEqual(diagnostics["code_mapping"]["status"], "CANDIDATE")
        self.assertEqual(
            diagnostics["code_mapping"]["locations"][0]["qualified_name"],
            "sort_orders",
        )

        html_report = generate_html_report(
            [self.requirements[0]],
            functional_evidence,
            [assessment],
            metadata,
        )
        self.assertIn("1 passed, 1 failed, 1 not run", html_report)
        self.assertIn("sort_orders (line 10)", html_report)


if __name__ == "__main__":
    unittest.main()
