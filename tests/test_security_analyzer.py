"""Tests for normalized Bandit security analysis results."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.verification.security_analyzer import analyze_source


class SecurityAnalyzerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.source_file = Path(self.temp_dir.name) / "sample.py"
        self.source_file.write_text(
            "import subprocess\n"
            "subprocess.Popen('echo unsafe', shell=True)\n",
            encoding="utf-8",
        )

    @staticmethod
    def completed(
        stdout: str = "",
        stderr: str = "",
        returncode: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=[],
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
        )

    def run_with_outputs(
        self,
        analysis: subprocess.CompletedProcess[str],
    ) -> dict[str, object]:
        responses = [
            self.completed(stdout="bandit 1.8.6\n"),
            analysis,
        ]
        with patch(
            "backend.verification.security_analyzer.subprocess.run",
            side_effect=responses,
        ) as run:
            result = analyze_source(self.source_file)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            run.call_args_list[0].args[0],
            [sys.executable, "-m", "bandit", "--version"],
        )
        self.assertEqual(
            run.call_args_list[1].args[0],
            [
                sys.executable,
                "-m",
                "bandit",
                "-f",
                "json",
                "-q",
                str(self.source_file.resolve()),
            ],
        )
        self.assertEqual(run.call_args_list[0].kwargs["timeout"], 30.0)
        self.assertEqual(run.call_args_list[1].kwargs["timeout"], 30.0)
        return result

    def test_normalizes_finding_and_preserves_no_requirement_mapping(self) -> None:
        payload = {
            "results": [
                {
                    "test_id": "B602",
                    "test_name": "subprocess_popen_with_shell_equals_true",
                    "issue_text": "subprocess call with shell=True identified",
                    "issue_severity": "HIGH",
                    "issue_confidence": "MEDIUM",
                    "filename": str(self.source_file),
                    "line_number": 2,
                    "line_range": [2],
                    "code": "2 subprocess.Popen('echo unsafe', shell=True)",
                }
            ],
            "errors": [],
        }

        result = self.run_with_outputs(
            self.completed(json.dumps(payload), returncode=1),
        )

        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(result["finding_status"], "FINDINGS_FOUND")
        self.assertEqual(result["source_tool"], "Bandit")
        self.assertEqual(result["source_tool_version"], "1.8.6")
        finding = result["findings"][0]
        self.assertEqual(finding["evidence_type"], "SECURITY")
        self.assertEqual(finding["source_tool_version"], "1.8.6")
        self.assertEqual(finding["test_id"], "B602")
        self.assertEqual(finding["rule_id"], "B602")
        self.assertEqual(finding["severity"], "HIGH")
        self.assertEqual(finding["confidence"], "MEDIUM")
        self.assertEqual(finding["line_start"], 2)
        self.assertEqual(finding["line_end"], 2)
        self.assertIn("shell=True", finding["code_snippet"])
        self.assertEqual(finding["relationship"], "OBSERVES")
        self.assertIsNone(finding["requirement_id"])

    def test_successful_empty_scan_is_explicitly_no_findings(self) -> None:
        result = self.run_with_outputs(
            self.completed(json.dumps({"results": [], "errors": []})),
        )

        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(result["finding_status"], "NO_FINDINGS")
        self.assertEqual(result["findings"], [])
        self.assertIsNone(result["error_message"])

    def test_analysis_timeout_is_distinct(self) -> None:
        with patch(
            "backend.verification.security_analyzer.subprocess.run",
            side_effect=[
                self.completed(stdout="bandit 1.8.6\n"),
                subprocess.TimeoutExpired(cmd="bandit", timeout=1),
            ],
        ):
            result = analyze_source(self.source_file, timeout=1)

        self.assertEqual(result["status"], "TIMEOUT")
        self.assertEqual(result["finding_status"], "NOT_AVAILABLE")
        self.assertIn("exceeded 1 seconds", result["error_message"])

    def test_missing_bandit_is_not_reported_as_no_findings(self) -> None:
        with patch(
            "backend.verification.security_analyzer.subprocess.run",
            side_effect=FileNotFoundError(),
        ):
            result = analyze_source(self.source_file)

        self.assertEqual(result["status"], "NOT_INSTALLED")
        self.assertEqual(result["finding_status"], "NOT_AVAILABLE")
        self.assertEqual(result["findings"], [])
        self.assertIn("Bandit is not installed", result["error_message"])

    def test_missing_bandit_module_from_python_has_clear_diagnostic(self) -> None:
        with patch(
            "backend.verification.security_analyzer.subprocess.run",
            return_value=self.completed(
                stderr="C:\\python\\python.exe: No module named bandit\n",
                returncode=1,
            ),
        ) as run:
            result = analyze_source(self.source_file)

        run.assert_called_once()
        self.assertEqual(result["status"], "NOT_INSTALLED")
        self.assertEqual(result["finding_status"], "NOT_AVAILABLE")
        self.assertIn("No module named bandit", result["error_message"])

    def test_bandit_execution_failure_is_reported(self) -> None:
        with patch(
            "backend.verification.security_analyzer.subprocess.run",
            side_effect=[
                self.completed(stdout="bandit 1.8.6\n"),
                OSError("permission denied"),
            ],
        ):
            result = analyze_source(self.source_file)

        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["finding_status"], "NOT_AVAILABLE")
        self.assertIn("Could not run Bandit: OSError: permission denied", result["error_message"])

    def test_failed_or_malformed_analyzer_output_is_not_silenced(self) -> None:
        result = self.run_with_outputs(
            self.completed(stdout="not json", stderr="bandit warning", returncode=2),
        )

        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["finding_status"], "NOT_AVAILABLE")
        self.assertIn("Could not parse Bandit output", result["error_message"])
        self.assertIn("bandit warning", result["warnings"])

    def test_missing_source_is_a_clean_analyzer_failure(self) -> None:
        missing = self.source_file.parent / "missing.py"

        with patch(
            "backend.verification.security_analyzer.subprocess.run",
        ) as run:
            result = analyze_source(missing)

        run.assert_not_called()
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["finding_status"], "NOT_AVAILABLE")
        self.assertIn("does not exist", result["error_message"])


if __name__ == "__main__":
    unittest.main()
