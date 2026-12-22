"""Parse Python source and produce explainable requirement-code candidates.

The analysis uses :mod:`ast` only and never executes submitted code. A lexical
match can surface a candidate location for review; it is not evidence that the
location correctly implements the requirement.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping
from typing import Any, Optional, Sequence, Set

from ..requirements.extractor import extract_keywords
from ..requirements.models import (
    ASTAnalysisResult,
    AtomicRequirement,
    CodeLocation,
    Requirement,
    RequirementCodeMappingResult,
    RequirementEvidenceMapping,
    RequirementExtractionResult,
)

_IDENTIFIER_SUBWORD_RE = re.compile(
    r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|[0-9]+",
)


def split_identifier(name: str) -> Set[str]:
    """Decompound an identifier into lowercase words.

    ``final_checkout`` and ``finalCheckout`` both produce ``final`` and
    ``checkout``. Acronyms and digits are retained as separate tokens.
    """
    return {match.group(0).lower() for match in _IDENTIFIER_SUBWORD_RE.finditer(name)}


def _target_names(target: ast.AST) -> list[str]:
    """Return names bound by an assignment target, including tuple targets."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for element in target.elts for name in _target_names(element)]
    return []


def _node_identifiers(node: ast.AST) -> list[str]:
    """Collect names, attributes, parameters and imported symbols in one node."""
    identifiers: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            identifiers.add(child.id)
        elif isinstance(child, ast.Attribute):
            identifiers.add(child.attr)
        elif isinstance(child, ast.arg):
            identifiers.add(child.arg)
        elif isinstance(child, ast.alias):
            identifiers.add(child.asname or child.name)
    return sorted(identifiers)


