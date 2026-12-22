"""Static structural analysis of Python source without executing it.

``analyze_source`` returns findings with stable IDs, finding types, severity,
confidence, file and line locations. It reports structure, syntax errors,
dynamic ``eval``/``exec``, process and shell calls, and common unsafe
deserialization calls. Findings are static observations, not proof of
functional incorrectness or security, and are not assigned requirement IDs
without a reliable direct mapping.

Only Python's built-in parser and AST are used. Pylint is not integrated;
this avoids an optional dependency and ensures analysis does not execute
submitted source.
"""

from __future__ import annotations

import ast
import hashlib
import platform
import tokenize
from pathlib import Path
from typing import Any


_SOURCE_TOOL = "python.ast"
_SOURCE_TOOL_VERSION = platform.python_version()


def _finding(
    *,
    evidence_type: str,
    finding: str,
    file: str,
    severity: str = "INFO",
    line_start: int | None = None,
    line_end: int | None = None,
    finding_type: str | None = None,
    confidence: float = 0.9,
) -> dict[str, Any]:
    category = finding_type or f"{evidence_type}_observation"
    identity = f"{file}\0{category}\0{line_start}\0{finding}"
    finding_id = "STA-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
    return {
        "finding_id": finding_id,
        "finding_type": category,
        "evidence_type": evidence_type,
        "source_tool": _SOURCE_TOOL,
        "source_tool_version": _SOURCE_TOOL_VERSION,
        "finding": finding,
        "file": file,
        "line_start": line_start,
        "line_end": line_end,
        "severity": severity,
        "confidence": confidence,
        "relationship": "OBSERVES",
        "requirement_id": None,
        "description": finding,
    }


