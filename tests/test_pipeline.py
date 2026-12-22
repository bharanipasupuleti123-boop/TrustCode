"""Integration tests for the TrustCode verification pipeline."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.requirements.extractor import extract_requirements
from backend.verification.pipeline import _requirement_records, run_pipeline
from backend.verification.test_runner import execution_sandbox_status


@unittest.skipUnless(
    execution_sandbox_status()["enabled"],
    "Linux Bubblewrap sandbox is unavailable",
)
class VerificationPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.source = self.root / "submission.py"
        self.source.write_text(
            "def sort_orders(orders):\n"
            "    return sorted(orders, reverse=True)\n",
            encoding="utf-8",
        )
        self.requirements = [
            {
                "requirement_id": "REQ-1",
                "description": "Sort values in descending order.",
            }
        ]
        self.test_cases = [
            {
                "test_id": "TEST-1",
                "requirement_id": "REQ-1",
                "function": "sort_orders",
                "args": [[2, 5, 1]],
                "expected": [5, 2, 1],
            }
        ]
        self.config = {
            "report_dir": str(self.root / "reports"),
            "security_timeout": 1.0,
            "project_id": "pipeline-test",
        }

    @staticmethod
    def no_findings_security(source_file: Path, **kwargs: object) -> dict[str, object]:
        return {
            "status": "COMPLETED",
            "finding_status": "NO_FINDINGS",
            "source_tool": "Bandit",
            "source_tool_version": "test-version",
            "file": str(source_file),
            "findings": [],
            "error_message": None,
            "warnings": [],
        }

    def test_runs_components_and_writes_json_and_html_reports(self) -> None:
        with patch(
            "backend.verification.pipeline.security_analyzer.analyze_source",
            side_effect=self.no_findings_security,
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                self.test_cases,
                "RUN-1",
                self.config,
            )

        self.assertEqual(result["run_id"], "RUN-1")
        self.assertEqual(result["analyzer_summaries"]["functional"]["status"], "COMPLETED")
        self.assertEqual(result["analyzer_summaries"]["static"]["status"], "COMPLETED")
        self.assertEqual(result["analyzer_summaries"]["mapping"]["status"], "COMPLETED")
        self.assertTrue(result["requirement_mappings"]["mappings"])
        self.assertEqual(result["analyzer_summaries"]["security"]["finding_status"], "NO_FINDINGS")
        self.assertEqual(
            result["raw_analyzer_results"]["functional"][0]["status"],
            "PASSED",
        )
        self.assertEqual(
            result["raw_analyzer_results"]["functional"][0]["run_id"],
            result["run_id"],
        )
        self.assertEqual(result["requirement_assessments"][0]["status"], "SATISFIED")
        self.assertTrue(Path(result["json_report_path"]).is_file())
        self.assertTrue(Path(result["html_report_path"]).is_file())
        report = json.loads(Path(result["json_report_path"]).read_text(encoding="utf-8"))
        self.assertEqual(report["run_id"], "RUN-1")
        self.assertEqual(report["project_id"], "pipeline-test")
        self.assertEqual(report["requirements"][0]["status"], "SATISFIED")
        self.assertTrue(report["requirement_mappings"]["mappings"])
        self.assertEqual(result["errors"], [])

    def test_pipeline_reports_disabled_test_execution_without_fabricating_evidence(self) -> None:
        with patch(
            "backend.verification.test_runner.shutil.which",
            return_value=None,
        ):
            with patch(
                "backend.verification.pipeline.security_analyzer.analyze_source",
                side_effect=self.no_findings_security,
            ):
                result = run_pipeline(
                    self.source,
                    self.requirements,
                    self.test_cases,
                    "RUN-TESTS-DISABLED",
                    self.config,
                )

        test_result = result["raw_analyzer_results"]["functional"][0]
        self.assertEqual(test_result["status"], "NOT_RUN")
        self.assertIn("Execution disabled", test_result["error_message"])
        self.assertEqual(
            result["analyzer_summaries"]["functional"]["not_run_count"],
            1,
        )
        self.assertEqual(result["requirement_assessments"][0]["status"], "UNKNOWN")
        self.assertTrue(any("was not run" in error for error in result["errors"]))

    def test_extracted_requirements_flow_through_pipeline_and_reports(self) -> None:
        extracted = extract_requirements(
            "Sort values in descending order."
        )
        test_cases = [
            {
                "test_id": "TEST-EXTRACTED",
                "requirement_id": extracted[0].id,
                "function": "sort_orders",
                "args": [[2, 5, 1]],
                "expected": [5, 2, 1],
            }
        ]
        with patch(
            "backend.verification.pipeline.security_analyzer.analyze_source",
            side_effect=self.no_findings_security,
        ):
            result = run_pipeline(
                self.source,
                extracted,
                test_cases,
                "RUN-EXTRACTED",
                self.config,
            )
            serialized_result = run_pipeline(
                self.source,
                [extracted[0].to_dict()],
                test_cases,
                "RUN-SERIALIZED-EXTRACTED",
                self.config,
            )

        self.assertEqual(result["requirement_assessments"][0]["status"], "SATISFIED")
        report = json.loads(
            Path(result["json_report_path"]).read_text(encoding="utf-8")
        )
        self.assertEqual(
            report["requirements"][0]["requirement_id"],
            extracted[0].id,
        )
        self.assertEqual(
            report["requirements"][0]["description"],
            extracted[0].text,
        )
        self.assertTrue(Path(result["html_report_path"]).is_file())
        self.assertEqual(result["errors"], [])
        self.assertEqual(
            serialized_result["requirement_assessments"][0]["status"],
            "SATISFIED",
        )

    def test_security_failure_is_preserved_without_erasing_other_evidence(self) -> None:
        security_error = {
            "status": "NOT_INSTALLED",
            "finding_status": "NOT_AVAILABLE",
            "source_tool": "Bandit",
            "source_tool_version": "unknown",
            "file": str(self.source),
            "findings": [],
            "error_message": "Bandit unavailable",
            "warnings": [],
        }
        with patch(
            "backend.verification.pipeline.security_analyzer.analyze_source",
            return_value=security_error,
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                self.test_cases,
                "RUN-SEC-ERROR",
                self.config,
            )

        self.assertEqual(
            result["analyzer_summaries"]["security"]["status"],
            "NOT_INSTALLED",
        )
        self.assertEqual(
            result["raw_analyzer_results"]["functional"][0]["status"],
            "PASSED",
        )
        self.assertEqual(result["requirement_assessments"][0]["status"], "SATISFIED")
        self.assertTrue(any("Bandit unavailable" in error for error in result["errors"]))
        self.assertIsNotNone(result["json_report_path"])

    def test_functional_mismatch_is_not_silently_converted_to_contradiction(self) -> None:
        failing_case = [
            {
                **self.test_cases[0],
                "expected": [1, 2, 5],
            }
        ]
        with patch(
            "backend.verification.pipeline.security_analyzer.analyze_source",
            side_effect=self.no_findings_security,
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                failing_case,
                "RUN-FAIL",
                self.config,
            )

        self.assertEqual(
            result["raw_analyzer_results"]["functional"][0]["status"],
            "FAILED",
        )
        self.assertEqual(result["requirement_assessments"][0]["status"], "UNKNOWN")
        self.assertEqual(
            result["requirement_assessments"][0]["contradicting_evidence_ids"],
            [],
        )

    def test_explicitly_validated_functional_failure_contradicts_requirement(self) -> None:
        failing_case = [
            {
                **self.test_cases[0],
                "expected": [1, 2, 5],
                "expected_behavior_valid": True,
            }
        ]
        with patch(
            "backend.verification.pipeline.security_analyzer.analyze_source",
            side_effect=self.no_findings_security,
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                failing_case,
                "RUN-VALIDATED-FAIL",
                self.config,
            )

        self.assertEqual(
            result["raw_analyzer_results"]["functional"][0]["status"],
            "FAILED",
        )
        self.assertTrue(
            result["raw_analyzer_results"]["functional"][0]["expected_behavior_valid"],
        )
        self.assertEqual(
            result["requirement_assessments"][0]["status"],
            "NOT_SATISFIED",
        )
        self.assertEqual(
            result["analyzer_summaries"]["functional"]["assertion_failure_count"],
            1,
        )

    def test_unmapped_test_is_reported_as_warning_without_requirement_association(self) -> None:
        unknown_mapping = [
            {
                **self.test_cases[0],
                "requirement_id": "REQ-UNKNOWN",
            }
        ]
        with patch(
            "backend.verification.pipeline.security_analyzer.analyze_source",
            side_effect=self.no_findings_security,
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                unknown_mapping,
                "RUN-UNKNOWN-MAPPING",
                self.config,
            )

        self.assertEqual(result["requirement_assessments"][0]["status"], "UNKNOWN")
        self.assertTrue(any("REQ-UNKNOWN" in warning for warning in result["warnings"]))
        self.assertEqual(
            result["normalized_evidence"][0]["requirement_id"],
            "REQ-UNKNOWN",
        )

    def test_static_analyzer_failure_does_not_stop_functional_runner(self) -> None:
        with (
            patch(
                "backend.verification.pipeline.static_analyzer.analyze_source",
                side_effect=RuntimeError("static unavailable"),
            ),
            patch(
                "backend.verification.pipeline.security_analyzer.analyze_source",
                side_effect=self.no_findings_security,
            ),
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                self.test_cases,
                "RUN-STATIC-ERROR",
                self.config,
            )

        self.assertEqual(result["analyzer_summaries"]["static"]["status"], "FAILED")
        self.assertEqual(
            result["raw_analyzer_results"]["functional"][0]["status"],
            "PASSED",
        )
        self.assertEqual(result["requirement_assessments"][0]["status"], "SATISFIED")
        self.assertTrue(any("static unavailable" in error for error in result["errors"]))

    def test_empty_requirements_and_cases_still_generate_reports(self) -> None:
        with patch(
            "backend.verification.pipeline.security_analyzer.analyze_source",
            side_effect=self.no_findings_security,
        ):
            result = run_pipeline(
                self.source,
                [],
                [],
                "RUN-EMPTY",
                self.config,
            )

        self.assertTrue(result["normalized_evidence"])
        self.assertEqual(result["requirement_assessments"], [])
        report = json.loads(Path(result["json_report_path"]).read_text(encoding="utf-8"))
        self.assertEqual(report["requirements"], [])
        self.assertTrue(report["unmapped_or_unassociated_evidence"])

    def test_missing_source_is_reported_without_skipping_other_stages(self) -> None:
        missing_source = self.root / "missing.py"
        with patch(
            "backend.verification.pipeline.security_analyzer.analyze_source",
            return_value={
                "status": "FAILED",
                "finding_status": "NOT_AVAILABLE",
                "source_tool": "Bandit",
                "source_tool_version": "unknown",
                "file": str(missing_source),
                "findings": [],
                "error_message": "Source file does not exist",
                "warnings": [],
            },
        ):
            result = run_pipeline(
                missing_source,
                self.requirements,
                self.test_cases,
                "RUN-MISSING-SOURCE",
                self.config,
            )

        self.assertTrue(any("Source file is missing" in error for error in result["errors"]))
        self.assertEqual(result["analyzer_summaries"]["functional"]["result_count"], 1)
        self.assertEqual(result["analyzer_summaries"]["static"]["status"], "FAILED")
        self.assertEqual(result["requirement_assessments"][0]["status"], "UNKNOWN")

    def test_invalid_inputs_are_rejected_before_analyzers_run(self) -> None:
        with patch(
            "backend.verification.pipeline.test_runner.run_tests",
        ) as runner:
            with self.assertRaises(ValueError):
                run_pipeline(
                    self.source,
                    [{"description": "missing ID"}],
                    self.test_cases,
                    "RUN-INVALID",
                    self.config,
                )
        runner.assert_not_called()

    def test_run_id_cannot_escape_report_directory(self) -> None:
        with self.assertRaises(ValueError):
            run_pipeline(
                self.source,
                self.requirements,
                self.test_cases,
                "..\\outside",
                self.config,
            )


class NonSandboxPipelineDiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.source = self.root / "submission.py"
        self.source.write_text(
            "def sort_orders(values):\n"
            "    return sorted(values, reverse=True)\n",
            encoding="utf-8",
        )
        self.requirements = [
            {
                "requirement_id": "REQ-1",
                "description": "Sort values in descending order.",
            },
        ]
        self.config = {
            "report_dir": str(self.root / "reports"),
            "security_timeout": 1.0,
            "project_id": "diagnostic-test",
        }

    @staticmethod
    def no_findings_security(source_file: Path, **kwargs: object) -> dict[str, object]:
        return {
            "status": "COMPLETED",
            "finding_status": "NO_FINDINGS",
            "source_tool": "Bandit",
            "source_tool_version": "test-version",
            "file": str(source_file),
            "findings": [],
            "error_message": None,
            "warnings": [],
        }

    def _test_result(self, test_id: str, status: str) -> dict[str, object]:
        return {
            "test_id": test_id,
            "requirement_id": "REQ-1",
            "status": status,
            "expected_output": [5, 2, 1],
            "actual_output": None if status == "NOT_RUN" else [5, 2, 1],
            "error_message": "Sandbox unavailable." if status == "NOT_RUN" else None,
            "execution_duration_seconds": 0.0,
            "source_file": str(self.source),
            "run_id": "RUN-DIAGNOSTIC",
            "function": "sort_orders",
            "expected_behavior_valid": None,
            "sub_requirement_id": None,
        }

    def test_all_not_run_cases_remain_unknown_and_report_explicit_counts(self) -> None:
        cases = [
            {
                "test_id": "TEST-1",
                "requirement_id": "REQ-1",
                "function": "sort_orders",
                "args": [[2, 5, 1]],
                "expected": [5, 2, 1],
            },
            {
                "test_id": "TEST-2",
                "requirement_id": "REQ-1",
                "function": "sort_orders",
                "args": [[1, 3]],
                "expected": [3, 1],
            },
        ]
        with (
            patch(
                "backend.verification.pipeline.test_runner.run_tests",
                return_value=[
                    self._test_result("TEST-1", "NOT_RUN"),
                    self._test_result("TEST-2", "NOT_RUN"),
                ],
            ),
            patch(
                "backend.verification.pipeline.static_analyzer.analyze_source",
                return_value=[],
            ),
            patch(
                "backend.verification.pipeline.security_analyzer.analyze_source",
                side_effect=self.no_findings_security,
            ),
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                cases,
                "RUN-NOT-RUN-DIAGNOSTICS",
                self.config,
            )

        self.assertEqual(
            result["requirement_assessments"][0]["status"],
            "UNKNOWN",
        )
        self.assertEqual(
            result["analyzer_summaries"]["evidence_normalization"]["status"],
            "COMPLETED",
        )
        self.assertEqual(
            result["analyzer_summaries"]["evidence_fusion"]["status"],
            "COMPLETED",
        )
        report = json.loads(
            Path(result["json_report_path"]).read_text(encoding="utf-8"),
        )
        requirement = report["requirements"][0]
        diagnostics = requirement["verification_diagnostics"]
        self.assertEqual(diagnostics["functional_test_count"], 2)
        self.assertEqual(diagnostics["not_run_test_count"], 2)
        self.assertEqual(diagnostics["associated_evidence_count"], 2)
        self.assertEqual(
            diagnostics["evidence_relationship_counts"]["INSUFFICIENT"],
            2,
        )
        self.assertEqual(diagnostics["code_mapping"]["status"], "CANDIDATE")
        self.assertEqual(report["analysis_summary"]["requirements_with_evidence"], 1)
        self.assertEqual(report["analysis_summary"]["requirements_with_usable_evidence"], 0)
        self.assertEqual(
            report["analysis_summary"]["requirements_with_only_insufficient_evidence"],
            1,
        )
        html_report = Path(result["html_report_path"]).read_text(encoding="utf-8")
        self.assertIn("0 passed, 0 failed, 2 not run", html_report)

    def test_fusion_failure_is_component_scoped_and_does_not_hide_normalized_evidence(self) -> None:
        passing = self._test_result("TEST-PASS", "PASSED")
        passing["actual_output"] = [5, 2, 1]
        passing["expected_output"] = [5, 2, 1]
        with (
            patch(
                "backend.verification.pipeline.test_runner.run_tests",
                return_value=[passing],
            ),
            patch(
                "backend.verification.pipeline.static_analyzer.analyze_source",
                return_value=[],
            ),
            patch(
                "backend.verification.pipeline.security_analyzer.analyze_source",
                side_effect=self.no_findings_security,
            ),
            patch(
                "backend.verification.pipeline.assess_requirements",
                side_effect=RuntimeError("private /path/demo.py secret-value"),
            ),
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                [
                    {
                        "test_id": "TEST-PASS",
                        "requirement_id": "REQ-1",
                        "function": "sort_orders",
                        "args": [[2, 5, 1]],
                        "expected": [5, 2, 1],
                    },
                ],
                "RUN-FUSION-ERROR",
                self.config,
            )

        self.assertEqual(len(result["normalized_evidence"]), 1)
        self.assertEqual(
            result["normalized_evidence"][0]["relationship"],
            "SUPPORTS",
        )
        self.assertEqual(
            result["analyzer_summaries"]["evidence_fusion"]["status"],
            "FAILED",
        )
        self.assertEqual(
            result["analyzer_summaries"]["evidence_fusion"]["error_type"],
            "RuntimeError",
        )
        self.assertNotIn("secret-value", str(result["errors"]))
        report = json.loads(
            Path(result["json_report_path"]).read_text(encoding="utf-8"),
        )
        self.assertEqual(
            report["analyzer_statuses"]["evidence_fusion"]["status"],
            "FAILED",
        )
        self.assertEqual(
            report["analysis_summary"]["analysis_status"],
            "COMPLETED_WITH_ERRORS",
        )

    def test_security_timeout_is_visible_without_erasing_functional_support(self) -> None:
        passing = self._test_result("TEST-PASS", "PASSED")
        timeout_result = {
            "status": "TIMEOUT",
            "finding_status": "NOT_AVAILABLE",
            "source_tool": "Bandit",
            "source_tool_version": "test-version",
            "file": str(self.source),
            "findings": [],
            "error_message": "Bandit version check exceeded its timeout.",
            "warnings": [],
        }
        with (
            patch(
                "backend.verification.pipeline.test_runner.run_tests",
                return_value=[passing],
            ),
            patch(
                "backend.verification.pipeline.static_analyzer.analyze_source",
                return_value=[],
            ),
            patch(
                "backend.verification.pipeline.security_analyzer.analyze_source",
                return_value=timeout_result,
            ),
        ):
            result = run_pipeline(
                self.source,
                self.requirements,
                [
                    {
                        "test_id": "TEST-PASS",
                        "requirement_id": "REQ-1",
                        "function": "sort_orders",
                        "args": [[2, 5, 1]],
                        "expected": [5, 2, 1],
                    },
                ],
                "RUN-SECURITY-TIMEOUT",
                self.config,
            )

        self.assertEqual(
            result["analyzer_summaries"]["security"]["status"],
            "TIMEOUT",
        )
        self.assertEqual(
            result["analyzer_summaries"]["evidence_fusion"]["status"],
            "COMPLETED",
        )
        self.assertEqual(
            result["requirement_assessments"][0]["status"],
            "SATISFIED",
        )
        self.assertTrue(any("Bandit version check" in error for error in result["errors"]))
        report = json.loads(
            Path(result["json_report_path"]).read_text(encoding="utf-8"),
        )
        self.assertEqual(
            report["analysis_summary"]["analysis_status"],
            "COMPLETED_WITH_ERRORS",
        )
        self.assertIn(
            {"analyzer": "security", "status": "TIMEOUT"},
            report["unknown_or_incomplete_evidence"]["incomplete_analyzers"],
        )


class RequirementModelIntegrationTests(unittest.TestCase):
    def test_pipeline_normalizes_person1_extraction_result(self) -> None:
        extraction = extract_requirements("Validate the email address.")

        records = _requirement_records(extraction)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["requirement_id"], "REQ-001")
        self.assertEqual(records[0]["description"], "Validate the email address.")
        self.assertEqual(records[0]["index"], 1)
        self.assertFalse(records[0]["ambiguous"])


if __name__ == "__main__":
    unittest.main()
