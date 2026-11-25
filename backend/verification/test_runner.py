"""Run structured tests against submitted Python source in disposable workers.

The worker process keeps submitted code out of the application process, runs
from a temporary directory, and is terminated after ``timeout`` seconds.
This is process isolation, not a security sandbox: submitted code may still
access host resources, spawn descendants, or exploit the operating system.
Production deployments should provide a worker/isolation adapter backed by
OS-level restrictions or a container runtime.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


_VALID_STATUSES = {"PASSED", "FAILED", "ERROR", "TIMEOUT", "NOT_RUN"}


@dataclass(frozen=True)
class TestResult:
    """Outcome and provenance for one submitted test case."""

    test_id: str | None
    requirement_id: str | None
    status: str
    expected_output: Any
    actual_output: Any
    error_message: str | None
    execution_duration_seconds: float
    source_file: str
    run_id: str
    expected_behavior_valid: bool | None

    def to_dict(self) -> dict[str, Any]:
        """Return the result as a plain Python dictionary."""
        return asdict(self)


def _result(
    *,
    test_id: str | None,
    requirement_id: str | None,
    status: str,
    expected_output: Any,
    source_file: str,
    run_id: str,
    actual_output: Any = None,
    error_message: str | None = None,
    duration: float = 0.0,
    expected_behavior_valid: bool | None = None,
) -> dict[str, Any]:
    if status not in _VALID_STATUSES:
        raise ValueError(f"Unsupported test status: {status}")
    return TestResult(
        test_id=test_id,
        requirement_id=requirement_id,
        status=status,
        expected_output=expected_output,
        actual_output=actual_output,
        error_message=error_message,
        execution_duration_seconds=duration,
        source_file=source_file,
        run_id=run_id,
        expected_behavior_valid=expected_behavior_valid,
    ).to_dict()


def _validate_case(case: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(case, Mapping):
        return None, "Each test case must be a mapping."

    test_id = case.get("test_id")
    if not isinstance(test_id, str) or not test_id.strip():
        return None, "test_id must be a non-empty string."

    requirement_id = case.get("requirement_id")
    if requirement_id is not None and (
        not isinstance(requirement_id, str) or not requirement_id.strip()
    ):
        return None, "requirement_id must be a non-empty string when supplied."

    function = case.get("function")
    if not isinstance(function, str) or not function.strip():
        return None, "function must be a non-empty string."

    args = case.get("args")
    if not isinstance(args, list):
        return None, "args must be a list."
    if "expected" not in case:
        return None, "expected is required."
    expected_behavior_valid = case.get("expected_behavior_valid")
    if expected_behavior_valid is not None and not isinstance(
        expected_behavior_valid,
        bool,
    ):
        return None, "expected_behavior_valid must be a boolean when supplied."

    try:
        encoded = json.dumps(
            {"args": args, "expected": case["expected"]},
            allow_nan=False,
        )
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        return None, f"Test inputs must be JSON-serializable: {exc}"

    return {
        "test_id": test_id,
        "requirement_id": requirement_id,
        "function": function,
        "args_json": encoded,
        "expected": case["expected"],
        "expected_behavior_valid": expected_behavior_valid,
    }, None


def _run_worker(
    source_file: Path,
    function: str,
    args_json: str,
    timeout: float,
) -> tuple[str, Any, str | None, float]:
    """Return worker outcome, actual JSON value, error text, and elapsed time."""
    worker_script = Path(__file__).with_name("_test_worker.py").resolve()
    started_at = time.monotonic()
    timed_out = False

    try:
        with tempfile.TemporaryDirectory(prefix="trustcode-test-") as work_dir:
            isolated_source = Path(work_dir) / source_file.name
            result_file = Path(work_dir) / "worker-result.json"
            shutil.copyfile(source_file, isolated_source)

            try:
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        str(worker_script),
                        str(isolated_source),
                        function,
                        str(result_file),
                    ],
                    cwd=work_dir,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as exc:
                return "ERROR", None, f"Could not start worker: {exc}", 0.0

            try:
                process.communicate(
                    input=args_json.encode("utf-8"),
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                timed_out = True
                process.kill()
                process.communicate()
                return (
                    "TIMEOUT",
                    None,
                    f"Execution exceeded the {timeout:g} second timeout.",
                    time.monotonic() - started_at,
                )
            except OSError as exc:
                process.wait()
                return (
                    "ERROR",
                    None,
                    f"Could not communicate with worker: {exc}",
                    time.monotonic() - started_at,
                )

            duration = time.monotonic() - started_at
            if not result_file.is_file():
                return (
                    "ERROR",
                    None,
                    f"Worker exited without a result (exit code {process.returncode}).",
                    duration,
                )

            try:
                worker_result = json.loads(result_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                return (
                    "ERROR",
                    None,
                    f"Could not read worker result: {exc}",
                    duration,
                )

            if not isinstance(worker_result, dict):
                return (
                    "ERROR",
                    None,
                    "Worker result must be a JSON object.",
                    duration,
                )
            outcome = worker_result.get("outcome")
            if outcome == "ok":
                return "PASSED", worker_result.get("actual"), None, duration
            if outcome == "missing_function":
                return (
                    "ERROR",
                    None,
                    worker_result.get("error_message", "Function was not found."),
                    duration,
                )
            return (
                "ERROR",
                None,
                worker_result.get("error_message", "Submitted code raised an error."),
                duration,
            )
    except OSError as exc:
        if timed_out:
            return (
                "TIMEOUT",
                None,
                "Execution exceeded its timeout; temporary workspace cleanup "
                f"was incomplete: {exc}",
                time.monotonic() - started_at,
            )
        return "ERROR", None, f"Could not prepare worker directory: {exc}", 0.0


def run_tests(
    source_file: str | Path,
    test_cases: Sequence[Mapping[str, Any]],
    timeout: float = 5.0,
    *,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    """Run each structured case in its own timed worker process.

    Each case uses ``test_id``, ``function``, ``args`` (a positional-argument
    list), and ``expected``. ``requirement_id`` is optional and is never
    synthesized. Cases are returned in input order as dictionaries containing
    status, expected/actual output, error, duration, source path, and run ID.

    Invalid runner-level arguments raise ``TypeError`` or ``ValueError``.
    Invalid individual cases and source/runtime problems instead produce an
    ``ERROR`` result, preserving one result per input case.
    """
    if isinstance(test_cases, (str, bytes)) or not isinstance(test_cases, Sequence):
        raise TypeError("test_cases must be a sequence of structured test cases.")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise TypeError("timeout must be a positive finite number of seconds.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive finite number of seconds.")
    try:
        source_path = Path(source_file).expanduser().resolve()
    except (TypeError, ValueError) as exc:
        raise TypeError("source_file must be a filesystem path.") from exc

    source_display = str(source_path)
    if run_id is not None and (not isinstance(run_id, str) or not run_id.strip()):
        raise ValueError("run_id must be a non-empty string when supplied.")
    run_id = run_id.strip() if run_id is not None else str(uuid.uuid4())
    results: list[dict[str, Any]] = []

    for case in test_cases:
        valid_case, validation_error = _validate_case(case)
        test_id = case.get("test_id") if isinstance(case, Mapping) else None
        if not isinstance(test_id, str) or not test_id.strip():
            test_id = None
        requirement_id = (
            case.get("requirement_id") if isinstance(case, Mapping) else None
        )
        if not isinstance(requirement_id, str) or not requirement_id.strip():
            requirement_id = None
        expected = case.get("expected") if isinstance(case, Mapping) else None

        if validation_error is not None:
            results.append(
                _result(
                    test_id=test_id,
                    requirement_id=requirement_id,
                    status="ERROR",
                    expected_output=expected,
                    error_message=validation_error,
                    source_file=source_display,
                    run_id=run_id,
                    expected_behavior_valid=(
                        case.get("expected_behavior_valid")
                        if isinstance(case, Mapping)
                        and isinstance(case.get("expected_behavior_valid"), bool)
                        else None
                    ),
                )
            )
            continue

        if not source_path.is_file():
            results.append(
                _result(
                    test_id=valid_case["test_id"],
                    requirement_id=valid_case["requirement_id"],
                    status="ERROR",
                    expected_output=valid_case["expected"],
                    error_message=f"Source file does not exist: {source_display}",
                    source_file=source_display,
                    run_id=run_id,
                    expected_behavior_valid=valid_case["expected_behavior_valid"],
                )
            )
            continue

        status, actual, error, duration = _run_worker(
            source_path,
            valid_case["function"],
            valid_case["args_json"],
            float(timeout),
        )
        if status == "PASSED" and actual != valid_case["expected"]:
            status = "FAILED"
        results.append(
            _result(
                test_id=valid_case["test_id"],
                requirement_id=valid_case["requirement_id"],
                status=status,
                expected_output=valid_case["expected"],
                actual_output=actual if status in {"PASSED", "FAILED"} else None,
                error_message=error,
                source_file=source_display,
                run_id=run_id,
                duration=duration,
                expected_behavior_valid=valid_case["expected_behavior_valid"],
            )
        )

    return results