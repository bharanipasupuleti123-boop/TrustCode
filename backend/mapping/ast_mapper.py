"""Map atomic requirements to evidence locations in Python source code.

This module relies on Python's built-in :mod:`ast` module to analyse submitted
source code, gathering:

* functions (including ``async`` functions),
* classes,
* imports, and
* module/global variable assignments.

Every captured node becomes a :class:`~backend.requirements.models.CodeLocation`
carrying its node type, identifier name and 1-based line number. Atomic
requirements are then linked to the code locations whose identifiers share
significant keywords. Invalid Python is handled gracefully instead of raising.
"""

from __future__ import annotations

import ast
import re
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ..requirements.extractor import extract_keywords
from ..requirements.models import (
    AtomicRequirement,
    CodeLocation,
    RequirementEvidenceMapping,
)

#: Identifier-name splitter used to decompound ``snake_case``/``camelCase``.
_IDENTIFIER_SUBWORD_RE = re.compile(
    r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|[0-9]+",
)


def split_identifier(name: str) -> Set[str]:
    """Decompound an identifier name into lowercase sub-words.

    ``final_checkout`` -> ``{"final", "checkout"}``.
    """
    return set(m.group(0).lower() for m in _IDENTIFIER_SUBWORD_RE.finditer(name))


def _code_location_for_node(node: ast.AST) -> Optional[CodeLocation]:
    """Build a :class:`CodeLocation` for a supported AST node, else ``None``."""
    if isinstance(node, ast.FunctionDef):
        return CodeLocation("function", node.name, node.lineno)
    if isinstance(node, ast.AsyncFunctionDef):
        return CodeLocation("async_function", node.name, node.lineno)
    if isinstance(node, ast.ClassDef):
        return CodeLocation("class", node.name, node.lineno)
    if isinstance(node, ast.Import):
        first = node.names[0] if node.names else None
        if first is None:
            return None
        name = first.asname or first.name.split(".")[0]
        return CodeLocation("import", name, node.lineno)
    if isinstance(node, ast.ImportFrom):
        return CodeLocation("import", node.module or "", node.lineno)
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        target = node.target if isinstance(node, ast.AnnAssign) else (
            node.targets[0] if node.targets else None
        )
        if isinstance(target, ast.Name):
            return CodeLocation("variable", target.id, node.lineno)
    return None


def extract_code_locations(source: str) -> Tuple[bool, Optional[str], List[CodeLocation]]:
    """Parse ``source`` and collect every supported code location.

    Returns a 3-tuple ``(parsed, error, locations)``:

    * ``parsed``   -- ``True`` if the source parsed cleanly, else ``False``.
    * ``error``    -- ``None`` on success; otherwise a human-readable message.
    * ``locations``-- the list of :class:`CodeLocation` objects found.
    """
    tree = _safe_parse(source)
    if tree is None:
        return False, "invalid Python syntax", []
    locations = [
        location
        for node in ast.walk(tree)
        for location in [_code_location_for_node(node)]
        if location is not None
    ]
    return True, None, locations


def _safe_parse(source: str) -> Optional[ast.AST]:
    """Parse ``source`` returning the AST, or ``None`` on a ``SyntaxError``."""
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError, TypeError):
        return None


def _location_match(
    location: CodeLocation, keywords: Sequence[str]
) -> Tuple[int, List[str]]:
    """Count how many ``keywords`` occur within ``location``'s identifier name.

    Returns ``(score, matched_keywords)``.
    """
    name_parts = split_identifier(location.name)
    matched: List[str] = []
    for keyword in keywords:
        if keyword in name_parts or keyword in location.name.lower():
            matched.append(keyword)
    return len(matched), matched
def map_requirements_to_code(
    source: str,
    requirements: Iterable[AtomicRequirement],
) -> Dict:
    """Map each atomic requirement to matching code locations in ``source``.

    Returns a result dictionary with the following keys:

    * ``parsed``       -- whether the source parsed successfully.
    * ``error``        -- parse error message, or ``None``.
    * ``locations``    -- every code location found in the source (dicts).
    * ``mappings``     -- :class:`RequirementEvidenceMapping` dicts (one per
      requirement that matched at least one location).
    * ``unmapped_requirement_ids`` -- ids of requirements with no convincing
      code evidence.

    A requirement is considered uncovered when none of its significant keywords
    appear in any collected code identifier.
    """
    requirements = list(requirements)
    parsed, error, locations = extract_code_locations(source)
    result: Dict = {
        "parsed": parsed,
        "error": error,
        "locations": [loc.to_dict() for loc in locations],
        "mappings": [],
        "unmapped_requirement_ids": [],
    }

    requirement_ids = [req.id for req in requirements]
    if not parsed:
        result["unmapped_requirement_ids"] = requirement_ids
        return result

    for requirement in requirements:
        keywords = extract_keywords(requirement.text)
        matched_locations: List[Tuple[CodeLocation, List[str]]] = []
        seen: Set = set()
        for location in locations:
            score, matched = _location_match(location, keywords)
            if score > 0:
                key = (location.name, location.line)
                if key not in seen:
                    seen.add(key)
                    matched_locations.append((location, matched))

        if not matched_locations:
            result["unmapped_requirement_ids"].append(requirement.id)
            continue

        mapping = RequirementEvidenceMapping(
            requirement_id=requirement.id,
            locations=[loc for loc, _ in matched_locations],
            matched_keywords=sorted(
                {kw for _, matched in matched_locations for kw in matched}
            ),
            score=len(matched_locations),
            has_evidence=True,
        )
        result["mappings"].append(mapping.to_dict())

    return result