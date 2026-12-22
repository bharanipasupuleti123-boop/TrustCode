"""Unit tests for the subprocess-backed verification runner."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend.verification._test_worker import _BoundedTextCapture
from backend.verification.test_runner import (
    _bubblewrap_command,
    _terminate_process_tree,
    execution_sandbox_status,
    run_tests,
)


@unittest.skipUnless(
    execution_sandbox_status()["enabled"],
    "Linux Bubblewrap sandbox is unavailable",
)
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
            "import os, time; "
            "os.setsid(); "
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

    def test_worker_cannot_read_host_file_or_reach_host_network(self) -> None:
        import socket

        marker = Path(self.temp_dir.name) / "host-secret.txt"
        marker.write_text("secret", encoding="utf-8")
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        self.source_file.write_text(
            "import socket\n"
            "def target(secret_path, port):\n"
            "    try:\n"
            "        open(secret_path, encoding='utf-8').read()\n"
            "        can_read = True\n"
            "    except OSError:\n"
            "        can_read = False\n"
            "    try:\n"
            "        socket.create_connection(('127.0.0.1', port), timeout=0.2)\n"
            "        can_connect = True\n"
            "    except OSError:\n"
            "        can_connect = False\n"
            "    return [can_read, can_connect]\n",
            encoding="utf-8",
        )

        result = run_tests(
            self.source_file,
            [
                {
                    "test_id": "TEST-ISOLATION",
                    "function": "target",
                    "args": [str(marker), port],
                    "expected": [False, False],
                }
            ],
        )[0]

        self.assertEqual(result["status"], "PASSED", result)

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


class SandboxPolicyTests(unittest.TestCase):
    def test_worker_output_capture_is_bounded(self) -> None:
        capture = _BoundedTextCapture(limit=5)

        self.assertEqual(capture.write("abcdefgh"), 8)
        self.assertEqual(capture.getvalue(), "abcde\n[output truncated]")

    def test_legacy_opt_in_cannot_bypass_missing_os_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "submitted.py"
            marker = Path(temp_dir) / "executed.txt"
            source.write_text(
                f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
                "def target():\n"
                "    return True\n",
                encoding="utf-8",
            )
            with (
                patch.dict(os.environ, {"TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION": "1"}),
                patch("backend.verification.test_runner.shutil.which", return_value=None),
            ):
                result = run_tests(
                    source,
                    [{"test_id": "TEST-FAIL-CLOSED", "function": "target", "args": [], "expected": True}],
                )[0]

        self.assertEqual(result["status"], "NOT_RUN")
        self.assertEqual(result["verification_status"], "NOT_EXECUTED")
        self.assertIn("Execution disabled", result["error_message"])
        self.assertFalse(marker.exists())

    def test_results_expose_canonical_status_and_captured_streams(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "submitted.py"
            source.write_text("def target():\n    return 1\n", encoding="utf-8")
            with (
                patch(
                    "backend.verification.test_runner.execution_sandbox_status",
                    return_value={"enabled": True, "reason": None},
                ),
                patch(
                    "backend.verification.test_runner._run_worker",
                    return_value=("PASSED", 1, None, 0.01, "worker stdout", "worker stderr"),
                ),
            ):
                result = run_tests(
                    source,
                    [
                        {
                            "test_id": "TEST-STREAMS",
                            "requirement_id": "REQ-1",
                            "function": "target",
                            "args": [],
                            "expected": 1,
                        }
                    ],
                )[0]

        self.assertEqual(result["status"], "PASSED")
        self.assertEqual(result["verification_status"], "PASS")
        self.assertEqual(result["stdout"], "worker stdout")
        self.assertEqual(result["stderr"], "worker stderr")

    def test_canonical_statuses_cover_fail_error_and_not_executed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "submitted.py"
            source.write_text("def target():\n    return 1\n", encoding="utf-8")
            with (
                patch(
                    "backend.verification.test_runner.execution_sandbox_status",
                    return_value={"enabled": True, "reason": None},
                ),
                patch(
                    "backend.verification.test_runner._run_worker",
                    side_effect=[
                        ("PASSED", 1, None, 0.01, "", ""),
                        ("PASSED", 2, None, 0.01, "", ""),
                        ("ERROR", None, "worker error", 0.01, "", ""),
                        ("NOT_RUN", None, "not executed", 0.0, "", ""),
                    ],
                ),
            ):
                results = run_tests(
                    source,
                    [
                        {
                            "test_id": f"TEST-{index}",
                            "function": "target",
                            "args": [],
                            "expected": 1,
                        }
                        for index in range(1, 5)
                    ],
                )

        self.assertEqual(
            [result["verification_status"] for result in results],
            ["PASS", "FAIL", "ERROR", "NOT_EXECUTED"],
        )

    def test_verification_execution_has_a_total_budget(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "submitted.py"
            source.write_text("def target():\n    return True\n", encoding="utf-8")
            with (
                patch(
                    "backend.verification.test_runner.execution_sandbox_status",
                    return_value={
                        "enabled": True,
                        "operational": True,
                        "isolation": "bubblewrap",
                        "reason": None,
                    },
                ),
                patch(
                    "backend.verification.test_runner._MAX_VERIFICATION_EXECUTION_SECONDS",
                    0.0,
                ),
                patch("backend.verification.test_runner._run_worker") as run_worker,
            ):
                result = run_tests(
                    source,
                    [{"test_id": "TEST-BUDGET", "function": "target", "args": [], "expected": True}],
                )[0]

        self.assertEqual(result["status"], "NOT_RUN")
        self.assertIn("execution budget", result["error_message"])
        run_worker.assert_not_called()

    def test_sandbox_probe_failure_keeps_execution_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source_file = Path(temp_dir) / "probe-target.py"
            marker = Path(temp_dir) / "executed"
            source_file.write_text(
                f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
                "def target():\n"
                "    return True\n",
                encoding="utf-8",
            )
            with (
                patch(
                    "backend.verification.test_runner._sandbox_runtime",
                    return_value=("bwrap", "/usr/bin/python3", ""),
                ),
                patch(
                    "backend.verification.test_runner._probe_sandbox",
                    return_value=False,
                ),
                patch("backend.verification.test_runner._run_worker") as run_worker,
            ):
                status = execution_sandbox_status()
                result = run_tests(
                    source_file,
                    [
                        {
                            "test_id": "TEST-PROBE-FAIL",
                            "function": "target",
                            "args": [],
                            "expected": True,
                        }
                    ],
                )[0]
                run_worker.assert_not_called()
            self.assertFalse(marker.exists())

        self.assertFalse(status["enabled"])
        self.assertFalse(status["operational"])
        self.assertEqual(result["status"], "NOT_RUN")
        self.assertEqual(
            status["reason"],
            "Isolated code execution is unavailable on this service; "
            "submitted tests will be marked NOT_RUN.",
        )

    def test_function_outputs_are_bounded_per_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "submitted.py"
            source.write_text("def target():\n    return 'unused'\n", encoding="utf-8")
            with (
                patch(
                    "backend.verification.test_runner.execution_sandbox_status",
                    return_value={"enabled": True, "reason": None},
                ),
                patch(
                    "backend.verification.test_runner._MAX_VERIFICATION_OUTPUT_BYTES",
                    5,
                ),
                patch(
                    "backend.verification.test_runner._run_worker",
                    return_value=("PASSED", "too large", None, 0.01),
                ) as run_worker,
            ):
                results = run_tests(
                    source,
                    [
                        {
                            "test_id": "TEST-OUTPUT-1",
                            "function": "target",
                            "args": [],
                            "expected": "too large",
                        },
                        {
                            "test_id": "TEST-OUTPUT-2",
                            "function": "target",
                            "args": [],
                            "expected": "too large",
                        },
                    ],
                )

        self.assertEqual(results[0]["status"], "ERROR")
        self.assertIn("output budget", results[0]["error_message"])
        self.assertEqual(results[1]["status"], "NOT_RUN")
        self.assertIsNone(results[0]["actual_output"])
        run_worker.assert_called_once()

    def test_sandbox_command_isolates_network_process_and_filesystem_namespaces(self) -> None:
        work_dir = Path("/tmp/trustcode-test-case")
        command = _bubblewrap_command(
            "bwrap",
            "/usr/bin/python3",
            Path("/repo/_test_worker.py"),
            work_dir / "submission.py",
            work_dir / "worker-result.json",
            "target",
            1.0,
        )

        self.assertIn("--unshare-user", command)
        self.assertIn("--unshare-net", command)
        self.assertIn("--unshare-pid", command)
        self.assertIn("--disable-userns", command)
        self.assertIn("--as-pid-1", command)
        self.assertIn("ALL", command)
        self.assertIn("--die-with-parent", command)
        self.assertIn("--new-session", command)
        self.assertIn("--clearenv", command)
        self.assertIn("--ro-bind", command)
        self.assertIn("--bind", command)
        self.assertNotIn(str(work_dir), command)
        self.assertNotIn("shell=True", command)


class TestWindowsProcessCleanupPath(unittest.TestCase):
    def test_taskkill_uses_the_system_executable_path(self) -> None:
        process = Mock()
        process.pid = 123
        process.poll.side_effect = [None, 0]
        run_taskkill = Mock(return_value=Mock(returncode=0))

        with (
            patch("backend.verification.test_runner.os.name", "nt"),
            patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}),
            patch(
                "backend.verification.test_runner.subprocess.run",
                run_taskkill,
            ),
        ):
            errors = _terminate_process_tree(process, None)

        self.assertEqual(errors, [])
        self.assertEqual(
            run_taskkill.call_args.args[0][0],
            r"C:\Windows\System32\taskkill.exe",
        )


if __name__ == "__main__":
    unittest.main()
