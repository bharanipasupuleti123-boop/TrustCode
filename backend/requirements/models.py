"""Structured data models for the TrustCode requirement mapping layer.

This module defines the requirement and evidence-mapping data structures shared
across the ``requirements`` and ``mapping`` packages:

* :class:`RequirementPriority`, :class:`Requirement` and
  :class:`RequirementExtractionResult` -- validated extraction data models.
* :class:`AtomicRequirement`  -- a single decomposed, atomic requirement.
* :class:`CodeLocation`       -- a location in the submitted source code.
* :class:`RequirementEvidenceMapping` -- links an atomic requirement to the
  code locations that provide evidence for it.

Legacy :class:`AtomicRequirement` records remain standard-library dataclasses.
Requirement extraction, AST locations, code candidates and test coverage use
Pydantic validation and can be serialized for downstream TrustCode pipelines.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, ClassVar, Iterator, List, Literal, Optional, overload

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

#: Identifier prefix used when generating unique requirement ids, e.g. ``REQ-001``.
REQUIREMENT_ID_PREFIX = "REQ"


class RequirementPriority(str, Enum):
    """Priority assigned to an individual software requirement."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Requirement(BaseModel):
    """One atomic, independently verifiable software requirement.

    ``original_text`` retains the natural-language input associated with the
    requirement, while ``atomic_text`` holds the single behavior to verify.
    The identifier is unique within a :class:`RequirementExtractionResult`.
    """

    model_config = ConfigDict(extra="forbid")

    requirement_id: str = Field(
        min_length=1,
        description="Stable requirement identifier, such as REQ-001.",
    )
    original_text: str = Field(
        min_length=1,
        description="Original natural-language input text.",
    )
    atomic_text: str = Field(
        min_length=1,
        description="One independently verifiable requirement.",
    )
    priority: RequirementPriority = RequirementPriority.MEDIUM
    is_ambiguous: StrictBool = False
    ambiguity_reason: Optional[str] = Field(default=None, min_length=1)
    keywords: List[str] = Field(default_factory=list)
    index: int = Field(default=0, ge=0)

    @field_validator("requirement_id")
    @classmethod
    def requirement_id_must_not_be_blank(cls, value: str) -> str:
        """Reject whitespace-only identifiers while preserving supplied IDs."""
        if not value.strip():
            raise ValueError("requirement_id must not be blank.")
        return value

    @field_validator("original_text", "atomic_text")
    @classmethod
    def requirement_text_must_not_be_blank(cls, value: str) -> str:
        """Require meaningful text without normalizing the original wording."""
        if not value.strip():
            raise ValueError("requirement text must not be blank.")
        return value

    @field_validator("ambiguity_reason")
    @classmethod
    def ambiguity_reason_must_not_be_blank(cls, value: Optional[str]) -> Optional[str]:
        """Reject an empty explanation while allowing no explanation."""
        if value is not None and not value.strip():
            raise ValueError("ambiguity_reason must not be blank when provided.")
        return value

    @field_validator("keywords")
    @classmethod
    def keywords_must_not_be_blank(cls, values: List[str]) -> List[str]:
        """Ensure each supplied keyword contains at least one non-space character."""
        if any(not keyword.strip() for keyword in values):
            raise ValueError("keywords must not contain blank values.")
        return values

    @property
    def id(self) -> str:
        """Legacy alias retained for existing TrustCode pipeline consumers."""
        return self.requirement_id

    @property
    def text(self) -> str:
        """Legacy alias for the independently verifiable requirement wording."""
        return self.atomic_text

    @property
    def ambiguous(self) -> bool:
        """Legacy alias retained for existing TrustCode pipeline consumers."""
        return self.is_ambiguous


class RequirementExtractionResult(BaseModel):
    """Validated requirements and summary counts from one extraction run.

    Count fields are recalculated from ``requirements`` at construction time.
    Call :meth:`calculate_counts` again after mutating the requirement list.
    """

    model_config = ConfigDict(extra="forbid")

    original_input: str
    requirements: List[Requirement] = Field(default_factory=list)
    total_requirements: int = Field(default=0, ge=0)
    ambiguous_count: int = Field(default=0, ge=0)
    error: Optional[str] = None

    @model_validator(mode="after")
    def refresh_counts(self) -> "RequirementExtractionResult":
        """Set the summary counts to match the validated requirement records."""
        self.calculate_counts()
        self._validate_unique_requirement_ids()
        return self

    def calculate_counts(self) -> tuple[int, int]:
        """Recalculate and return ``(total, ambiguous)`` requirement counts."""
        self.total_requirements = len(self.requirements)
        self.ambiguous_count = sum(
            requirement.is_ambiguous for requirement in self.requirements
        )
        return self.total_requirements, self.ambiguous_count

    def _validate_unique_requirement_ids(self) -> None:
        """Ensure IDs remain unambiguous for downstream evidence mapping."""
        identifiers = [requirement.requirement_id for requirement in self.requirements]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("requirement_id values must be unique within an extraction result.")

    def __iter__(self) -> Iterator[Requirement]:
        """Iterate requirements to preserve the previous list-like API."""
        return iter(self.requirements)

    def __len__(self) -> int:
        """Return the number of atomic requirements in this result."""
        return len(self.requirements)

    @overload
    def __getitem__(self, index: int) -> Requirement: ...

    @overload
    def __getitem__(self, index: slice) -> List[Requirement]: ...

    def __getitem__(self, index: int | slice) -> Requirement | List[Requirement]:
        """Allow indexed access while exposing extraction metadata separately."""
        return self.requirements[index]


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


