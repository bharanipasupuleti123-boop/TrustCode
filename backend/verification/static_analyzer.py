"""Static structural analysis of Python source without executing it.

``analyze_source`` returns a list of evidence dictionaries. Every finding has
the keys ``evidence_type``, ``source_tool``, ``source_tool_version``,
``finding``, ``file``, ``line_start``, ``line_end``, ``severity``,
``relationship``, and ``requirement_id``. AST observations use ``OBSERVES``;
they are not claims of functional correctness and are not mapped to
requirements unless a trustworthy mapping mechanism is added.

Only Python's built-in parser and AST are used. Pylint is not integrated;
this avoids an optional dependency and ensures analysis does not execute
submitted source.
"""

from __future__ import annotations

import ast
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
) -> dict[str, Any]:
    return {
        "evidence_type": evidence_type,
        "source_tool": _SOURCE_TOOL,
        "source_tool_version": _SOURCE_TOOL_VERSION,
        "finding": finding,
        "file": file,
        "line_start": line_start,
        "line_end": line_end,
        "severity": severity,
        "relationship": "OBSERVES",
        "requirement_id": None,
    }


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