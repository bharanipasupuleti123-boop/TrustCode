"""Tests for converting component outputs into common evidence records."""

from __future__ import annotations

import unittest

from backend.evidence.normalizer import normalize_evidence


class EvidenceNormalizerTests(unittest.TestCase):
    def test_functional_pass_supports_only_explicit_requirement(self) -> None:
        result = normalize_evidence(
            functional_results=[
                {
                    "test_id": "TEST-1",
                    "requirement_id": "REQ-1",
                    "status": "PASSED",
                    "expected_output": [1],
                    "actual_output": [1],
                    "source_file": "orders.py",
                    "run_id": "run-1",
                    "sub_requirement_id": "descending",
                },
                {
                    "test_id": "TEST-2",
                    "status": "PASSED",
                    "expected_output": 1,
                    "actual_output": 1,
                },
            ],
        )

        self.assertEqual(result[0]["evidence_type"], "FUNCTIONAL")
        self.assertEqual(result[0]["relationship"], "SUPPORTS")
        self.assertEqual(result[0]["requirement_id"], "REQ-1")
        self.assertEqual(result[0]["sub_requirement_id"], "descending")
        self.assertEqual(result[0]["source_tool"], "TrustCode test runner")
        self.assertIsNone(result[1]["requirement_id"])
        self.assertEqual(result[1]["relationship"], "INSUFFICIENT")

    def test_functional_failure_requires_valid_expected_behavior(self) -> None:
        result = normalize_evidence(
            functional_results=[
                {
                    "requirement_id": "REQ-1",
                    "status": "FAILED",
                    "expected_behavior_valid": True,
                    "expected_output": 3,
                    "actual_output": 2,
                },
                {
                    "requirement_id": "REQ-2",
                    "status": "FAILED",
                    "expected_behavior_valid": False,
                },
                {"requirement_id": "REQ-3", "status": "FAILED"},
            ],
        )

        self.assertEqual(result[0]["relationship"], "CONTRADICTS")
        self.assertEqual(result[1]["relationship"], "INSUFFICIENT")
        self.assertEqual(result[2]["relationship"], "INSUFFICIENT")

    def test_timeout_error_and_not_run_do_not_contradict(self) -> None:
        result = normalize_evidence(
            functional_results=[
                {"requirement_id": "REQ-1", "status": "TIMEOUT"},
                {"requirement_id": "REQ-2", "status": "ERROR"},
                {"requirement_id": "REQ-3", "status": "NOT_RUN"},
            ],
        )

        self.assertEqual(
            [item["relationship"] for item in result],
            ["INSUFFICIENT", "INSUFFICIENT", "INSUFFICIENT"],
        )

    def test_normalizes_every_evidence_type(self) -> None:
        result = normalize_evidence(
            static_findings=[{"finding": "Syntax error", "source_tool": "python.ast"}],
            security_findings={
                "status": "COMPLETED",
                "finding_status": "FINDINGS_FOUND",
                "source_tool": "Bandit",
                "source_tool_version": "1.8.6",
                "findings": [
                    {
                        "evidence_type": "SECURITY",
                        "finding": "shell usage",
                        "test_id": "B602",
                        "severity": "HIGH",
                        "confidence": "MEDIUM",
                    }
                ],
            },
            ast_findings=[{"finding": "Function declared", "source_tool": "python.ast"}],
            quality_findings=[{"finding": "Long function", "source_tool": "quality-tool"}],
            semantic_findings=[{"finding": "Requirement mention", "source_tool": "review"}],
        )

        self.assertEqual(
            [item["evidence_type"] for item in result],
            ["STATIC", "SECURITY", "AST", "QUALITY", "SEMANTIC"],
        )
        self.assertTrue(
            all(item["relationship"] == "INSUFFICIENT" for item in result),
        )
        security = result[1]
        self.assertEqual(security["source_tool"], "Bandit")
        self.assertEqual(security["source_tool_version"], "1.8.6")
        self.assertEqual(security["tool_finding"]["test_id"], "B602")

    def test_static_and_security_relationships_are_not_copied_as_contradicts(self) -> None:
        result = normalize_evidence(
            static_findings=[
                {
                    "finding": "Complexity warning",
                    "relationship": "CONTRADICTS",
                    "requirement_id": "REQ-1",
                }
            ],
            security_findings=[
                {
                    "finding": "Potential injection",
                    "relationship": "CONTRADICTS",
                    "requirement_id": "REQ-2",
                }
            ],
        )

        self.assertEqual(
            [item["relationship"] for item in result],
            ["INSUFFICIENT", "INSUFFICIENT"],
        )

    def test_optional_invalid_fields_are_null_and_original_is_retained(self) -> None:
        source = {
            "finding": "A finding",
            "source_tool": 4,
            "source_tool_version": [],
            "file": None,
            "function": 10,
            "line_start": True,
            "line_end": "3",
            "severity": None,
            "confidence": {},
            "run_id": "",
        }
        result = normalize_evidence(static_findings=[source])[0]

        for key in (
            "source_tool",
            "source_tool_version",
            "file",
            "function",
            "line_start",
            "line_end",
            "severity",
            "confidence",
            "run_id",
            "requirement_id",
        ):
            self.assertIsNone(result[key])
        self.assertEqual(result["tool_finding"], source)

    def test_line_aliases_and_source_file_alias_are_used(self) -> None:
        result = normalize_evidence(
            ast_findings=[
                {
                    "finding": "Function declaration",
                    "filename": "main.py",
                    "line_number": 4,
                    "end_line": 8,
                    "function_name": "run",
                }
            ],
        )[0]

        self.assertEqual(result["file"], "main.py")
        self.assertEqual(result["function"], "run")
        self.assertEqual(result["line_start"], 4)
        self.assertEqual(result["line_end"], 8)

    def test_missing_evidence_and_analyzer_failures_do_not_create_records(self) -> None:
        security_result = normalize_evidence(
            security_findings={
                "status": "FAILED",
                "finding_status": "NOT_AVAILABLE",
                "error_message": "Bandit missing",
                "findings": [],
            },
        )
        static_result = normalize_evidence(
            static_findings=[
                {
                    "evidence_type": "analyzer_error",
                    "finding": "Could not read source",
                    "severity": "ERROR",
                }
            ],
        )

        self.assertEqual(security_result, [])
        self.assertEqual(static_result, [])

    def test_unknown_requirement_mapping_is_never_inferred(self) -> None:
        result = normalize_evidence(
            functional_results=[
                {
                    "status": "PASSED",
                    "source_file": "REQ-1.py",
                    "function": "requirement_1",
                }
            ],
            static_findings=[
                {
                    "finding": "Function named requirement_1 exists",
                    "file": "REQ-1.py",
                    "function": "requirement_1",
                }
            ],
        )

        self.assertTrue(all(item["requirement_id"] is None for item in result))
        self.assertTrue(
            all(item["relationship"] == "INSUFFICIENT" for item in result),
        )

    def test_evidence_ids_are_deterministic_for_same_ordered_inputs(self) -> None:
        records = [{"finding": "Function defined", "line_start": 3}]

        first = normalize_evidence(ast_findings=records)
        second = normalize_evidence(ast_findings=records)

        self.assertEqual(first, second)
        self.assertTrue(first[0]["evidence_id"].startswith("EVD-"))

    def test_evidence_records_have_the_complete_common_schema(self) -> None:
        expected_keys = {
            "evidence_id",
            "requirement_id",
            "evidence_type",
            "source_tool",
            "finding",
            "relationship",
            "file",
            "function",
            "line_start",
            "line_end",
            "severity",
            "confidence",
            "run_id",
        }
        records = normalize_evidence(
            functional_results=[{"status": "TIMEOUT"}],
            static_findings=[{"finding": "observed"}],
            security_findings=[{"finding": "security"}],
            ast_findings=[{"finding": "syntax"}],
            quality_findings=[{"finding": "quality"}],
            semantic_findings=[{"finding": "semantic"}],
        )

        for record in records:
            self.assertTrue(expected_keys.issubset(record))
            self.assertIn(
                record["relationship"],
                {
                    "SUPPORTS",
                    "CONTRADICTS",
                    "PARTIALLY_SUPPORTS",
                    "INSUFFICIENT",
                },
            )

    def test_invalid_functional_record_is_skipped(self) -> None:
        self.assertEqual(
            normalize_evidence(
                functional_results=[None, "unexpected", {"status": "UNKNOWN"}],
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()