class CodeLocation(BaseModel):
    """A source location found by AST parsing, with searchable code context."""

    model_config = ConfigDict(extra="forbid")

    node_type: str = Field(min_length=1)
    name: str = Field(min_length=1)
    line: int = Field(ge=1)
    end_line: Optional[int] = Field(default=None, ge=1)
    file_path: str = "<memory>"
    qualified_name: str = ""
    docstring: str = ""
    identifiers: List[str] = Field(default_factory=list)
    column: Optional[int] = Field(default=None, ge=0)
    end_column: Optional[int] = Field(default=None, ge=0)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this location for existing dictionary-based consumers."""
        return self.model_dump()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CodeLocation":
        """Reconstruct a validated code location from a mapping."""
        return cls.model_validate(data)


class RequirementEvidenceMapping(BaseModel):
    """Candidate code locations for one requirement, never proof of correctness."""

    model_config = ConfigDict(extra="forbid")

    requirement_id: str = Field(min_length=1)
    locations: List[CodeLocation] = Field(default_factory=list)
    matched_keywords: List[str] = Field(default_factory=list)
    score: int = Field(default=0, ge=0)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    mapping_type: Literal["candidate"] = "candidate"
    has_evidence: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize this candidate mapping for current pipeline consumers."""
        return self.model_dump()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RequirementEvidenceMapping":
        """Reconstruct a validated candidate mapping from a mapping."""
        return cls.model_validate(data)


class ASTAnalysisResult(BaseModel):
    """Structured, non-executing result of parsing one Python source file."""

    model_config = ConfigDict(extra="forbid")

    file_path: str = "<memory>"
    parsed: bool
    error: Optional[str] = None
    locations: List[CodeLocation] = Field(default_factory=list)


class RequirementCodeMappingResult(BaseModel):
    """Candidate code mapping report for all requirements in an input batch."""

    model_config = ConfigDict(extra="forbid")

    parsed: bool
    error: Optional[str] = None
    file_path: str = "<memory>"
    locations: List[CodeLocation] = Field(default_factory=list)
    mappings: List[RequirementEvidenceMapping] = Field(default_factory=list)
    unmapped_requirement_ids: List[str] = Field(default_factory=list)


class TestRequirementMapping(BaseModel):
    """Explicit test references or inferred candidate links to requirements."""

    model_config = ConfigDict(extra="forbid")
    __test__: ClassVar[bool] = False

    test_id: str = Field(min_length=1)
    requirement_ids: List[str] = Field(default_factory=list)
    mapping_type: Literal["explicit", "inferred", "unmapped"]
    matched_keywords: List[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class RequirementTestCoverage(BaseModel):
    """Requirement-level test association counts, split by evidence strength."""

    model_config = ConfigDict(extra="forbid")

    requirement_id: str = Field(min_length=1)
    test_ids: List[str] = Field(default_factory=list)
    explicit_test_ids: List[str] = Field(default_factory=list)
    inferred_candidate_test_ids: List[str] = Field(default_factory=list)
    mapping_status: Literal["explicit_reference", "candidate_only", "uncovered"]


class TestRequirementMappingResult(BaseModel):
    """Structured test-to-requirement associations and coverage summary.

    Inferred links are candidates based on keyword overlap. Neither those links
    nor explicit test references establish that a test passes or proves behavior.
    """

    model_config = ConfigDict(extra="forbid")
    __test__: ClassVar[bool] = False

    total_requirements: int = Field(ge=0)
    total_test_cases: int = Field(ge=0)
    mappings: List[TestRequirementMapping] = Field(default_factory=list)
    requirements_to_tests: dict[str, List[str]] = Field(default_factory=dict)
    tests_to_requirements: dict[str, List[str]] = Field(default_factory=dict)
    coverage: List[RequirementTestCoverage] = Field(default_factory=list)
    explicitly_referenced_requirement_ids: List[str] = Field(default_factory=list)
    candidate_only_requirement_ids: List[str] = Field(default_factory=list)
    covered_requirement_ids: List[str] = Field(default_factory=list)
    uncovered_requirement_ids: List[str] = Field(default_factory=list)
    coverage_ratio: float = Field(ge=0.0, le=1.0)
    coverage_percent: float = Field(ge=0.0, le=100.0)

