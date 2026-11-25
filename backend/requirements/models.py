"""Structured data models for the TrustCode requirement mapping layer.

This module defines the evidence-mapping data structures shared across the
``requirements`` and ``mapping`` packages:

* :class:`AtomicRequirement`  -- a single decomposed, atomic requirement.
* :class:`CodeLocation`       -- a location in the submitted source code.
* :class:`RequirementEvidenceMapping` -- links an atomic requirement to the
  code locations that provide evidence for it.

The models are deliberately dependency-free (standard library ``dataclasses``
only) and support round-tripping to/from dictionaries so the resulting data can
be serialized to JSON and later consumed by other TrustCode pipelines (e.g. the
verification engine).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import List, Optional

#: Identifier prefix used when generating unique requirement ids, e.g. ``REQ-001``.
REQUIREMENT_ID_PREFIX = "REQ"


@dataclass
class AtomicRequirement:
    """A single atomic requirement decomposed from natural-language input.

    Attributes:
        id:       Unique identifier (e.g. ``REQ-001``).
        text:     Original requirement wording, preserved verbatim.
        index:    Ordinal position within the decomposition run (1-based).
        ambiguous: ``True`` if the requirement was flagged as potentially
            ambiguous by the extractor heuristics.
    """

    id: str
    text: str
    index: int = 0
    ambiguous: bool = False

    def to_dict(self) -> dict:
        """Serialize this requirement to a plain dictionary."""
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "AtomicRequirement":
        """Reconstruct an ``AtomicRequirement`` from a dictionary."""
        return AtomicRequirement(
            id=data["id"],
            text=data["text"],
            index=data.get("index", 0),
            ambiguous=data.get("ambiguous", False),
        )

    @staticmethod
    def make_id(number: int, prefix: str = REQUIREMENT_ID_PREFIX) -> str:
        """Build a zero-padded unique requirement id, e.g. ``REQ-001``."""
        return f"{prefix}-{number:03d}"


@dataclass
class CodeLocation:
    """A single location (node) in the submitted source code.

    Attributes:
        node_type: Kind of the AST node -- ``function``, ``async_function``,
            ``class``, ``import`` or ``variable``.
        name:      The identifier name at this location.
        line:      The 1-based source line on which the node begins.
        end_line:  The 1-based source line on which the node ends (optional).
    """

    node_type: str
    name: str
    line: int
    end_line: Optional[int] = None

    def to_dict(self) -> dict:
        """Serialize this location to a plain dictionary."""
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "CodeLocation":
        """Reconstruct a ``CodeLocation`` from a dictionary."""
        return CodeLocation(
            node_type=data["node_type"],
            name=data["name"],
            line=data["line"],
            end_line=data.get("end_line"),
        )


@dataclass
class RequirementEvidenceMapping:
    """Links an atomic requirement to the code evidence that implements it.

    Attributes:
        requirement_id:   Id of the mapped :class:`AtomicRequirement`.
        locations:        Code locations believed to implement the requirement.
        matched_keywords: Requirement keywords that matched the code identifiers.
        score:            Number of distinct code locations matched (>= 0).
        has_evidence:     ``True`` when at least one location matched.
    """

    requirement_id: str
    locations: List[CodeLocation] = field(default_factory=list)
    matched_keywords: List[str] = field(default_factory=list)
    score: int = 0
    has_evidence: bool = True

    def to_dict(self) -> dict:
        """Serialize this mapping to a plain dictionary (locations included)."""
        return {
            "requirement_id": self.requirement_id,
            "locations": [loc.to_dict() for loc in self.locations],
            "matched_keywords": list(self.matched_keywords),
            "score": self.score,
            "has_evidence": self.has_evidence,
        }

    @staticmethod
    def from_dict(data: dict) -> "RequirementEvidenceMapping":
        """Reconstruct a ``RequirementEvidenceMapping`` from a dictionary."""
        locations = [
            CodeLocation.from_dict(loc) for loc in data.get("locations", [])
        ]
        return RequirementEvidenceMapping(
            requirement_id=data["requirement_id"],
            locations=locations,
            matched_keywords=list(data.get("matched_keywords", [])),
            score=data.get("score", len(locations)),
            has_evidence=data.get("has_evidence", bool(locations)),
        )

