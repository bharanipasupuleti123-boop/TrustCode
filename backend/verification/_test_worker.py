"""Internal subprocess entry point for :mod:`test_runner`."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any


def _write_result(path: Path, result: dict[str, Any]) -> None:
    path.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")


def main() -> int:
    source_file = Path(sys.argv[1])
    function_name = sys.argv[2]
    result_file = Path(sys.argv[3])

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
                    "error_message": f"{type(exc).__name__}: {exc}",
                },
            )
        except OSError:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
