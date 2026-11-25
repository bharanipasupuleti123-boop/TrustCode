"""Unit tests for the subprocess-backed verification runner."""

from __future__ import annotations

import tempfile
import shutil
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.verification.test_runner import run_tests


class TestRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.source_file = Path(self.temp_dir.name) / "submitted.py"

    def run_case(
        self,
        source: str,
        *,
        expected: object,
        timeout: float = 3.0,
    ) -> dict[str, object]:
        self.source_file.write_text(source, encoding="utf-8")
        return run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-001",
                    "requirement_id": "REQ-001",
                    "function": "target",
                    "args": [2],
                    "expected": expected,
                }
            ],
            timeout=timeout,
        )[0]

    def test_successful_case_passes(self) -> None:
        result = self.run_case("def target(value):\n    return value * 2\n", expected=4)

        self.assertEqual(result["status"], "PASSED")
        self.assertEqual(result["actual_output"], 4)
        self.assertEqual(result["requirement_id"], "REQ-001")
        self.assertEqual(result["error_message"], None)
        self.assertGreaterEqual(result["execution_duration_seconds"], 0)
        self.assertTrue(result["run_id"])
        self.assertEqual(result["source_file"], str(self.source_file.resolve()))

    def test_explicit_run_id_and_expected_behavior_validity_are_preserved(self) -> None:
        self.source_file.write_text("def target(value):\n    return value * 2\n", encoding="utf-8")
        result = run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-VALIDATED",
                    "requirement_id": "REQ-1",
                    "function": "target",
                    "args": [2],
                    "expected": 4,
                    "expected_behavior_valid": True,
                }
            ],
            run_id="RUN-EXPLICIT",
        )[0]

        self.assertEqual(result["run_id"], "RUN-EXPLICIT")
        self.assertTrue(result["expected_behavior_valid"])

    def test_invalid_expected_behavior_flag_is_an_input_error(self) -> None:
        self.source_file.write_text("def target():\n    return 1\n", encoding="utf-8")
        result = run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-INVALID-VALIDITY",
                    "function": "target",
                    "args": [],
                    "expected": 1,
                    "expected_behavior_valid": "yes",
                }
            ],
        )[0]

        self.assertEqual(result["status"], "ERROR")
        self.assertIn("must be a boolean", result["error_message"])

    def test_different_output_fails_assertion(self) -> None:
        result = self.run_case("def target(value):\n    return value + 1\n", expected=4)

        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["actual_output"], 3)

    def test_missing_function_is_error(self) -> None:
        result = self.run_case("def another(value):\n    return value\n", expected=2)

        self.assertEqual(result["status"], "ERROR")
        self.assertIn("not found", str(result["error_message"]))
        self.assertIsNone(result["actual_output"])

    def test_runtime_exception_is_error(self) -> None:
        result = self.run_case(
            "def target(value):\n    raise RuntimeError('broken')\n",
            expected=2,
        )

        self.assertEqual(result["status"], "ERROR")
        self.assertIn("RuntimeError: broken", str(result["error_message"]))

    def test_exceeding_timeout_is_not_a_failed_assertion(self) -> None:
        result = self.run_case(
            "def target(value):\n    while True:\n        pass\n",
            expected=2,
            timeout=0.3,
        )

        self.assertEqual(result["status"], "TIMEOUT")
        self.assertIsNone(result["actual_output"])
        self.assertIn("timeout", str(result["error_message"]))

    def test_timeout_remains_timeout_when_descendant_holds_temp_directory(self) -> None:
        self.source_file.write_text(
            "import subprocess, sys\n"
            "from pathlib import Path\n"
            "subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(3)'])\n"
            "Path('child_started').write_text('yes')\n"
            "def target():\n"
            "    while True:\n"
            "        pass\n",
            encoding="utf-8",
        )
        real_temp_directory = tempfile.TemporaryDirectory
        workspaces: list[Path] = []

        def capture_workspace(*args: object, **kwargs: object) -> tempfile.TemporaryDirectory:
            workspace = real_temp_directory(*args, **kwargs)
            workspaces.append(Path(workspace.name))
            return workspace

        with patch(
            "backend.verification.test_runner.tempfile.TemporaryDirectory",
            side_effect=capture_workspace,
        ):
            result = run_tests(
                self.source_file,
                [{"test_id": "TEST-CHILD", "function": "target", "args": [], "expected": None}],
                timeout=1.5,
            )[0]

        self.assertEqual(result["status"], "TIMEOUT")
        self.assertIn("cleanup was incomplete", result["error_message"])
        time.sleep(3.1)
        for workspace in workspaces:
            if workspace.exists():
                shutil.rmtree(workspace)

    def test_missing_requirement_id_is_not_invented(self) -> None:
        self.source_file.write_text("def target():\n    return 1\n", encoding="utf-8")
        result = run_tests(
            self.source_file,
            [{"test_id": "TEST-002", "function": "target", "args": [], "expected": 1}],
        )[0]

        self.assertEqual(result["status"], "PASSED")
        self.assertIsNone(result["requirement_id"])

    def test_missing_source_is_reported_as_error(self) -> None:
        result = run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-003",
                    "requirement_id": "REQ-003",
                    "function": "target",
                    "args": [],
                    "expected": None,
                }
            ],
        )[0]

        self.assertEqual(result["status"], "ERROR")
        self.assertIn("does not exist", str(result["error_message"]))

    def test_non_json_return_value_is_error(self) -> None:
        result = self.run_case(
            "def target(value):\n    return object()\n",
            expected=None,
        )

        self.assertEqual(result["status"], "ERROR")
        self.assertIn("non-JSON-serializable", str(result["error_message"]))


if __name__ == "__main__":
    unittest.main()