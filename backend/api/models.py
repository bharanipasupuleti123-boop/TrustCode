"""Validated API request models for TrustCode verification."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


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


class VerifyRequest(BaseModel):
    """Source and requirements to submit to TrustCode's verification pipeline."""

    model_config = ConfigDict(extra="forbid")

    project_name: str = Field(min_length=1, max_length=120)
    requirements: str = Field(min_length=1, max_length=50_000)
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
