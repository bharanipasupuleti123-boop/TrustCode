"""Unit tests for the subprocess-backed verification runner."""

from __future__ import annotations

import os
import sys
import tempfile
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

        self.assertEqual(result["status"], "PASSED", result)
        self.assertEqual(result["actual_output"], 4)
        self.assertEqual(result["requirement_id"], "REQ-001")
        self.assertEqual(result["function"], "target")
        self.assertEqual(result["error_message"], None)
        self.assertGreaterEqual(result["execution_duration_seconds"], 0)
        self.assertTrue(result["run_id"])
        self.assertEqual(result["source_file"], str(self.source_file.resolve()))

    def test_execution_is_disabled_without_explicit_opt_in(self) -> None:
        marker = Path(self.temp_dir.name) / "executed.txt"
        self.source_file.write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
            "def target():\n"
            "    return True\n",
            encoding="utf-8",
        )
        with patch.dict(os.environ):
            os.environ.pop("TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION", None)
            result = run_tests(
                self.source_file,
                [
                    {
                        "test_id": "TEST-UNSANDBOXED-DISABLED",
                        "function": "target",
                        "args": [],
                        "expected": True,
                    }
                ],
            )[0]

        self.assertEqual(result["status"], "NOT_RUN", result)
        self.assertIn("no OS-level sandbox is configured", result["error_message"])
        self.assertFalse(marker.exists())

    def test_submitted_code_runs_in_a_separate_process(self) -> None:
        self.source_file.write_text(
            "import os\n"
            "def target(parent_pid):\n"
            "    return os.getpid() != parent_pid\n",
            encoding="utf-8",
        )
        result = run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-WORKER-PROCESS",
                    "function": "target",
                    "args": [os.getpid()],
                    "expected": True,
                }
            ],
        )[0]

        self.assertEqual(result["status"], "PASSED", result)

    def test_worker_does_not_inherit_parent_secrets(self) -> None:
        self.source_file.write_text(
            "import os\n"
            "def target():\n"
            "    return os.environ.get('TRUSTCODE_TEST_SECRET')\n",
            encoding="utf-8",
        )
        with patch.dict(os.environ, {"TRUSTCODE_TEST_SECRET": "not-for-worker"}):
            result = run_tests(
                self.source_file,
                [
                    {
                        "test_id": "TEST-WORKER-ENV",
                        "function": "target",
                        "args": [],
                        "expected": None,
                    }
                ],
            )[0]

        self.assertEqual(result["status"], "PASSED", result)

    def test_worker_copies_source_to_fixed_workspace_filename(self) -> None:
        self.source_file.write_text(
            "from pathlib import Path\n"
            "def target():\n"
            "    return Path(__file__).name\n",
            encoding="utf-8",
        )
        result = run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-WORKER-FILENAME",
                    "function": "target",
                    "args": [],
                    "expected": "submission.py",
                }
            ],
        )[0]

        self.assertEqual(result["status"], "PASSED", result)

    def test_worker_resource_limits_reject_excessive_memory_allocation(self) -> None:
        self.source_file.write_text(
            "def target():\n"
            "    return bytearray(768 * 1024 * 1024)\n",
            encoding="utf-8",
        )
        result = run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-MEMORY-LIMIT",
                    "function": "target",
                    "args": [],
                    "expected": None,
                }
            ],
            timeout=3,
        )[0]

        self.assertEqual(result["status"], "ERROR", result)
        self.assertIsNone(result["actual_output"])

    @unittest.skipUnless(os.name == "nt", "Windows Job Object process limit")
    def test_worker_cannot_spawn_child_processes(self) -> None:
        self.source_file.write_text(
            "import subprocess, sys\n"
            "def target():\n"
            "    try:\n"
            "        subprocess.Popen([sys.executable, '-c', 'pass'])\n"
            "    except OSError:\n"
            "        return True\n"
            "    return False\n",
            encoding="utf-8",
        )
        result = run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-CHILD-BLOCKED",
                    "function": "target",
                    "args": [],
                    "expected": True,
                }
            ],
        )[0]

        self.assertEqual(result["status"], "PASSED", result)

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
                    "sub_requirement_id": "descending",
                }
            ],
            run_id="RUN-EXPLICIT",
        )[0]

        self.assertEqual(result["run_id"], "RUN-EXPLICIT")
        self.assertTrue(result["expected_behavior_valid"])
        self.assertEqual(result["sub_requirement_id"], "descending")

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

    def test_timeout_terminates_descendants_and_cleans_temporary_directory(self) -> None:
        marker = Path(self.temp_dir.name) / "child-survived"
        child_script = (
            "import time; "
            "time.sleep(1.2); "
            f"open({str(marker)!r}, 'w', encoding='utf-8').write('survived')"
        )
        self.source_file.write_text(
            "import subprocess, sys\n"
            "try:\n"
            f"    subprocess.Popen([sys.executable, '-c', {child_script!r}])\n"
            "except OSError:\n"
            "    pass\n"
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
                timeout=0.5,
            )[0]

        self.assertEqual(result["status"], "TIMEOUT")
        self.assertNotIn("cleanup was incomplete", result["error_message"])
        self.assertTrue(all(not workspace.exists() for workspace in workspaces))
        time.sleep(1.4)
        self.assertFalse(marker.exists())

    def test_completed_run_terminates_descendants(self) -> None:
        marker = Path(self.temp_dir.name) / "child-survived"
        child_script = (
            "import time; "
            "time.sleep(1.2); "
            f"open({str(marker)!r}, 'w', encoding='utf-8').write('survived')"
        )
        self.source_file.write_text(
            "import subprocess, sys\n"
            "try:\n"
            f"    subprocess.Popen([sys.executable, '-c', {child_script!r}])\n"
            "except OSError:\n"
            "    pass\n"
            "def target():\n"
            "    return 7\n",
            encoding="utf-8",
        )

        result = run_tests(
            self.source_file,
            [{"test_id": "TEST-CHILD-NORMAL", "function": "target", "args": [], "expected": 7}],
        )[0]

        self.assertEqual(result["status"], "PASSED", result)
        time.sleep(1.4)
        self.assertFalse(marker.exists())

    def test_timeout_status_is_preserved_when_temp_cleanup_fails(self) -> None:
        self.source_file.write_text(
            "def target():\n"
            "    while True:\n"
            "        pass\n",
            encoding="utf-8",
        )
        real_temp_directory = tempfile.TemporaryDirectory
        workspaces: list[tempfile.TemporaryDirectory] = []

        def capture_workspace(*args: object, **kwargs: object) -> tempfile.TemporaryDirectory:
            workspace = real_temp_directory(*args, **kwargs)
            workspaces.append(workspace)
            return workspace

        def fail_cleanup(*args: object, **kwargs: object) -> bool:
            raise PermissionError("cleanup blocked for test")

        with (
            patch(
                "backend.verification.test_runner.tempfile.TemporaryDirectory",
                side_effect=capture_workspace,
            ),
            patch.object(real_temp_directory, "__exit__", fail_cleanup),
        ):
            result = run_tests(
                self.source_file,
                [{"test_id": "TEST-CLEANUP", "function": "target", "args": [], "expected": None}],
                timeout=0.3,
            )[0]

        self.assertEqual(result["status"], "TIMEOUT")
        self.assertIn("cleanup blocked for test", result["error_message"])
        self.assertIn("cleanup was incomplete", result["error_message"])
        for workspace in workspaces:
            workspace.cleanup()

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