"""Validated API request models for TrustCode verification."""

from __future__ import annotations

from typing import Any

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

from backend.requirements.models import (
    ASTAnalysisResult,
    Requirement,
    RequirementCodeMappingResult,
    RequirementExtractionResult,
    TestRequirementMappingResult,
)


class TestCaseRequest(BaseModel):
    """One functional test case passed directly to the verification pipeline."""

    model_config = ConfigDict(extra="forbid")

    test_id: str = Field(min_length=1, max_length=128)
    requirement_id: str | None = Field(default=None, min_length=1, max_length=128)
    function: str = Field(min_length=1, max_length=256)
    args: list[Any] = Field(max_length=100)
    expected: Any
    expected_behavior_valid: bool | None = None
    sub_requirement_id: str | None = Field(default=None, min_length=1, max_length=128)


class VerificationConfig(BaseModel):
    """Client-adjustable pipeline limits that are safe to expose over HTTP."""

    model_config = ConfigDict(extra="forbid")

    test_timeout: float = Field(default=5.0, gt=0, le=30)
    security_timeout: float = Field(default=30.0, gt=0, le=120)


class RequirementExtractionRequest(BaseModel):
    """Natural-language input for requirement extraction."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    requirements: str = Field(
        min_length=1,
        max_length=50_000,
        validation_alias=AliasChoices("requirements", "original_requirements"),
    )

    @field_validator("requirements")
    @classmethod
    def requirements_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("requirements must not be blank.")
        return value


class CodeAnalysisRequest(RequirementExtractionRequest):
    """Requirements and source code for non-executing AST analysis."""

    source_code: str = Field(min_length=1, max_length=1_000_000)

    @field_validator("source_code")
    @classmethod
    def source_code_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_code must not be blank.")
        return value


class HealthResponse(BaseModel):
    """Stable public health response for the versioned API."""

    backend_status: str
    application_name: str
    available_modules: list[str]
    authentication_required: bool
    code_execution: dict[str, Any]
    security_analyzer: dict[str, Any]


class CodeAnalysisResponse(BaseModel):
    """Structured extraction and candidate code-location response."""

    extraction: RequirementExtractionResult
    ast_analysis: ASTAnalysisResult
    requirement_mappings: RequirementCodeMappingResult
    requirements_without_code_mappings: list[Requirement]


class VerificationResponse(BaseModel):
    """JSON contract for a complete verification run."""

    analysis_id: str
    report_id: str
    status: str
    project_name: str
    extraction: RequirementExtractionResult
    ast_analysis: ASTAnalysisResult
    requirement_mappings: RequirementCodeMappingResult
    requirements_without_code_mappings: list[Requirement]
    test_mappings: TestRequirementMappingResult
    test_coverage: list[dict[str, Any]]
    analyzer_summaries: dict[str, Any]
    raw_analyzer_results: dict[str, Any]
    normalized_evidence: list[dict[str, Any]]
    requirement_assessments: list[dict[str, Any]]
    trust_score: float | None
    trust_score_note: str
    report: dict[str, Any]
    errors: list[str]
    warnings: list[str]
    reports: dict[str, str]


class VerifyRequest(BaseModel):
    """Source and requirements to submit to TrustCode's verification pipeline."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    project_name: str = Field(default="TrustCode", min_length=1, max_length=120)
    requirements: str = Field(
        min_length=1,
        max_length=50_000,
        validation_alias=AliasChoices("requirements", "original_requirements"),
    )
    source_code: str = Field(min_length=1, max_length=1_000_000)
    test_cases: list[TestCaseRequest] = Field(default_factory=list, max_length=500)
    requirement_scopes: dict[str, list[str]] = Field(default_factory=dict, max_length=100)
    configuration: VerificationConfig = Field(default_factory=VerificationConfig)

    @field_validator("project_name")
    @classmethod
    def project_name_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("project_name must not be blank.")
        return normalized

    @field_validator("source_code")
    @classmethod
    def source_code_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_code must not be blank.")
        return value
