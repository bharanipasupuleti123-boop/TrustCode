"""Internal subprocess entry point for :mod:`test_runner`."""

from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
from pathlib import Path
from typing import Any


_MAX_FUNCTION_RESULT_BYTES = 128_000
_MAX_ERROR_MESSAGE_CHARS = 4_096


def _write_result(path: Path, result: dict[str, Any]) -> None:
    path.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")


def _apply_resource_limits(timeout: float) -> None:
    """Apply irreversible per-process limits on POSIX before importing code."""
    if os.name == "nt":
        return

    import resource

    limits = (
        ("RLIMIT_CPU", max(1, math.ceil(timeout) + 1)),
        ("RLIMIT_AS", 512 * 1024 * 1024),
        ("RLIMIT_FSIZE", 256 * 1024),
        ("RLIMIT_NOFILE", 64),
        ("RLIMIT_NPROC", 16),
        ("RLIMIT_CORE", 0),
    )
    for name, requested_limit in limits:
        resource_id = getattr(resource, name, None)
        if resource_id is None:
            continue
        _, hard_limit = resource.getrlimit(resource_id)
        limit = (
            requested_limit
            if hard_limit == resource.RLIM_INFINITY
            else min(requested_limit, hard_limit)
        )
        resource.setrlimit(resource_id, (limit, limit))


def main() -> int:
    source_file = Path(sys.argv[1])
    function_name = sys.argv[2]
    result_file = Path(sys.argv[3])

    try:
        timeout = float(sys.argv[4])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Worker timeout must be a positive finite number.")
        _apply_resource_limits(timeout)
    except (ImportError, OSError, ValueError) as exc:
        _write_result(
            result_file,
            {
                "outcome": "security_setup_error",
                "error_message": (
                    "Could not apply worker resource limits; "
                    "submitted code was not executed: "
                    f"{type(exc).__name__}"
                ),
            },
        )
        return 0

    try:
        args = json.load(sys.stdin)["args"]
        spec = importlib.util.spec_from_file_location(
            "trustcode_submitted_source",
            source_file,
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not load submitted source: {source_file.name}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        function = getattr(module, function_name, None)
        if not callable(function):
            _write_result(
                result_file,
                {
                    "outcome": "missing_function",
                    "error_message": f"Function {function_name!r} was not found.",
                },
            )
            return 0

        actual = function(*args)
        try:
            encoded_actual = json.dumps(actual, allow_nan=False)
        except (TypeError, ValueError, OverflowError, RecursionError) as exc:
            _write_result(
                result_file,
                {
                    "outcome": "error",
                    "error_message": (
                        "Function returned a non-JSON-serializable value: "
                        f"{type(exc).__name__}: {exc}"
                    )[:_MAX_ERROR_MESSAGE_CHARS],
                },
            )
            return 0

        if len(encoded_actual.encode("utf-8")) > _MAX_FUNCTION_RESULT_BYTES:
            _write_result(
                result_file,
                {
                    "outcome": "error",
                    "error_message": (
                        "Function output exceeds the 128000-byte per-test limit."
                    ),
                },
            )
            return 0

        _write_result(
            result_file,
            {"outcome": "ok", "actual": json.loads(encoded_actual)},
        )
    except BaseException as exc:
        try:
            _write_result(
                result_file,
                {
                    "outcome": "error",
                    "error_message": (
                        f"{type(exc).__name__}: {exc}"
                    )[:_MAX_ERROR_MESSAGE_CHARS],
                },
            )
        except OSError:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