def _call_name(node: ast.AST) -> str | None:
    """Return a dotted call target name without executing or resolving it."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return None


def _safe_yaml_loader(call: ast.Call) -> bool:
    """Recognize a small set of explicit safe YAML loader names."""
    for keyword in call.keywords:
        if keyword.arg != "Loader":
            continue
        loader_name = _call_name(keyword.value)
        if loader_name and loader_name.rsplit(".", 1)[-1] in {
            "SafeLoader",
            "CSafeLoader",
        }:
            return True
    return False


def _risky_call_findings(tree: ast.Module, file: str) -> list[dict[str, Any]]:
    """Identify suspicious calls with conservative, syntax-only heuristics."""
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        call_name = _call_name(node.func)
        if call_name is None:
            continue

        finding_type: str | None = None
        severity = "MEDIUM"
        confidence = 0.85
        description = ""
        if call_name in {"eval", "exec", "builtins.eval", "builtins.exec"}:
            finding_type = "dynamic_code_execution"
            severity = "HIGH"
            description = (
                f"Call to {call_name} can execute dynamically supplied code; "
                "review whether the input is trusted and necessary."
            )
        elif call_name in {"os.system", "os.popen", "commands.getoutput", "commands.getstatusoutput"}:
            finding_type = "shell_execution"
            severity = "HIGH"
            description = (
                f"Call to {call_name} invokes a shell and may expose command injection risk."
            )
        elif call_name.startswith("subprocess.") and call_name.rsplit(".", 1)[-1] in {
            "run",
            "Popen",
            "call",
            "check_call",
            "check_output",
        }:
            shell_true = any(
                keyword.arg == "shell"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value is True
                for keyword in node.keywords
            )
            finding_type = "shell_execution" if shell_true else "unsafe_subprocess"
            severity = "HIGH" if shell_true else "MEDIUM"
            description = (
                f"Call to {call_name} uses shell=True; review command construction."
                if shell_true
                else (
                    f"Call to {call_name} launches a process; verify arguments are "
                    "controlled and shell execution remains disabled."
                )
            )
        elif (
            call_name in {"pickle.load", "pickle.loads", "marshal.load", "marshal.loads", "dill.load", "dill.loads", "yaml.unsafe_load", "yaml.unsafe_load_all", "jsonpickle.decode"}
            or (call_name in {"yaml.load", "yaml.load_all"} and not _safe_yaml_loader(node))
        ):
            finding_type = "unsafe_deserialization"
            severity = "HIGH"
            description = (
                f"Call to {call_name} may deserialize untrusted data into executable "
                "or unsafe objects; verify the data source and loader."
            )

        if finding_type is not None:
            findings.append(
                _finding(
                    evidence_type="STATIC",
                    finding=description,
                    file=file,
                    severity=severity,
                    line_start=node.lineno,
                    line_end=getattr(node, "end_lineno", node.lineno),
                    finding_type=finding_type,
                    confidence=confidence,
                )
            )
    return findings


def _import_description(node: ast.Import | ast.ImportFrom) -> str:
    if isinstance(node, ast.Import):
        names = ", ".join(
            f"{alias.name} as {alias.asname}" if alias.asname else alias.name
            for alias in node.names
        )
        return f"Import: {names}"

    module = "." * node.level + (node.module or "")
    names = ", ".join(
        f"{alias.name} as {alias.asname}" if alias.asname else alias.name
        for alias in node.names
    )
    return f"Import from {module or '.'}: {names}"


def _describe_structure(tree: ast.Module, file: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    functions: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    classes: list[ast.ClassDef] = []
    imports: list[ast.Import | ast.ImportFrom] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(node)
        elif isinstance(node, ast.ClassDef):
            classes.append(node)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.append(node)

    nodes = sorted(
        [*functions, *classes, *imports],
        key=lambda node: (node.lineno, getattr(node, "col_offset", 0)),
    )
    for node in nodes:
        line_start = node.lineno
        line_end = getattr(node, "end_lineno", line_start)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            kind = "Async function" if isinstance(node, ast.AsyncFunctionDef) else "Function"
            args = [arg.arg for arg in node.args.posonlyargs + node.args.args]
            args.extend(arg.arg for arg in node.args.kwonlyargs)
            if node.args.vararg is not None:
                args.append(f"*{node.args.vararg.arg}")
            if node.args.kwarg is not None:
                args.append(f"**{node.args.kwarg.arg}")
            message = f"{kind} '{node.name}' defined with parameters ({', '.join(args)})."
            evidence_type = "function"
        elif isinstance(node, ast.ClassDef):
            bases = [ast.unparse(base) for base in node.bases]
            suffix = f" with bases ({', '.join(bases)})" if bases else ""
            message = f"Class '{node.name}' defined{suffix}."
            evidence_type = "class"
        else:
            message = _import_description(node)
            evidence_type = "import"

        findings.append(
            _finding(
                evidence_type=evidence_type,
                finding=message,
                file=file,
                line_start=line_start,
                line_end=line_end,
            )
        )

    findings.insert(
        0,
        _finding(
            evidence_type="structure",
            finding=(
                "Source parsed successfully: "
                f"{len(functions)} function(s), {len(classes)} class(es), "
                f"{len(imports)} import statement(s)."
            ),
            file=file,
        ),
    )
    findings.extend(_risky_call_findings(tree, file))
    return findings


def analyze_source(source_file: str | Path) -> list[dict[str, Any]]:
    """Parse a Python file and return structural evidence findings.

    The submitted module is never imported or executed. Syntax errors produce
    a ``syntax_error`` finding with severity ``ERROR``. File access and
    unexpected analyzer failures produce ``analyzer_error`` findings rather
    than being silently discarded.
    """
    try:
        path = Path(source_file).expanduser().resolve()
        file = str(path)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return [
            _finding(
                evidence_type="analyzer_error",
                finding=f"Invalid source file path: {type(exc).__name__}: {exc}",
                file=str(source_file),
                severity="ERROR",
            )
        ]

    try:
        with tokenize.open(path) as source_file_handle:
            source = source_file_handle.read()
    except FileNotFoundError:
        message = f"Source file does not exist: {file}"
    except (OSError, UnicodeError, SyntaxError) as exc:
        message = f"Could not read source file: {type(exc).__name__}: {exc}"
    else:
        try:
            tree = ast.parse(source, filename=file)
        except SyntaxError as exc:
            return [
                _finding(
                    evidence_type="syntax_error",
                    finding=f"Syntax error: {exc.msg}",
                    file=file,
                    severity="ERROR",
                    line_start=exc.lineno,
                    line_end=exc.end_lineno,
                    finding_type="syntax_error",
                    confidence=1.0,
                )
            ]
        except (ValueError, TypeError, MemoryError, RecursionError) as exc:
            return [
                _finding(
                    evidence_type="analyzer_error",
                    finding=f"Could not parse source: {type(exc).__name__}: {exc}",
                    file=file,
                    severity="ERROR",
                )
            ]

        try:
            return _describe_structure(tree, file)
        except (ValueError, TypeError, MemoryError, RecursionError) as exc:
            return [
                _finding(
                    evidence_type="analyzer_error",
                    finding=(
                        f"Could not inspect parsed source: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    file=file,
                    severity="ERROR",
                )
            ]

    return [
        _finding(
            evidence_type="analyzer_error",
            finding=message,
            file=file,
            severity="ERROR",
        )
    ]