class _LocationVisitor(ast.NodeVisitor):
    """Collect source locations while retaining qualified parent scopes."""

    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.locations: list[CodeLocation] = []
        self.scope: list[str] = []
        self.scope_kinds: list[str] = []

    def _qualified_name(self, name: str) -> str:
        return ".".join([*self.scope, name])

    def _add(self, node: ast.AST, node_type: str, name: str, docstring: str = "") -> None:
        qualified_name = self._qualified_name(name)
        self.locations.append(
            CodeLocation(
                node_type=node_type,
                name=name,
                line=node.lineno,
                end_line=getattr(node, "end_lineno", None),
                file_path=self.file_path,
                qualified_name=qualified_name,
                docstring=docstring,
                identifiers=_node_identifiers(node),
                column=getattr(node, "col_offset", None),
                end_column=getattr(node, "end_col_offset", None),
            )
        )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        node_type = "method" if self.scope_kinds and self.scope_kinds[-1] == "class" else "function"
        self._add(node, node_type, node.name, ast.get_docstring(node) or "")
        self.scope.append(node.name)
        self.scope_kinds.append("function")
        self.generic_visit(node)
        self.scope.pop()
        self.scope_kinds.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        is_method = bool(self.scope_kinds and self.scope_kinds[-1] == "class")
        node_type = "async_method" if is_method else "async_function"
        self._add(node, node_type, node.name, ast.get_docstring(node) or "")
        self.scope.append(node.name)
        self.scope_kinds.append("function")
        self.generic_visit(node)
        self.scope.pop()
        self.scope_kinds.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._add(node, "class", node.name, ast.get_docstring(node) or "")
        self.scope.append(node.name)
        self.scope_kinds.append("class")
        self.generic_visit(node)
        self.scope.pop()
        self.scope_kinds.pop()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            name = alias.asname or alias.name
            self._add(node, "import", name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            name = alias.asname or alias.name
            qualified_name = ".".join(part for part in (node.module, name) if part)
            self._add(node, "import", name)
            self.locations[-1].qualified_name = qualified_name

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            for name in _target_names(target):
                self._add(node, "variable", name)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        for name in _target_names(node.target):
            self._add(node, "variable", name)
        self.generic_visit(node)


def analyze_python_source(
    source: str,
    file_path: str = "<memory>",
) -> ASTAnalysisResult:
    """Parse source without executing it and return a structured AST result.

    Functions, methods, nested functions, classes, imports and assignments
    include start/end lines and searchable identifier/docstring context. Invalid
    source returns ``parsed=False`` and a readable error with no locations.
    """
    if not isinstance(source, str):
        return ASTAnalysisResult(
            file_path=file_path,
            parsed=False,
            error="source must be a string.",
        )
    try:
        tree = ast.parse(source, filename=file_path)
    except (SyntaxError, ValueError, TypeError, RecursionError) as exc:
        if isinstance(exc, SyntaxError):
            location = f"line {exc.lineno or '?'}"
            if exc.offset is not None:
                location += f", column {exc.offset}"
            message = f"SyntaxError at {location}: {exc.msg}"
        else:
            message = f"{type(exc).__name__}: {exc}"
        return ASTAnalysisResult(file_path=file_path, parsed=False, error=message)

    visitor = _LocationVisitor(file_path)
    visitor.visit(tree)
    return ASTAnalysisResult(
        file_path=file_path,
        parsed=True,
        locations=visitor.locations,
    )


def extract_code_locations(source: str) -> tuple[bool, Optional[str], list[CodeLocation]]:
    """Compatibility wrapper returning parse status and structured locations."""
    analysis = analyze_python_source(source)
    return analysis.parsed, analysis.error, analysis.locations


def _requirement_values(
    requirement: Requirement | AtomicRequirement | Mapping[str, Any],
) -> tuple[str, str, list[str]]:
    """Normalize supported requirement records to ID, text and keywords."""
    if isinstance(requirement, Mapping):
        requirement_id = str(
            requirement.get("requirement_id", requirement.get("id", ""))
        )
        text = str(
            requirement.get(
                "atomic_text",
                requirement.get("text", requirement.get("description", "")),
            )
        )
        keywords = requirement.get("keywords")
    else:
        requirement_id = requirement.id
        text = requirement.text
        keywords = getattr(requirement, "keywords", None)
    normalized_keywords = [
        str(keyword).lower() for keyword in keywords if str(keyword).strip()
    ] if isinstance(keywords, list) else []
    if not normalized_keywords:
        normalized_keywords = extract_keywords(text)
    return requirement_id, text, normalized_keywords


def _location_terms(location: CodeLocation) -> set[str]:
    """Build searchable tokens from identifiers, qualified names and docstrings."""
    terms = set(extract_keywords(location.docstring))
    terms.update(split_identifier(location.name))
    terms.update(split_identifier(location.qualified_name))
    for identifier in location.identifiers:
        terms.update(split_identifier(identifier))
        terms.update(extract_keywords(identifier))
    return terms


def map_requirements_to_code_result(
    source: str,
    requirements: Iterable[Requirement | AtomicRequirement | Mapping[str, Any]]
    | RequirementExtractionResult,
    file_path: str = "<memory>",
) -> RequirementCodeMappingResult:
    """Return typed candidate locations for each requirement.

    Any keyword match is labelled a candidate. No location is described as a
    verified implementation. A requirement with no matching keywords is listed
    as unmapped for follow-up.
    """
    requirement_list = list(requirements)
    analysis = analyze_python_source(source, file_path=file_path)
    result = RequirementCodeMappingResult(
        parsed=analysis.parsed,
        error=analysis.error,
        file_path=file_path,
        locations=analysis.locations,
    )
    normalized = [_requirement_values(item) for item in requirement_list]
    if not analysis.parsed:
        result.unmapped_requirement_ids = [item[0] for item in normalized]
        return result

    for requirement_id, _, raw_keywords in normalized:
        keywords = sorted(set(raw_keywords))
        if not keywords:
            result.unmapped_requirement_ids.append(requirement_id)
            continue
        candidate_locations: list[CodeLocation] = []
        matched_terms: set[str] = set()
        score = 0
        for location in analysis.locations:
            location_matches = set(keywords) & _location_terms(location)
            if location_matches:
                candidate_locations.append(location)
                matched_terms.update(location_matches)
                score += len(location_matches)
        if not candidate_locations:
            result.unmapped_requirement_ids.append(requirement_id)
            continue

        confidence = min(1.0, len(matched_terms) / len(keywords))
        result.mappings.append(
            RequirementEvidenceMapping(
                requirement_id=requirement_id,
                locations=candidate_locations,
                matched_keywords=sorted(matched_terms),
                score=score,
                confidence=confidence,
                mapping_type="candidate",
                has_evidence=True,
            )
        )
    return result


def map_requirements_to_code(
    source: str,
    requirements: Iterable[Requirement | AtomicRequirement | Mapping[str, Any]]
    | RequirementExtractionResult,
) -> dict[str, Any]:
    """Compatibility wrapper returning a JSON-ready mapping dictionary.

    Candidate mappings are navigation hints only; they are not proof that the
    code correctly implements a requirement.
    """
    return map_requirements_to_code_result(source, requirements).model_dump()
