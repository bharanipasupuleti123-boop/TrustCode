"""Bandit-backed security analysis for submitted Python source files.

The public :func:`analyze_source` function returns a dictionary with overall
analysis status and a list of findings. Each finding uses the shared evidence
keys used by ``static_analyzer`` plus Bandit ``test_id``, ``confidence``, and
``code_snippet``. Findings are observations, never automatic requirement
failures; requirement mappings are left null.

Bandit parses and analyzes source but is a static analyzer, not a proof of
security. Tool output and snippets may contain submitted source text.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


_SOURCE_TOOL = "Bandit"
_UNKNOWN_VERSION = "unknown"
_EXIT_CODE_FINDINGS = 1


def _result(
    *,
    status: str,
    finding_status: str,
    file: str,
    source_tool_version: str,
    findings: list[dict[str, Any]] | None = None,
    error_message: str | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "finding_status": finding_status,
        "source_tool": _SOURCE_TOOL,
        "source_tool_version": source_tool_version,
        "file": file,
        "findings": findings or [],
        "error_message": error_message,
        "warnings": warnings or [],
    }


def _version_from_output(output: str) -> str:
    match = re.search(r"\bBandit\s+([^\s,]+)", output, flags=re.IGNORECASE)
    return match.group(1) if match else _UNKNOWN_VERSION


def _finding_from_bandit(
    item: Any,
    source_file: str,
    version: str,
) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError("Each Bandit result must be a JSON object.")

    test_id = item.get("test_id")
    test_name = item.get("test_name")
    if not isinstance(test_id, str) or not test_id:
        raise ValueError("Bandit result is missing a valid test_id.")
    if not isinstance(test_name, str) or not test_name:
        test_name = test_id

    line = item.get("line_number")
    if isinstance(line, bool) or not isinstance(line, int) or line < 1:
        line = None
    line_range = item.get("line_range")
    line_end = line
    if isinstance(line_range, list):
        valid_lines = [
            value
            for value in line_range
            if isinstance(value, int) and not isinstance(value, bool) and value >= 1
        ]
        if valid_lines:
            line_end = max(valid_lines)

    snippet = item.get("code")
    if not isinstance(snippet, str):
        snippet = None

    severity = item.get("issue_severity")
    confidence = item.get("issue_confidence")
    filename = item.get("filename")
    return {
        "evidence_type": "SECURITY",
        "source_tool": _SOURCE_TOOL,
        "source_tool_version": version,
        "test_id": test_id,
        "rule_id": test_id,
        "finding": item.get("issue_text", f"Bandit finding: {test_name}"),
        "file": filename if isinstance(filename, str) and filename else source_file,
        "line_start": line,
        "line_end": line_end,
        "severity": severity.upper() if isinstance(severity, str) else "UNKNOWN",
        "confidence": confidence.upper() if isinstance(confidence, str) else "UNKNOWN",
        "code_snippet": snippet,
        "relationship": "OBSERVES",
        "requirement_id": None,
    }


def analyze_source(
    source_file: str | Path,
    timeout: float = 30.0,
    bandit_executable: str | Path | None = None,
) -> dict[str, Any]:
    """Run Bandit on a source file and return normalized security evidence.

    ``status`` is one of ``COMPLETED``, ``FAILED``, ``TIMEOUT``, or
    ``NOT_INSTALLED``. ``finding_status`` is ``FINDINGS_FOUND``,
    ``NO_FINDINGS``, or ``NOT_AVAILABLE``. Thus an empty successful analysis
    is explicit and is not represented as proof that the file is secure.

    ``timeout`` applies separately to Bandit's version and analysis commands.
    By default the current interpreter runs ``-m bandit``; pass
    ``bandit_executable`` to select an installed Bandit executable. Neither
    command invokes a shell.
    """
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise TypeError("timeout must be a positive finite number of seconds.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive finite number of seconds.")

    try:
        path = Path(source_file).expanduser().resolve()
        source_path = str(path)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return _result(
            status="FAILED",
            finding_status="NOT_AVAILABLE",
            file=str(source_file),
            source_tool_version=_UNKNOWN_VERSION,
            error_message=f"Invalid source file path: {type(exc).__name__}: {exc}",
        )

    if not path.is_file():
        return _result(
            status="FAILED",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=_UNKNOWN_VERSION,
            error_message=f"Source file does not exist: {source_path}",
        )

    if bandit_executable is None:
        command = [sys.executable, "-m", "bandit"]
    else:
        try:
            executable = str(Path(bandit_executable).expanduser())
        except (OSError, TypeError, ValueError) as exc:
            return _result(
                status="FAILED",
                finding_status="NOT_AVAILABLE",
                file=source_path,
                source_tool_version=_UNKNOWN_VERSION,
                error_message=f"Invalid Bandit executable: {type(exc).__name__}: {exc}",
            )
        if not executable:
            return _result(
                status="FAILED",
                finding_status="NOT_AVAILABLE",
                file=source_path,
                source_tool_version=_UNKNOWN_VERSION,
                error_message="Bandit executable must not be empty.",
            )
        command = [executable]

    try:
        version_process = subprocess.run(
            [*command, "--version"],
            capture_output=True,
            text=True,
            timeout=float(timeout),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _result(
            status="TIMEOUT",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=_UNKNOWN_VERSION,
            error_message=f"Bandit version check exceeded {timeout:g} seconds.",
        )
    except FileNotFoundError:
        return _result(
            status="NOT_INSTALLED",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=_UNKNOWN_VERSION,
            error_message="Bandit is not installed or its executable was not found.",
        )
    except OSError as exc:
        return _result(
            status="FAILED",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=_UNKNOWN_VERSION,
            error_message=f"Could not start Bandit: {type(exc).__name__}: {exc}",
        )
    except subprocess.SubprocessError as exc:
        return _result(
            status="FAILED",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=_UNKNOWN_VERSION,
            error_message=f"Bandit version check failed: {type(exc).__name__}: {exc}",
        )

    version_output = "\n".join(
        part
        for part in (version_process.stdout, version_process.stderr)
        if part
    )
    version = _version_from_output(version_output)
    if version_process.returncode != 0:
        detail = version_output.strip() or "Bandit version check failed."
        if "No module named bandit" in detail:
            status = "NOT_INSTALLED"
        else:
            status = "FAILED"
        return _result(
            status=status,
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=version,
            error_message=detail,
        )

    try:
        analysis_process = subprocess.run(
            [*command, "-f", "json", "-q", source_path],
            capture_output=True,
            text=True,
            timeout=float(timeout),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _result(
            status="TIMEOUT",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=version,
            error_message=f"Bandit analysis exceeded {timeout:g} seconds.",
        )
    except FileNotFoundError:
        return _result(
            status="NOT_INSTALLED",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=version,
            error_message="Bandit executable was not found during analysis.",
        )
    except OSError as exc:
        return _result(
            status="FAILED",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=version,
            error_message=f"Could not run Bandit: {type(exc).__name__}: {exc}",
        )
    except subprocess.SubprocessError as exc:
        return _result(
            status="FAILED",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=version,
            error_message=f"Bandit analysis failed: {type(exc).__name__}: {exc}",
        )

    warnings = [
        line.strip()
        for line in (analysis_process.stderr or "").splitlines()
        if line.strip()
    ]
    try:
        payload = json.loads(analysis_process.stdout)
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise ValueError("Bandit JSON output has no results list.")
        findings = [
            _finding_from_bandit(item, source_path, version)
            for item in payload["results"]
        ]
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        detail = analysis_process.stderr.strip() or str(exc)
        return _result(
            status="FAILED",
            finding_status="NOT_AVAILABLE",
            file=source_path,
            source_tool_version=version,
            error_message=f"Could not parse Bandit output: {detail}",
            warnings=warnings,
        )

    bandit_errors = payload.get("errors", [])
    if not isinstance(bandit_errors, list):
        bandit_errors = [bandit_errors]
    warnings.extend(str(error) for error in bandit_errors if error)
    if analysis_process.returncode not in (0, _EXIT_CODE_FINDINGS) or bandit_errors:
        detail = "; ".join(str(error) for error in bandit_errors if error)
        if not detail:
            detail = (
                "Bandit exited with code "
                f"{analysis_process.returncode} after producing JSON output."
            )
        return _result(
            status="FAILED",
            finding_status="FINDINGS_FOUND" if findings else "NOT_AVAILABLE",
            file=source_path,
            source_tool_version=version,
            findings=findings,
            error_message=detail,
            warnings=warnings,
        )

    return _result(
        status="COMPLETED",
        finding_status="FINDINGS_FOUND" if findings else "NO_FINDINGS",
        file=source_path,
        source_tool_version=version,
        findings=findings,
        warnings=warnings,
    )