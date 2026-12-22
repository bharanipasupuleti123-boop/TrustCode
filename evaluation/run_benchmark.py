"""Run the curated benchmark against TrustCode's actual analysis components."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import os
import platform
import re
import statistics
import time
import subprocess
import tempfile
import tracemalloc
from collections import Counter
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from unittest.mock import patch

from backend.evidence.fusion import assess_requirements
from backend.evidence.normalizer import normalize_evidence
from backend.mapping.ast_mapper import map_requirements_to_code
from backend.mapping.test_mapper import load_test_cases, map_tests_to_requirements_result
from backend.requirements.extractor import extract_requirements
import backend.verification.pipeline as pipeline_module
from backend.verification.pipeline import run_pipeline
from evaluation.intelligence import (
    aggregate_prf,
    evaluate_code_mapping,
    evaluate_extraction,
    evaluate_test_mapping,
)

from evaluation.metrics import (
    VERDICT_LABELS,
    calculate_binary_metrics,
    calculate_verdict_metrics,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "evaluation" / "dataset" / "benchmark.json"
DEFAULT_OUTPUT = ROOT / "evaluation" / "results"
CONFIGURATIONS: dict[str, frozenset[str]] = {
    "A_functional_only": frozenset({"functional"}),
    "B_mapping_only": frozenset({"mapping"}),
    "C_static_only": frozenset({"static"}),
    "C_security_only": frozenset({"security"}),
    "C_static_security_only": frozenset({"static", "security"}),
    "D_combined": frozenset({"functional", "mapping", "static", "security"}),
    "ablation_no_functional": frozenset({"mapping", "static", "security"}),
    "ablation_no_mapping": frozenset({"functional", "static", "security"}),
    "ablation_no_static": frozenset({"functional", "mapping", "security"}),
    "ablation_no_security": frozenset({"functional", "mapping", "static"}),
    "ablation_no_evidence_fusion": frozenset({"functional"}),
}


def _category_names(program: dict[str, Any]) -> list[str]:
    """Return normalized comma-separated synthetic benchmark categories."""
    value = program.get("category", program.get("family", "uncategorized"))
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return ["uncategorized"]


def _read_dataset(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
        dataset = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read dataset {path}: {exc}") from exc
    if not isinstance(dataset, dict) or dataset.get("schema_version") != 1:
        raise ValueError("Dataset must be a schema_version 1 JSON object.")
    programs = dataset.get("programs")
    if not isinstance(programs, list) or not programs:
        raise ValueError("Dataset must contain a non-empty programs list.")
    seen_program_ids: set[str] = set()
    for index, program in enumerate(programs):
        if not isinstance(program, dict):
            raise ValueError(f"programs[{index}] must be an object.")
        program_id = program.get("program_id")
        if not isinstance(program_id, str) or not program_id.strip():
            raise ValueError(f"programs[{index}].program_id must be non-empty.")
        if program_id in seen_program_ids:
            raise ValueError(f"Duplicate program_id: {program_id}")
        seen_program_ids.add(program_id)
        if not isinstance(program.get("source_code"), str):
            raise ValueError(f"{program_id}.source_code must be a string.")
        original_input = program.get("original_input")
        if not isinstance(original_input, str) or not original_input.strip():
            raise ValueError(f"{program_id}.original_input must be non-empty text.")
        requirements = program.get("requirements")
        tests = program.get("test_cases")
        if not isinstance(requirements, list) or not requirements:
            raise ValueError(f"{program_id} must have at least one requirement.")
        if not isinstance(tests, list):
            raise ValueError(f"{program_id}.test_cases must be a list.")
        requirement_ids: set[str] = set()
        for requirement in requirements:
            if not isinstance(requirement, dict):
                raise ValueError(f"{program_id} contains an invalid requirement.")
            requirement_id = requirement.get("requirement_id")
            text = requirement.get("text")
            if (
                not isinstance(requirement_id, str)
                or not requirement_id.strip()
                or requirement_id in requirement_ids
            ):
                raise ValueError(f"{program_id} has a missing or duplicate requirement ID.")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"{program_id}/{requirement_id}.text must be non-empty.")
            requirement_ids.add(requirement_id)
            if requirement.get("ground_truth") not in VERDICT_LABELS:
                raise ValueError(
                    f"{program_id}/{requirement_id} has an invalid ground-truth label.",
                )
            if not isinstance(requirement.get("label_basis"), str) or not isinstance(
                requirement.get("rationale"),
                str,
            ):
                raise ValueError(
                    f"{program_id}/{requirement_id} needs a label basis and rationale.",
                )
            if not isinstance(requirement.get("is_ambiguous", False), bool):
                raise ValueError(
                    f"{program_id}/{requirement_id}.is_ambiguous must be boolean.",
                )
            expected_locations = requirement.get("expected_locations", [])
            if (
                not isinstance(expected_locations, list)
                or any(not isinstance(item, str) or not item.strip() for item in expected_locations)
                or len(expected_locations) != len(set(expected_locations))
            ):
                raise ValueError(
                    f"{program_id}/{requirement_id}.expected_locations must be unique non-empty names.",
                )
            expected_coverage = requirement.get("expected_test_coverage")
            if (
                not isinstance(expected_coverage, dict)
                or expected_coverage.get("status") not in {"COVERED", "UNTESTED"}
                or not isinstance(expected_coverage.get("test_ids"), list)
                or any(not isinstance(item, str) or not item.strip() for item in expected_coverage["test_ids"])
                or len(expected_coverage["test_ids"]) != len(set(expected_coverage["test_ids"]))
            ):
                raise ValueError(
                    f"{program_id}/{requirement_id} has invalid expected test coverage.",
                )
            expected_evidence = requirement.get("expected_evidence")
            if (
                not isinstance(expected_evidence, list)
                or any(
                    not isinstance(item, dict)
                    or not isinstance(item.get("evidence_type"), str)
                    or not item["evidence_type"].strip()
                    for item in expected_evidence
                )
            ):
                raise ValueError(
                    f"{program_id}/{requirement_id}.expected_evidence is invalid.",
                )
            ambiguity = requirement.get("known_ambiguity")
            if (
                not isinstance(ambiguity, dict)
                or not isinstance(ambiguity.get("is_ambiguous"), bool)
                or ambiguity["is_ambiguous"] != requirement.get("is_ambiguous", False)
            ):
                raise ValueError(
                    f"{program_id}/{requirement_id} has invalid ambiguity ground truth.",
                )
            scopes = requirement.get("sub_requirements", [])
            if (
                not isinstance(scopes, list)
                or any(not isinstance(scope, str) or not scope.strip() for scope in scopes)
                or len(scopes) != len(set(scopes))
            ):
                raise ValueError(f"{program_id}/{requirement_id} has invalid sub-requirements.")
        test_ids_by_requirement = {requirement_id: [] for requirement_id in requirement_ids}
        for case in tests:
            if not isinstance(case, dict):
                raise ValueError(f"{program_id} contains an invalid test case.")
            if not isinstance(case.get("test_id"), str) or not case["test_id"].strip():
                raise ValueError(f"{program_id} contains a test without a valid test_id.")
            if not isinstance(case.get("function"), str) or not case["function"].strip():
                raise ValueError(f"{program_id}/{case['test_id']} has no function name.")
            if not isinstance(case.get("args"), list) or "expected" not in case:
                raise ValueError(
                    f"{program_id}/{case['test_id']} needs an args list and expected value.",
                )
            requirement_id = case.get("requirement_id")
            if requirement_id not in requirement_ids:
                raise ValueError(
                    f"{program_id}/{case.get('test_id')} references unknown requirement "
                    f"{requirement_id!r}.",
                )
            test_ids_by_requirement[requirement_id].append(case["test_id"])
            expected_behavior_valid = case.get("expected_behavior_valid")
            if expected_behavior_valid is not None and not isinstance(
                expected_behavior_valid,
                bool,
            ):
                raise ValueError(
                    f"{program_id}/{case['test_id']}.expected_behavior_valid "
                    "must be boolean.",
                )
            scope_id = case.get("sub_requirement_id")
            if scope_id is not None:
                if not isinstance(scope_id, str) or not scope_id.strip():
                    raise ValueError(
                        f"{program_id}/{case['test_id']}.sub_requirement_id "
                        "must be non-empty text.",
                    )
                declared_scopes = next(
                    item.get("sub_requirements", [])
                    for item in requirements
                    if item["requirement_id"] == requirement_id
                )
                if scope_id not in declared_scopes:
                    raise ValueError(
                        f"{program_id}/{case['test_id']} references undeclared "
                        f"sub-requirement {scope_id!r}.",
                    )
        for requirement in requirements:
            requirement_id = requirement["requirement_id"]
            expected_coverage = requirement["expected_test_coverage"]
            expected_test_ids = expected_coverage["test_ids"]
            if (
                expected_test_ids != test_ids_by_requirement[requirement_id]
                or expected_coverage["status"] != (
                    "COVERED" if expected_test_ids else "UNTESTED"
                )
            ):
                raise ValueError(
                    f"{program_id}/{requirement_id} has inconsistent expected test coverage.",
                )
        mapping_cases = program.get("mapping_test_cases", tests)
        if not isinstance(mapping_cases, list):
            raise ValueError(f"{program_id}.mapping_test_cases must be a list.")
        mapping_test_ids: set[str] = set()
        for index, case in enumerate(mapping_cases):
            if not isinstance(case, dict):
                raise ValueError(f"{program_id}.mapping_test_cases[{index}] must be an object.")
            test_id = case.get("test_id", case.get("id"))
            if not isinstance(test_id, str) or not test_id.strip() or test_id in mapping_test_ids:
                raise ValueError(f"{program_id} has a missing or duplicate mapping test ID.")
            mapping_test_ids.add(test_id)
        expected_test_mappings = program.get("test_mapping_ground_truth", [])
        if not isinstance(expected_test_mappings, list):
            raise ValueError(f"{program_id}.test_mapping_ground_truth must be a list.")
        expected_mapping_ids: set[str] = set()
        for item in expected_test_mappings:
            if not isinstance(item, dict):
                raise ValueError(f"{program_id} contains an invalid test mapping annotation.")
            test_id = item.get("test_id")
            requirement_links = item.get("requirement_ids")
            if (
                not isinstance(test_id, str)
                or test_id not in mapping_test_ids
                or test_id in expected_mapping_ids
                or not isinstance(requirement_links, list)
                or any(link not in requirement_ids for link in requirement_links)
                or len(requirement_links) != len(set(requirement_links))
            ):
                raise ValueError(
                    f"{program_id} has an invalid or duplicate test mapping annotation.",
                )
            expected_mapping_ids.add(test_id)
        known_ambiguity = program.get("known_ambiguity")
        known_limitations = program.get("known_limitations")
        if (
            not isinstance(known_ambiguity, list)
            or any(
                not isinstance(item, str) or item not in requirement_ids
                for item in known_ambiguity
            )
            or len(known_ambiguity) != len(set(known_ambiguity))
            or not isinstance(known_limitations, list)
            or any(not isinstance(item, str) or not item.strip() for item in known_limitations)
        ):
            raise ValueError(f"{program_id} has invalid known ambiguity or limitation annotations.")
        annotated_ambiguity = {
            requirement["requirement_id"]
            for requirement in requirements
            if requirement.get("is_ambiguous", False)
        }
        if annotated_ambiguity != set(known_ambiguity):
            raise ValueError(f"{program_id} has inconsistent ambiguity annotations.")
        if expected_mapping_ids != mapping_test_ids:
            raise ValueError(f"{program_id} has incomplete test mapping ground truth.")
        security_label = program.get("security_ground_truth")
        if security_label not in (None, "POSITIVE", "NEGATIVE"):
            raise ValueError(f"{program_id} has an invalid security_ground_truth.")
        if security_label is not None and not isinstance(
            program.get("security_rationale"),
            str,
        ):
            raise ValueError(f"{program_id} needs a security label rationale.")
    return dataset, raw


def _build_requirement_records(program: dict[str, Any]) -> list[dict[str, Any]]:
    source_requirements = program["requirements"]
    extracted = extract_requirements(
        "\n".join(requirement["text"] for requirement in source_requirements),
    )
    expected_ids = [item["requirement_id"] for item in source_requirements]
    extracted_ids = [item.id for item in extracted]
    if extracted_ids != expected_ids:
        raise ValueError(
            f"{program['program_id']}: extracted IDs {extracted_ids!r} "
            f"do not match dataset IDs {expected_ids!r}.",
        )
    records: list[dict[str, Any]] = []
    for extracted_requirement, source_requirement in zip(extracted, source_requirements):
        if extracted_requirement.text != source_requirement["text"]:
            raise ValueError(
                f"{program['program_id']}/{extracted_requirement.id}: "
                "requirement extractor changed the curated text.",
            )
        record = {
            "requirement_id": extracted_requirement.id,
            "description": extracted_requirement.text,
            "index": extracted_requirement.index,
            "ambiguous": extracted_requirement.ambiguous,
        }
        scopes = source_requirement.get("sub_requirements")
        if scopes is not None:
            if (
                not isinstance(scopes, list)
                or not scopes
                or any(not isinstance(scope, str) or not scope.strip() for scope in scopes)
                or len(scopes) != len(set(scopes))
            ):
                raise ValueError(
                    f"{program['program_id']}/{extracted_requirement.id} has invalid scopes.",
                )
            record["sub_requirements"] = scopes
        records.append(record)
    return records


def _redact_paths(value: Any, source_path: Path) -> Any:
    if hasattr(value, "model_dump") and callable(value.model_dump):
        return _redact_paths(value.model_dump(), source_path)
    if isinstance(value, str):
        return value.replace(str(source_path), "submission.py")
    if isinstance(value, dict):
        return {key: _redact_paths(item, source_path) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_paths(item, source_path) for item in value]
    return value


def _timed_call(
    stage: str,
    call: Any,
    measurements: dict[str, float],
) -> Any:
    """Wrap an unchanged pipeline analyzer call to measure its elapsed time."""
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return call(*args, **kwargs)
        finally:
            measurements[stage] += time.perf_counter() - started

    return wrapped


def _mapping_signature(mapping: dict[str, Any]) -> tuple[Any, ...]:
    """Compare mapper semantics while excluding per-run temporary file paths."""
    links = tuple(sorted(
        (
            str(item.get("requirement_id", "")),
            tuple(sorted(
                str(location.get("qualified_name") or location.get("name", ""))
                for location in item.get("locations", [])
                if isinstance(location, dict)
            )),
        )
        for item in mapping.get("mappings", [])
        if isinstance(item, dict)
    ))
    return (
        mapping.get("parsed"),
        links,
        tuple(sorted(map(str, mapping.get("unmapped_requirement_ids", [])))),
    )


def _direct_test_assessments(
    requirements: list[dict[str, Any]],
    test_cases: list[dict[str, Any]],
    functional_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build a transparent direct-test baseline without evidence fusion."""
    result_by_id = {
        str(item.get("test_id")): str(item.get("status", "UNKNOWN"))
        for item in functional_results
        if isinstance(item, dict)
    }
    assessments: list[dict[str, Any]] = []
    for requirement in requirements:
        requirement_id = str(requirement["requirement_id"])
        cases = [
            case for case in test_cases
            if case.get("requirement_id") == requirement_id
            and case.get("expected_behavior_valid", True) is True
        ]
        scopes = requirement.get("sub_requirements", [])
        supporting: list[str] = []
        contradicting: list[str] = []
        if scopes:
            scope_results: list[str] = []
            for scope in scopes:
                scoped_cases = [
                    case for case in cases
                    if case.get("sub_requirement_id") == scope
                ]
                statuses = [result_by_id.get(case["test_id"], "UNKNOWN") for case in scoped_cases]
                if statuses and all(status == "PASSED" for status in statuses):
                    scope_results.append("PASSED")
                    supporting.extend(case["test_id"] for case in scoped_cases)
                elif any(status == "FAILED" for status in statuses):
                    scope_results.append("FAILED")
                    contradicting.extend(
                        case["test_id"] for case in scoped_cases
                        if result_by_id.get(case["test_id"]) == "FAILED"
                    )
                else:
                    scope_results.append("UNKNOWN")
            if all(status == "PASSED" for status in scope_results):
                status = "SATISFIED"
            elif "PASSED" in scope_results and "FAILED" in scope_results:
                status = "PARTIALLY_SATISFIED"
            elif all(status == "FAILED" for status in scope_results):
                status = "NOT_SATISFIED"
            else:
                status = "UNKNOWN"
        elif cases:
            statuses = [result_by_id.get(case["test_id"], "UNKNOWN") for case in cases]
            if any(item == "FAILED" for item in statuses):
                status = "NOT_SATISFIED"
                contradicting = [
                    case["test_id"] for case in cases
                    if result_by_id.get(case["test_id"]) == "FAILED"
                ]
            elif all(item == "PASSED" for item in statuses):
                status = "SATISFIED"
                supporting = [case["test_id"] for case in cases]
            else:
                status = "UNKNOWN"
        else:
            status = "UNKNOWN"
        assessments.append({
            "requirement_id": requirement_id,
            "status": status,
            "supporting_evidence_ids": supporting,
            "contradicting_evidence_ids": contradicting,
            "partially_supporting_evidence_ids": [],
            "insufficient_evidence_ids": [],
        })
    return assessments


def _analyze_program(
    program: dict[str, Any],
    *,
    test_timeout: float,
    security_timeout: float,
) -> dict[str, Any]:
    started = time.perf_counter()
    original_input = program.get(
        "original_input",
        "\n".join(requirement["text"] for requirement in program["requirements"]),
    )
    extraction_started = time.perf_counter()
    extraction = extract_requirements(original_input)
    extraction_seconds = time.perf_counter() - extraction_started
    expected_records = _build_requirement_records(program)
    expected_by_id = {
        item["requirement_id"]: item for item in expected_records
    }
    requirement_records = []
    for requirement in extraction.requirements:
        record = {
            "requirement_id": requirement.requirement_id,
            "description": requirement.atomic_text,
            "index": requirement.index,
            "ambiguous": requirement.is_ambiguous,
        }
        expected = expected_by_id.get(requirement.requirement_id)
        if expected is not None and "sub_requirements" in expected:
            record["sub_requirements"] = expected["sub_requirements"]
        requirement_records.append(record)

    mapping_started = time.perf_counter()
    mapping = map_requirements_to_code(program["source_code"], extraction)
    mapping_seconds = time.perf_counter() - mapping_started
    mapping_cases = program.get("mapping_test_cases", program["test_cases"])
    test_mapping_started = time.perf_counter()
    test_mapping = map_tests_to_requirements_result(
        load_test_cases(mapping_cases),
        extraction,
    ).model_dump()
    test_mapping_seconds = time.perf_counter() - test_mapping_started
    expected_test_mappings = program.get("test_mapping_ground_truth")
    if expected_test_mappings is None:
        expected_test_mappings = [
            {
                "test_id": case["test_id"],
                "requirement_ids": [case["requirement_id"]],
            }
            for case in mapping_cases
            if isinstance(case, dict) and case.get("requirement_id")
        ]
    intelligence_metrics = {
        "extraction": evaluate_extraction(
            original_input,
            program["requirements"],
            [item.model_dump() for item in extraction.requirements],
        ),
        "code_mapping": evaluate_code_mapping(program["requirements"], mapping),
        "test_mapping": evaluate_test_mapping(
            program["requirements"],
            expected_test_mappings,
            test_mapping,
        ),
    }
    with tempfile.TemporaryDirectory(prefix="trustcode-eval-") as workdir:
        root = Path(workdir)
        source_path = root / "submission.py"
        report_dir = root / "reports"
        source_path.write_text(program["source_code"], encoding="utf-8")
        pipeline_started = time.perf_counter()
        analyzer_timings = {
            "functional_analyzer_seconds": 0.0,
            "static_analysis_seconds": 0.0,
            "security_analysis_seconds": 0.0,
        }
        with (
            patch.object(
                pipeline_module.test_runner,
                "run_tests",
                _timed_call(
                    "functional_analyzer_seconds",
                    pipeline_module.test_runner.run_tests,
                    analyzer_timings,
                ),
            ),
            patch.object(
                pipeline_module.static_analyzer,
                "analyze_source",
                _timed_call(
                    "static_analysis_seconds",
                    pipeline_module.static_analyzer.analyze_source,
                    analyzer_timings,
                ),
            ),
            patch.object(
                pipeline_module.security_analyzer,
                "analyze_source",
                _timed_call(
                    "security_analysis_seconds",
                    pipeline_module.security_analyzer.analyze_source,
                    analyzer_timings,
                ),
            ),
        ):
            pipeline = run_pipeline(
                source_file=source_path,
                requirements=requirement_records,
                test_cases=program["test_cases"],
                run_id=f"EVAL-{program['program_id']}",
                execution_config={
                    "test_timeout": test_timeout,
                    "security_timeout": security_timeout,
                    "report_dir": report_dir,
                    "project_id": program["program_id"],
                },
            )
        pipeline_seconds = time.perf_counter() - pipeline_started
        raw = pipeline["raw_analyzer_results"]
        functional = raw.get("functional", [])
        static = raw.get("static", [])
        security = raw.get("security", {})
        assessments: dict[str, list[dict[str, Any]]] = {}
        evidence_by_configuration: dict[str, list[dict[str, Any]]] = {}

        for configuration, enabled_sources in CONFIGURATIONS.items():
            if configuration == "B_mapping_only":
                evidence: list[dict[str, Any]] = []
            elif configuration == "ablation_no_evidence_fusion":
                evidence = normalize_evidence(
                    functional_results=functional,
                    static_findings=[],
                    security_findings={},
                )
            else:
                evidence = normalize_evidence(
                    functional_results=(
                        functional if "functional" in enabled_sources else []
                    ),
                    static_findings=static if "static" in enabled_sources else [],
                    security_findings=security if "security" in enabled_sources else {},
                )
            prediction = (
                _direct_test_assessments(
                    requirement_records,
                    program["test_cases"],
                    functional,
                )
                if configuration == "ablation_no_evidence_fusion"
                else assess_requirements(requirement_records, evidence)
            )
            if configuration == "D_combined":
                if prediction != pipeline["requirement_assessments"]:
                    raise RuntimeError(
                        f"{program['program_id']}: combined assessment differs "
                        "from run_pipeline output.",
                    )
                evidence = pipeline["normalized_evidence"]
            assessments[configuration] = prediction
            evidence_by_configuration[configuration] = evidence

        if _mapping_signature(mapping) != _mapping_signature(
            pipeline["requirement_mappings"]
        ):
            raise RuntimeError(
                f"{program['program_id']}: standalone mapper differs from pipeline output.",
            )

        functional_execution_seconds = sum(
            float(item.get("execution_duration_seconds", 0.0))
            for item in functional
            if isinstance(item, dict)
            and isinstance(item.get("execution_duration_seconds", 0.0), (int, float))
        )

        return {
            "program_id": program["program_id"],
            "family": program["family"],
            "variant": program["variant"],
            "ground_truth": [
                {
                    "requirement_id": requirement["requirement_id"],
                    "status": requirement["ground_truth"],
                    "label_basis": requirement["label_basis"],
                    "rationale": requirement["rationale"],
                }
                for requirement in program["requirements"]
            ],
            "extraction_predictions": [
                item.model_dump() for item in extraction.requirements
            ],
            "predictions": {
                configuration: [
                    {
                        "requirement_id": assessment["requirement_id"],
                        "status": assessment["status"],
                        "evidence_ids": [
                            *assessment["supporting_evidence_ids"],
                            *assessment["contradicting_evidence_ids"],
                            *assessment["partially_supporting_evidence_ids"],
                            *assessment["insufficient_evidence_ids"],
                        ],
                    }
                    for assessment in assessments[configuration]
                ]
                for configuration in CONFIGURATIONS
            },
            "evidence_counts": {
                configuration: len(evidence_by_configuration[configuration])
                for configuration in CONFIGURATIONS
            },
            "requirement_mappings": mapping,
            "test_mappings": test_mapping,
            "intelligence_metrics": intelligence_metrics,
            "timings": {
                "extraction_seconds": extraction_seconds,
                "code_mapping_seconds": mapping_seconds,
                "test_mapping_seconds": test_mapping_seconds,
                **analyzer_timings,
                "pipeline_seconds": max(0.0, pipeline_seconds),
                "functional_execution_seconds": functional_execution_seconds,
                "total_seconds": time.perf_counter() - started,
            },
            "analyzer_summaries": pipeline["analyzer_summaries"],
            "raw_analyzer_results": _redact_paths(raw, source_path),
            "normalized_evidence": _redact_paths(
                pipeline["normalized_evidence"],
                source_path,
            ),
            "errors": pipeline["errors"],
            "warnings": pipeline["warnings"],
            "security_ground_truth": program.get("security_ground_truth"),
            "security_rationale": program.get("security_rationale"),
        }


def _aggregate(
    dataset: dict[str, Any],
    analyzed_programs: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    requirements_by_program = {
        program["program_id"]: program["requirements"]
        for program in dataset["programs"]
    }
    aggregate: dict[str, Any] = {}
    rows_by_configuration: dict[str, list[dict[str, Any]]] = {
        name: [] for name in CONFIGURATIONS
    }
    for analyzed in analyzed_programs:
        program_id = analyzed["program_id"]
        requirements = requirements_by_program[program_id]
        gt_by_id = {
            item["requirement_id"]: item for item in analyzed["ground_truth"]
        }
        mapping = analyzed["requirement_mappings"]
        mapped_ids = {
            item["requirement_id"]
            for item in mapping.get("mappings", [])
            if item.get("locations")
        }
        for configuration, prediction_records in analyzed["predictions"].items():
            predictions_by_id = {
                item["requirement_id"]: item
                for item in prediction_records
            }
            for requirement in requirements:
                requirement_id = requirement["requirement_id"]
                prediction = predictions_by_id.get(
                    requirement_id,
                    {"status": "UNKNOWN", "evidence_ids": []},
                )
                rows_by_configuration[configuration].append(
                    {
                        "program_id": program_id,
                        "requirement_id": requirement_id,
                        "ground_truth": gt_by_id[requirement_id]["status"],
                        "prediction": prediction["status"],
                        "has_mapped_evidence": bool(prediction["evidence_ids"]),
                        "has_code_mapping": requirement_id in mapped_ids,
                    },
                )

    program_count = len(analyzed_programs)
    requirement_count = sum(len(program["requirements"]) for program in dataset["programs"])
    for configuration, rows in rows_by_configuration.items():
        enabled = CONFIGURATIONS[configuration]
        mapped_count = (
            sum(row["has_code_mapping"] for row in rows)
            if "mapping" in enabled
            else 0
        )
        aggregate[configuration] = calculate_verdict_metrics(
            [row["ground_truth"] for row in rows],
            [row["prediction"] for row in rows],
            evidence_coverage_count=sum(row["has_mapped_evidence"] for row in rows),
            mapping_coverage_count=mapped_count,
        )
    ground_truth_distribution = Counter(
        requirement["ground_truth"]
        for program in dataset["programs"]
        for requirement in program["requirements"]
    )
    aggregate["dataset_summary"] = {
        "program_count": program_count,
        "requirement_count": requirement_count,
        "category_counts": dict(sorted(Counter(
            category
            for program in dataset["programs"]
            for category in _category_names(program)
        ).items())),
        "program_families": dict(sorted(Counter(
            program["family"] for program in dataset["programs"]
        ).items())),
        "ground_truth_distribution": dict(sorted(ground_truth_distribution.items())),
    }
    security_labels: list[str] = []
    security_predictions: list[str] = []
    security_excluded: list[str] = []
    security_observations: list[dict[str, Any]] = []
    for program, analyzed in zip(dataset["programs"], analyzed_programs):
        truth = program.get("security_ground_truth")
        if truth is None:
            continue
        security_summary = analyzed["analyzer_summaries"].get("security", {})
        raw_security = analyzed["raw_analyzer_results"].get("security", {})
        if security_summary.get("status") != "COMPLETED":
            security_excluded.append(program["program_id"])
            prediction = None
        else:
            findings = raw_security.get("findings", [])
            prediction = "POSITIVE" if findings else "NEGATIVE"
            security_labels.append(truth)
            security_predictions.append(prediction)
        security_observations.append(
            {
                "program_id": program["program_id"],
                "ground_truth": truth,
                "prediction": prediction,
                "tool_status": security_summary.get("status", "UNKNOWN"),
                "finding_count": len(raw_security.get("findings", [])),
                "rule_ids": sorted({
                    str(item.get("rule_id", item.get("test_id")))
                    for item in raw_security.get("findings", [])
                    if isinstance(item, dict)
                    and item.get("rule_id", item.get("test_id")) is not None
                }),
            },
        )
    security_metrics = (
        calculate_binary_metrics(
            security_labels,
            security_predictions,
            positive_label="POSITIVE",
        )
        if security_labels
        else {"sample_count": 0, "accuracy": None}
    )
    aggregate["security_detection"] = {
        **security_metrics,
        "excluded_program_ids": security_excluded,
        "observations": security_observations,
        "interpretation": (
            "Program-level detection of the planted benchmark pattern by Bandit; "
            "not a general security assessment."
        ),
    }
    return aggregate, [
        row
        for configuration_rows in rows_by_configuration.values()
        for row in configuration_rows
    ]


def _aggregate_counts(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Micro-aggregate binary TP/FP/FN records with documented denominators."""
    true_positive = sum(int(item.get("true_positive", 0)) for item in records)
    false_positive = sum(int(item.get("false_positive", 0)) for item in records)
    false_negative = sum(int(item.get("false_negative", 0)) for item in records)
    precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else None
    recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else 0.0
    )
    return {
        "expected_positive_count": true_positive + false_negative,
        "predicted_positive_count": true_positive + false_positive,
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "f1": round(f1, 4),
    }


def _percentile_95(values: list[float]) -> float | None:
    """Return nearest-rank p95 only when the sample has at least 20 entries."""
    if len(values) < 20:
        return None
    ordered = sorted(values)
    rank = max(1, int(0.95 * len(ordered) + 0.999999))
    return round(ordered[min(rank - 1, len(ordered) - 1)], 6)


def _aggregate_intelligence(
    analyzed_programs: list[dict[str, Any]],
    *,
    peak_traced_python_bytes: int | None,
) -> dict[str, Any]:
    """Aggregate extraction, mapping, test coverage, and runtime measurements."""
    per_program = [item["intelligence_metrics"] for item in analyzed_programs]
    extraction = [item["extraction"] for item in per_program]
    atomic = aggregate_prf([item["atomic_requirements"] for item in extraction])
    ambiguity = _aggregate_counts([item["ambiguity"] for item in extraction])
    id_prediction_count = sum(
        item["requirement_ids"]["prediction_count"] for item in extraction
    )
    id_unique_count = sum(
        item["requirement_ids"]["unique_count"] for item in extraction
    )
    aligned_id_count = sum(
        item["requirement_ids"]["aligned_count"] for item in extraction
    )
    preserved_count = sum(
        item["original_wording_preservation"]["preserved_count"]
        for item in extraction
    )
    code_mapping = [item["code_mapping"] for item in per_program]
    test_mapping = [item["test_mapping"] for item in per_program]
    timings = [item["timings"] for item in analyzed_programs]
    stage_names = (
        "extraction_seconds",
        "code_mapping_seconds",
        "test_mapping_seconds",
        "functional_analyzer_seconds",
        "static_analysis_seconds",
        "security_analysis_seconds",
        "pipeline_seconds",
        "functional_execution_seconds",
        "total_seconds",
    )
    stage_times: dict[str, Any] = {}
    for name in stage_names:
        values = [float(item[name]) for item in timings]
        stage_times[name] = {
            "sample_count": len(values),
            "average": round(sum(values) / len(values), 6) if values else None,
            "median": round(statistics.median(values), 6) if values else None,
            "p95": _percentile_95(values),
            "p95_minimum_sample_count": 20,
        }

    functional_results = [
        result
        for program in analyzed_programs
        for result in program["raw_analyzer_results"].get("functional", [])
        if isinstance(result, dict)
    ]
    status_counts = Counter(str(item.get("status", "UNKNOWN")) for item in functional_results)
    pipeline_errors = sum(bool(program.get("errors")) for program in analyzed_programs)
    link_metric = aggregate_prf([item["candidate_links"] for item in code_mapping])
    unmapped_metric = aggregate_prf(
        [item["unmapped_requirement_detection"] for item in code_mapping]
    )
    test_link_metric = aggregate_prf(
        [item["test_requirement_links"] for item in test_mapping]
    )
    untested_metric = aggregate_prf(
        [item["untested_requirement_detection"] for item in test_mapping]
    )
    return {
        "sample_count": len(analyzed_programs),
        "requirement_extraction": {
            "atomic_requirement_matching": atomic,
            "ambiguity_detection": ambiguity,
            "requirement_id_uniqueness": {
                "prediction_count": id_prediction_count,
                "unique_count": id_unique_count,
                "duplicate_count": id_prediction_count - id_unique_count,
                "unique_rate": round(id_unique_count / id_prediction_count, 4)
                if id_prediction_count
                else None,
                "aligned_id_count": aligned_id_count,
            },
            "original_wording_preservation": {
                "preserved_count": preserved_count,
                "prediction_count": id_prediction_count,
                "rate": round(preserved_count / id_prediction_count, 4)
                if id_prediction_count
                else None,
            },
        },
        "requirement_to_code_mapping": {
            "candidate_links": link_metric,
            "unmapped_requirement_detection": unmapped_metric,
            "mapping_coverage": {
                "requirement_count": sum(
                    item["mapping_coverage"]["requirement_count"] for item in code_mapping
                ),
                "expected_mapped_count": sum(
                    item["mapping_coverage"]["expected_mapped_count"] for item in code_mapping
                ),
                "predicted_mapped_count": sum(
                    item["mapping_coverage"]["mapped_count"] for item in code_mapping
                ),
            },
            "interpretation": "Candidate locations are navigation hints, not implementation proof.",
        },
        "test_to_requirement_mapping": {
            "test_requirement_links": test_link_metric,
            "untested_requirement_detection": untested_metric,
            "requirement_coverage": {
                "requirement_count": sum(
                    item["requirement_coverage"]["requirement_count"] for item in test_mapping
                ),
                "expected_tested_count": sum(
                    item["requirement_coverage"]["expected_tested_count"] for item in test_mapping
                ),
                "predicted_tested_count": sum(
                    item["requirement_coverage"]["predicted_tested_count"] for item in test_mapping
                ),
            },
        },
        "runtime": {
            "stage_times_by_program": stage_times,
            "memory": {
                "peak_traced_python_bytes": peak_traced_python_bytes,
                "scope": "runner Python allocations only; excludes worker processes and OS memory",
            },
            "functional_test_counts": {
                "sample_count": len(functional_results),
                "status_counts": dict(sorted(status_counts.items())),
                "success_count": status_counts.get("PASSED", 0),
                "error_count": status_counts.get("ERROR", 0),
                "timeout_count": status_counts.get("TIMEOUT", 0),
                "not_run_count": status_counts.get("NOT_RUN", 0),
                "success_rate": round(status_counts.get("PASSED", 0) / len(functional_results), 4)
                if functional_results
                else None,
                "error_rate": round(status_counts.get("ERROR", 0) / len(functional_results), 4)
                if functional_results
                else None,
                "timeout_rate": round(status_counts.get("TIMEOUT", 0) / len(functional_results), 4)
                if functional_results
                else None,
            },
            "program_error_count": pipeline_errors,
            "program_error_rate": round(pipeline_errors / len(analyzed_programs), 4)
            if analyzed_programs
            else None,
        },
    }


def _git_metadata() -> dict[str, Any]:
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return {"revision": None, "working_tree_dirty": None}
    return {"revision": revision, "working_tree_dirty": dirty}


def _package_version(package: str) -> str | None:
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def _percent(value: Any) -> str:
    return "N/A" if value is None else f"{value * 100:.1f}%"


def _markdown_report(
    dataset: dict[str, Any],
    aggregate: dict[str, Any],
    analyzed_programs: list[dict[str, Any]],
    metadata: dict[str, Any],
) -> str:
    configuration_names = list(CONFIGURATIONS)
    lines = [
        "# TrustCode benchmark results",
        "",
        "> Exploratory results on a small, synthetic, hand-curated dataset. "
        "These results do not establish superiority or generalize to arbitrary software.",
        "",
        "## Dataset and run",
        "",
        f"- Dataset: {dataset['dataset_name']} v{dataset['dataset_version']}",
        f"- Programs: {aggregate['dataset_summary']['program_count']}",
        f"- Requirement instances: {aggregate['dataset_summary']['requirement_count']}",
        f"- Categories: `{aggregate['dataset_summary']['category_counts']}`",
        f"- Dataset SHA-256: `{metadata['dataset_sha256']}`",
        f"- Python: `{metadata['versions']['python']}` ({metadata['versions']['platform']})",
        f"- Bandit: `{metadata['versions']['bandit'] or 'unavailable'}`",
        f"- FastAPI: `{metadata['versions']['fastapi'] or 'unavailable'}`",
        f"- Git revision: `{metadata['git']['revision'] or 'unavailable'}` "
        f"(working tree dirty: `{metadata['git']['working_tree_dirty']}`)",
        f"- Functional timeout: {metadata['configuration']['test_timeout_seconds']} s; "
        f"Bandit timeout: {metadata['configuration']['security_timeout_seconds']} s",
        "",
        "## Requirement verdict metrics",
        "",
        "| Configuration | Accuracy | Macro P | Macro R | Macro F1 | Weighted F1 | Macro FPR | Macro FNR | SAT precision | SAT recall | SAT FPR | SAT FNR | False assurance (n/denom, rate) | Classified coverage | Evidence coverage | Mapping coverage |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in configuration_names:
        metric = aggregate[name]
        positive = metric["satisfied_vs_rest"]
        false_assurance = metric["false_assurance"]
        lines.append(
            f"| {name} | {_percent(metric['accuracy'])} | "
            f"{_percent(metric['macro_precision'])} | "
            f"{_percent(metric['macro_recall'])} | {_percent(metric['macro_f1'])} | "
            f"{_percent(metric['weighted_f1'])} | "
            f"{_percent(metric['macro_false_positive_rate'])} | "
            f"{_percent(metric['macro_false_negative_rate'])} | "
            f"{_percent(positive['precision'])} | {_percent(positive['recall'])} | "
            f"{_percent(positive['false_positive_rate'])} | "
            f"{_percent(positive['false_negative_rate'])} | "
            f"{false_assurance['incorrectly_declared_satisfied_count']}/"
            f"{false_assurance['denominator_count']} "
            f"({_percent(false_assurance['rate'])}) | "
            f"{_percent(metric['classification_coverage'])} | "
            f"{_percent(metric['evidence_coverage'])} | "
            f"{_percent(metric['mapping_coverage'])} |"
        )
    lines.extend([
        "",
        "Macro metrics use the four verdict classes with one-vs-rest counts; "
        "undefined per-class precision/recall contributes zero to the macro average. "
        "Macro FPR/FNR average one-vs-rest class rates, treating undefined rates as zero. "
        "SAT FPR/FNR treat `SATISFIED` as positive and the other three labels as negative. "
        "False-assurance rate is the number predicted SATISFIED among ground-truth non-SATISFIED "
        "requirements divided by the count of all ground-truth non-SATISFIED requirements. "
        "Classification coverage is the share predicted other than `UNKNOWN`; evidence "
        "coverage is the share with explicitly requirement-mapped normalized evidence. "
        "Mapping coverage is AST keyword-to-location coverage and is not correctness evidence.",
        "",
        "## Requirement extraction and mapping",
        "",
    ])
    intelligence = aggregate["intelligence_and_runtime"]
    extraction = intelligence["requirement_extraction"]
    extraction_metric = extraction["atomic_requirement_matching"]
    ambiguity_metric = extraction["ambiguity_detection"]
    code_metric = intelligence["requirement_to_code_mapping"]
    test_metric = intelligence["test_to_requirement_mapping"]
    lines.extend([
        f"- Atomic requirement matching: {extraction_metric['true_positive']} matched out of "
        f"{extraction_metric['expected_count']} expected and {extraction_metric['prediction_count']} predicted; "
        f"precision / recall / F1 = {_percent(extraction_metric['precision'])} / "
        f"{_percent(extraction_metric['recall'])} / {_percent(extraction_metric['f1'])}.",
        f"- Ambiguity detection: {ambiguity_metric['true_positive']} true positives, "
        f"{ambiguity_metric['false_positive']} false positives, {ambiguity_metric['false_negative']} false negatives; "
        f"F1 = {_percent(ambiguity_metric['f1'])}.",
        f"- IDs unique: {extraction['requirement_id_uniqueness']['unique_count']}/"
        f"{extraction['requirement_id_uniqueness']['prediction_count']}; original input preserved: "
        f"{extraction['original_wording_preservation']['preserved_count']}/"
        f"{extraction['original_wording_preservation']['prediction_count']}.",
        f"- Code candidate links: {code_metric['candidate_links']['true_positive']} matches; "
        f"precision / recall / F1 = {_percent(code_metric['candidate_links']['precision'])} / "
        f"{_percent(code_metric['candidate_links']['recall'])} / {_percent(code_metric['candidate_links']['f1'])}.",
        f"- Unmapped requirement detection: precision / recall / F1 = "
        f"{_percent(code_metric['unmapped_requirement_detection']['precision'])} / "
        f"{_percent(code_metric['unmapped_requirement_detection']['recall'])} / "
        f"{_percent(code_metric['unmapped_requirement_detection']['f1'])}.",
        f"- Test-to-requirement links: {test_metric['test_requirement_links']['true_positive']} matches; "
        f"precision / recall / F1 = {_percent(test_metric['test_requirement_links']['precision'])} / "
        f"{_percent(test_metric['test_requirement_links']['recall'])} / "
        f"{_percent(test_metric['test_requirement_links']['f1'])}.",
        f"- Untested requirement detection F1: {_percent(test_metric['untested_requirement_detection']['f1'])}.",
        "- Text matching uses one-to-one greedy token-set Jaccard matching with threshold 0.5; "
        "near-threshold pairs are exported for human review. The metric does not establish semantic equivalence.",
        "- Candidate code mapping is assessed against manually recorded qualified names and remains separate from verdict correctness.",
        "",
        "## Runtime and resource observations",
        "",
        "| Stage (per program) | Samples | Average seconds | Median seconds | p95 seconds |",
        "|---|---:|---:|---:|---:|",
    ])
    for name, measurement in intelligence["runtime"]["stage_times_by_program"].items():
        lines.append(
            f"| {name} | {measurement['sample_count']} | "
            f"{measurement['average'] if measurement['average'] is not None else 'N/A'} | "
            f"{measurement['median'] if measurement['median'] is not None else 'N/A'} | "
            f"{measurement['p95'] if measurement['p95'] is not None else 'N/A'} |"
        )
    runtime = intelligence["runtime"]
    functional_counts = runtime["functional_test_counts"]
    lines.extend([
        "",
        f"- Functional worker results: {functional_counts['sample_count']} total; "
        f"{functional_counts['success_count']} passed, {functional_counts['error_count']} errors, "
        f"{functional_counts['timeout_count']} timeouts, {functional_counts['not_run_count']} not run.",
        f"- Program-level errors: {runtime['program_error_count']}/{len(analyzed_programs)}.",
        f"- Peak traced runner memory: {runtime['memory']['peak_traced_python_bytes']} bytes; "
        "child-process and operating-system memory are not included.",
        "- p95 is emitted only with at least 20 program samples; otherwise it is N/A.",
        "- Test execution durations are summed from worker records and reported separately from extraction, mapping, and pipeline time.",
        "",
        "## Confusion matrices",
        "",
        "Rows are ground truth; columns are prediction. Label order: "
        + ", ".join(VERDICT_LABELS),
        "",
    ])
    for name in configuration_names:
        lines.extend([f"### {name}", "", "| Ground truth \\\\ Prediction | " + " | ".join(VERDICT_LABELS) + " |",
                      "|---|" + "---:|" * len(VERDICT_LABELS)])
        matrix = aggregate[name]["confusion_matrix"]["rows_ground_truth_columns_prediction"]
        for actual in VERDICT_LABELS:
            lines.append(
                f"| {actual} | "
                + " | ".join(str(matrix[actual][predicted]) for predicted in VERDICT_LABELS)
                + " |"
            )
        lines.append("")
    lines.extend([
        "## Planted-pattern security detection",
        "",
        f"- Evaluated programs: {aggregate['security_detection']['sample_count']}",
        f"- Accuracy: {_percent(aggregate['security_detection'].get('accuracy'))}",
        f"- Precision / recall / F1: "
        f"{_percent(aggregate['security_detection'].get('precision'))} / "
        f"{_percent(aggregate['security_detection'].get('recall'))} / "
        f"{_percent(aggregate['security_detection'].get('f1'))}",
        "- This is only a tiny, pattern-specific Bandit check; it is not evidence "
        "that a program is secure.",
        "",
        "## Per-program analyzer status",
        "",
        "| Program | Family | Variant | Functional | Static | Security | Mapping | Errors |",
        "|---|---|---|---|---|---|---|---:|",
    ])
    for program in analyzed_programs:
        summaries = program["analyzer_summaries"]
        lines.append(
            f"| {program['program_id']} | {program['family']} | {program['variant']} | "
            f"{summaries.get('functional', {}).get('status', 'UNKNOWN')} | "
            f"{summaries.get('static', {}).get('status', 'UNKNOWN')} | "
            f"{summaries.get('security', {}).get('status', 'UNKNOWN')} | "
            f"{summaries.get('mapping', {}).get('status', 'UNKNOWN')} | "
            f"{len(program['errors'])} |"
        )
    lines.extend([
        "",
        "## Interpretation limits",
        "",
        "- Labels and examples are synthetic and author-curated, not independently adjudicated.",
        "- A source-inspection ground truth is less reproducible than a deterministic oracle and is marked in the dataset.",
        "- The benchmark is small, deliberately balanced around known edge cases, and not sampled from real-world AI-generated code.",
        "- Functional tests use the current worker and are not a complete security sandbox; all benchmark tests are benign and the `eval` source is never executed.",
        "- AST mapping is heuristic navigation metadata. It is not expected to determine a verdict.",
        "- Static/security observations currently have no requirement-level support/contradiction mapping policy, so fusion should not treat them as functional proof.",
        "- UNKNOWN is an explicit abstention, not equivalent to a correct or incorrect implementation unless the dataset's independently assigned label says so.",
        "- No statistical significance or superiority claim is made from this sample.",
        "",
        "## Files",
        "",
        "- `benchmark-results.json`: per-program analyzer output, predictions, and aggregate metrics.",
        "- `benchmark-metrics.csv`: one row per configuration.",
        "- `benchmark-stage-metrics.csv`: extraction, mapping, and runtime measures.",
        "- `benchmark-chart.svg`: verdict accuracy, macro-F1, and classified coverage.",
        "- `benchmark-stage-chart.svg`: extraction and mapping F1 scores.",
        "- `benchmark-runtime-chart.svg`: average measured seconds by stage.",
        "- `benchmark-status-chart.svg`: ground-truth versus combined status counts.",
        "- `benchmark-confusion-matrix.svg`: D_combined confusion counts by class.",
        "- `benchmark-report.html`: standalone report with the embedded charts.",
        "",
    ])
    return "\n".join(lines)


def _metrics_csv(aggregate: dict[str, Any]) -> str:
    columns = [
        "configuration",
        "sample_count",
        "accuracy",
        "macro_precision",
        "macro_recall",
        "macro_f1",
        "weighted_f1",
        "macro_false_positive_rate",
        "macro_false_negative_rate",
        "satisfied_precision",
        "satisfied_recall",
        "satisfied_false_positive_rate",
        "satisfied_false_negative_rate",
        "false_assurance_denominator_count",
        "false_assurance_incorrectly_satisfied_count",
        "false_assurance_rate",
        "classification_coverage",
        "evidence_coverage",
        "mapping_coverage",
    ]
    from io import StringIO

    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    for configuration in CONFIGURATIONS:
        metric = aggregate[configuration]
        positive = metric["satisfied_vs_rest"]
        writer.writerow({
            "configuration": configuration,
            "sample_count": metric["sample_count"],
            "accuracy": metric["accuracy"],
            "macro_precision": metric["macro_precision"],
            "macro_recall": metric["macro_recall"],
            "macro_f1": metric["macro_f1"],
            "weighted_f1": metric["weighted_f1"],
            "macro_false_positive_rate": metric["macro_false_positive_rate"],
            "macro_false_negative_rate": metric["macro_false_negative_rate"],
            "satisfied_precision": positive["precision"],
            "satisfied_recall": positive["recall"],
            "satisfied_false_positive_rate": positive["false_positive_rate"],
            "satisfied_false_negative_rate": positive["false_negative_rate"],
            "false_assurance_denominator_count": metric["false_assurance"]["denominator_count"],
            "false_assurance_incorrectly_satisfied_count": metric["false_assurance"]["incorrectly_declared_satisfied_count"],
            "false_assurance_rate": metric["false_assurance"]["rate"],
            "classification_coverage": metric["classification_coverage"],
            "evidence_coverage": metric["evidence_coverage"],
            "mapping_coverage": metric["mapping_coverage"],
        })
    return buffer.getvalue()


def _stage_metrics_csv(intelligence: dict[str, Any]) -> str:
    """Export extraction, mapping, and stage-timing metrics as long-form CSV."""
    from io import StringIO

    columns = ["category", "metric", "sample_count", "expected_count", "prediction_count", "value"]
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    extraction = intelligence["requirement_extraction"]
    code_mapping = intelligence["requirement_to_code_mapping"]
    test_mapping = intelligence["test_to_requirement_mapping"]
    records = [
        ("extraction", "atomic_precision", extraction["atomic_requirement_matching"]["expected_count"], extraction["atomic_requirement_matching"]["prediction_count"], extraction["atomic_requirement_matching"]["precision"]),
        ("extraction", "atomic_recall", extraction["atomic_requirement_matching"]["expected_count"], extraction["atomic_requirement_matching"]["prediction_count"], extraction["atomic_requirement_matching"]["recall"]),
        ("extraction", "atomic_f1", extraction["atomic_requirement_matching"]["expected_count"], extraction["atomic_requirement_matching"]["prediction_count"], extraction["atomic_requirement_matching"]["f1"]),
        ("extraction", "ambiguity_f1", extraction["ambiguity_detection"]["expected_positive_count"], extraction["ambiguity_detection"]["predicted_positive_count"], extraction["ambiguity_detection"]["f1"]),
        ("code_mapping", "candidate_link_precision", code_mapping["candidate_links"]["expected_count"], code_mapping["candidate_links"]["prediction_count"], code_mapping["candidate_links"]["precision"]),
        ("code_mapping", "candidate_link_recall", code_mapping["candidate_links"]["expected_count"], code_mapping["candidate_links"]["prediction_count"], code_mapping["candidate_links"]["recall"]),
        ("code_mapping", "candidate_link_f1", code_mapping["candidate_links"]["expected_count"], code_mapping["candidate_links"]["prediction_count"], code_mapping["candidate_links"]["f1"]),
        ("test_mapping", "test_link_precision", test_mapping["test_requirement_links"]["expected_count"], test_mapping["test_requirement_links"]["prediction_count"], test_mapping["test_requirement_links"]["precision"]),
        ("test_mapping", "test_link_recall", test_mapping["test_requirement_links"]["expected_count"], test_mapping["test_requirement_links"]["prediction_count"], test_mapping["test_requirement_links"]["recall"]),
        ("test_mapping", "test_link_f1", test_mapping["test_requirement_links"]["expected_count"], test_mapping["test_requirement_links"]["prediction_count"], test_mapping["test_requirement_links"]["f1"]),
    ]
    for category, metric, expected, predicted, value in records:
        writer.writerow({
            "category": category,
            "metric": metric,
            "sample_count": intelligence["sample_count"],
            "expected_count": expected,
            "prediction_count": predicted,
            "value": value,
        })
    for stage, values in intelligence["runtime"]["stage_times_by_program"].items():
        for statistic in ("average", "median", "p95"):
            writer.writerow({
                "category": "runtime_seconds",
                "metric": f"{stage}_{statistic}",
                "sample_count": values["sample_count"],
                "expected_count": "",
                "prediction_count": "",
                "value": values[statistic],
            })
    return buffer.getvalue()


def _chart_svg(aggregate: dict[str, Any]) -> str:
    configurations = list(CONFIGURATIONS)
    measures = (
        ("Accuracy", "accuracy", "#4263eb"),
        ("Macro F1", "macro_f1", "#12a594"),
        ("Classified coverage", "classification_coverage", "#f08c00"),
    )
    chart_width = 1000
    left = 230
    plot_width = 620
    row_height = 42
    top = 70
    height = top + row_height * len(configurations) + 32
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-labelledby="title description" viewBox="0 0 {chart_width} {height}">',
        "<title id=\"title\">TrustCode benchmark metrics by configuration</title>",
        "<desc id=\"description\">Bars show accuracy, macro F1 and non-UNKNOWN classification coverage as percentages.</desc>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for tick in range(0, 101, 20):
        x = left + plot_width * tick / 100
        parts.append(
            f'<line x1="{x:.1f}" y1="45" x2="{x:.1f}" y2="{height - 20}" '
            'stroke="#e5e7eb"/>'
        )
        parts.append(
            f'<text x="{x:.1f}" y="35" text-anchor="middle" '
            'font-family="sans-serif" font-size="12" fill="#475569">'
            f"{tick}%</text>"
        )
    for index, configuration in enumerate(configurations):
        y = top + index * row_height
        parts.append(
            f'<text x="{left - 10}" y="{y + 15}" text-anchor="end" '
            'font-family="sans-serif" font-size="11" fill="#17243a">'
            f"{html.escape(configuration)}</text>"
        )
        metric = aggregate[configuration]
        for offset, (label, key, color) in enumerate(measures):
            value = metric[key]
            fraction = 0 if value is None else value
            bar_y = y + offset * 9
            bar_width = plot_width * fraction
            parts.append(
                f'<rect x="{left}" y="{bar_y}" width="{bar_width:.2f}" height="7" '
                f'rx="2" fill="{color}"><title>{html.escape(label)}: '
                f'{_percent(value)}</title></rect>'
            )
    legend_y = height - 8
    for index, (label, _, color) in enumerate(measures):
        x = left + index * 190
        parts.append(
            f'<rect x="{x}" y="{legend_y - 10}" width="10" height="10" fill="{color}"/>'
            f'<text x="{x + 15}" y="{legend_y}" font-family="sans-serif" '
            f'font-size="11" fill="#334155">{html.escape(label)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _stage_chart_svg(intelligence: dict[str, Any]) -> str:
    extraction = intelligence["requirement_extraction"]
    code_mapping = intelligence["requirement_to_code_mapping"]
    test_mapping = intelligence["test_to_requirement_mapping"]
    measures = [
        ("Atomic requirement extraction", extraction["atomic_requirement_matching"]["f1"]),
        ("Ambiguity detection", extraction["ambiguity_detection"]["f1"]),
        ("Requirement-to-code candidates", code_mapping["candidate_links"]["f1"]),
        ("Test-to-requirement links", test_mapping["test_requirement_links"]["f1"]),
    ]
    width = 840
    left = 260
    plot_width = 500
    top = 65
    row_height = 42
    height = top + row_height * len(measures) + 25
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-labelledby="stage-title stage-description" viewBox="0 0 {width} {height}">',
        '<title id="stage-title">Requirement intelligence stage F1 scores</title>',
        '<desc id="stage-description">Measured micro-F1 scores from the synthetic benchmark.</desc>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for tick in range(0, 101, 20):
        x = left + plot_width * tick / 100
        parts.append(
            f'<line x1="{x:.1f}" y1="40" x2="{x:.1f}" y2="{height - 20}" '
            'stroke="#e5e7eb"/>'
        )
        parts.append(
            f'<text x="{x:.1f}" y="30" text-anchor="middle" '
            'font-family="sans-serif" font-size="12" fill="#475569">'
            f"{tick}%</text>"
        )
    for index, (label, value) in enumerate(measures):
        y = top + index * row_height
        shown = "N/A" if value is None else f"{value * 100:.1f}%"
        fraction = 0 if value is None else value
        parts.append(
            f'<text x="{left - 10}" y="{y + 16}" text-anchor="end" '
            'font-family="sans-serif" font-size="12" fill="#17243a">'
            f"{html.escape(label)}</text>"
        )
        parts.append(
            f'<rect x="{left}" y="{y + 2}" width="{plot_width * fraction:.2f}" '
            f'height="18" rx="3" fill="#4263eb"><title>{html.escape(label)} F1: '
            f'{shown}</title></rect>'
        )
        parts.append(
            f'<text x="{left + plot_width + 12}" y="{y + 16}" '
            'font-family="sans-serif" font-size="12" fill="#334155">'
            f"{shown}</text>"
        )
    parts.append("</svg>")
    return "".join(parts)


def _runtime_chart_svg(intelligence: dict[str, Any]) -> str:
    stages = intelligence["runtime"]["stage_times_by_program"]
    labels = [
        ("Extraction", "extraction_seconds"),
        ("Code mapping", "code_mapping_seconds"),
        ("Test mapping", "test_mapping_seconds"),
        ("Functional analyzer", "functional_analyzer_seconds"),
        ("Static analysis", "static_analysis_seconds"),
        ("Security analysis", "security_analysis_seconds"),
        ("Pipeline", "pipeline_seconds"),
        ("Worker test execution", "functional_execution_seconds"),
        ("Total per program", "total_seconds"),
    ]
    maximum = max(
        (float(stages[key]["average"] or 0) for _, key in labels),
        default=0.0,
    )
    scale_max = maximum * 1.1 if maximum > 0 else 1.0
    width = 840
    left = 260
    plot_width = 500
    top = 55
    row_height = 38
    height = top + row_height * len(labels) + 24
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-labelledby="runtime-title runtime-description" viewBox="0 0 {width} {height}">',
        '<title id="runtime-title">Average benchmark stage runtime in seconds</title>',
        '<desc id="runtime-description">Measured per-program average seconds on the recorded host.</desc>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for tick in range(0, 6):
        value = scale_max * tick / 5
        x = left + plot_width * tick / 5
        parts.append(
            f'<line x1="{x:.1f}" y1="35" x2="{x:.1f}" y2="{height - 18}" '
            'stroke="#e5e7eb"/>'
        )
        parts.append(
            f'<text x="{x:.1f}" y="25" text-anchor="middle" '
            'font-family="sans-serif" font-size="11" fill="#475569">'
            f"{value:.3f}s</text>"
        )
    for index, (label, key) in enumerate(labels):
        value = float(stages[key]["average"] or 0)
        y = top + index * row_height
        parts.append(
            f'<text x="{left - 10}" y="{y + 15}" text-anchor="end" '
            'font-family="sans-serif" font-size="12" fill="#17243a">'
            f"{html.escape(label)}</text>"
        )
        parts.append(
            f'<rect x="{left}" y="{y + 2}" width="{plot_width * value / scale_max:.2f}" '
            f'height="16" rx="3" fill="#12a594"><title>{html.escape(label)} average: '
            f'{value:.6f} seconds</title></rect>'
        )
        parts.append(
            f'<text x="{left + plot_width + 12}" y="{y + 15}" '
            'font-family="sans-serif" font-size="11" fill="#334155">'
            f"{value:.6f}s</text>"
        )
    parts.append("</svg>")
    return "".join(parts)


def _status_chart_svg(aggregate: dict[str, Any]) -> str:
    """Compare ground-truth and full-pipeline status counts for the dataset."""
    matrix = aggregate["D_combined"]["confusion_matrix"][
        "rows_ground_truth_columns_prediction"
    ]
    counts = {
        label: {
            "ground_truth": sum(matrix[label].values()),
            "predicted": sum(matrix[actual][label] for actual in VERDICT_LABELS),
        }
        for label in VERDICT_LABELS
    }
    maximum = max(
        (value for entry in counts.values() for value in entry.values()),
        default=0,
    )
    scale_max = maximum * 1.15 if maximum else 1
    width = 850
    left = 225
    plot_width = 520
    top = 55
    row_height = 46
    height = top + row_height * len(VERDICT_LABELS) + 26
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-labelledby="status-title status-description" viewBox="0 0 {width} {height}">',
        '<title id="status-title">Ground-truth and predicted verification status counts</title>',
        '<desc id="status-description">Grouped bars show the hand-labelled status counts and full pipeline prediction counts.</desc>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for tick in range(0, 6):
        value = scale_max * tick / 5
        x = left + plot_width * tick / 5
        parts.append(
            f'<line x1="{x:.1f}" y1="35" x2="{x:.1f}" y2="{height - 18}" '
            'stroke="#e5e7eb"/>'
        )
        parts.append(
            f'<text x="{x:.1f}" y="25" text-anchor="middle" '
            'font-family="sans-serif" font-size="11" fill="#475569">'
            f"{value:.0f}</text>"
        )
    for index, label in enumerate(VERDICT_LABELS):
        y = top + index * row_height
        parts.append(
            f'<text x="{left - 10}" y="{y + 19}" text-anchor="end" '
            'font-family="sans-serif" font-size="12" fill="#17243a">'
            f"{html.escape(label)}</text>"
        )
        for offset, (key, color, shown_label) in enumerate((
            ("ground_truth", "#4263eb", "Ground truth"),
            ("predicted", "#12a594", "Predicted"),
        )):
            value = counts[label][key]
            bar_y = y + offset * 12
            bar_width = plot_width * value / scale_max
            parts.append(
                f'<rect x="{left}" y="{bar_y}" width="{bar_width:.2f}" height="9" '
                f'rx="2" fill="{color}"><title>{shown_label} {label}: {value}</title></rect>'
            )
    legend_y = height - 6
    for index, (label, color) in enumerate((
        ("Ground truth", "#4263eb"),
        ("D_combined prediction", "#12a594"),
    )):
        x = left + index * 220
        parts.append(
            f'<rect x="{x}" y="{legend_y - 9}" width="10" height="10" fill="{color}"/>'
            f'<text x="{x + 15}" y="{legend_y}" font-family="sans-serif" '
            f'font-size="11" fill="#334155">{html.escape(label)}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _confusion_matrix_svg(aggregate: dict[str, Any], dataset_name: str) -> str:
    """Render D_combined confusion counts as a labelled SVG heatmap."""
    matrix = aggregate["D_combined"]["confusion_matrix"][
        "rows_ground_truth_columns_prediction"
    ]
    aliases = {
        "SATISFIED": "SATISFIED",
        "PARTIALLY_SATISFIED": "PARTIAL",
        "NOT_SATISFIED": "NOT SATISFIED",
        "UNKNOWN": "UNKNOWN",
    }
    values = [matrix[actual][predicted] for actual in VERDICT_LABELS for predicted in VERDICT_LABELS]
    maximum = max(values, default=0)
    left = 180
    top = 110
    cell = 105
    width = left + cell * len(VERDICT_LABELS) + 30
    height = top + cell * len(VERDICT_LABELS) + 30
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-labelledby="matrix-title matrix-description" viewBox="0 0 {width} {height}">',
        f'<title id="matrix-title">D_combined confusion matrix counts for {html.escape(dataset_name)}</title>',
        '<desc id="matrix-description">Rows are ground-truth labels and columns are predictions. Darker blue means more samples.</desc>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="20" y="26" font-family="sans-serif" font-size="16" font-weight="600" fill="#17243a">',
        f"{html.escape(dataset_name)}: D_combined confusion matrix (sample counts)</text>",
        '<text x="20" y="51" font-family="sans-serif" font-size="12" fill="#475569">Rows: ground truth · Columns: prediction</text>',
    ]
    for column, label in enumerate(VERDICT_LABELS):
        x = left + column * cell + cell / 2
        parts.append(
            f'<text x="{x}" y="{top - 14}" text-anchor="middle" '
            'font-family="sans-serif" font-size="10" fill="#17243a">'
            f"{html.escape(aliases[label])}</text>"
        )
    for row, actual in enumerate(VERDICT_LABELS):
        y = top + row * cell
        parts.append(
            f'<text x="{left - 12}" y="{y + cell / 2 + 4}" text-anchor="end" '
            'font-family="sans-serif" font-size="10" fill="#17243a">'
            f"{html.escape(aliases[actual])}</text>"
        )
        for column, predicted in enumerate(VERDICT_LABELS):
            count = matrix[actual][predicted]
            fraction = count / maximum if maximum else 0.0
            red = round(239 - 170 * fraction)
            green = round(246 - 130 * fraction)
            blue = round(255 - 50 * fraction)
            fill = f"#{red:02x}{green:02x}{blue:02x}"
            text_color = "#ffffff" if fraction > 0.62 else "#17243a"
            x = left + column * cell
            parts.append(
                f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" '
                f'fill="{fill}" stroke="#ffffff" stroke-width="3">'
                f'<title>Ground truth {actual}; prediction {predicted}: {count}</title></rect>'
            )
            parts.append(
                f'<text x="{x + cell / 2}" y="{y + cell / 2 + 5}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="15" font-weight="600" fill="{text_color}">'
                f"{count}</text>"
            )
    parts.append("</svg>")
    return "".join(parts)


def _markdown_inline(value: str) -> str:
    escaped = html.escape(value, quote=True)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    return re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)


def _markdown_html(markdown: str) -> str:
    lines = markdown.splitlines()
    rendered: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading:
            level = len(heading.group(1))
            rendered.append(
                f"<h{level}>{_markdown_inline(heading.group(2))}</h{level}>",
            )
            index += 1
            continue
        if line.startswith("|") and index + 1 < len(lines) and re.match(
            r"^\|\s*:?-{3,}",
            lines[index + 1],
        ):
            table_lines = [line]
            index += 2
            while index < len(lines) and lines[index].startswith("|"):
                table_lines.append(lines[index])
                index += 1
            cells = [
                [cell.strip() for cell in row.strip().strip("|").split("|")]
                for row in table_lines
            ]
            headings = cells[0]
            header_html = "".join(
                f"<th>{_markdown_inline(cell)}</th>" for cell in headings
            )
            body_html = "".join(
                "<tr>"
                + "".join(
                    f"<td>{_markdown_inline(cell)}</td>"
                    for cell in row[:len(headings)]
                )
                + "</tr>"
                for row in cells[1:]
            )
            rendered.append(
                '<div class="table-wrap"><table><thead><tr>'
                + header_html
                + "</tr></thead><tbody>"
                + body_html
                + "</tbody></table></div>",
            )
            continue
        if line.startswith("- "):
            items = []
            while index < len(lines) and lines[index].startswith("- "):
                items.append(f"<li>{_markdown_inline(lines[index][2:])}</li>")
                index += 1
            rendered.append("<ul>" + "".join(items) + "</ul>")
            continue
        if line.startswith("> "):
            rendered.append(
                f'<p class="notice">{_markdown_inline(line[2:])}</p>',
            )
            index += 1
            continue
        paragraph = [line]
        index += 1
        while (
            index < len(lines)
            and lines[index].strip()
            and not lines[index].startswith(("#", "|", "- ", "> "))
        ):
            paragraph.append(lines[index])
            index += 1
        rendered.append(
            f"<p>{_markdown_inline(' '.join(paragraph))}</p>",
        )
    return "".join(rendered)


def _html_report(
    markdown: str,
    chart_svg: str,
    stage_chart_svg: str,
    runtime_chart_svg: str,
    status_chart_svg: str,
    confusion_chart_svg: str,
) -> str:
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>TrustCode benchmark report</title>"
        "<style>body{max-width:1180px;margin:32px auto;padding:0 20px;"
        "font:14px/1.6 system-ui,sans-serif;color:#17243a}h1,h2,h3{line-height:1.2}"
        ".table-wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;margin:12px 0}"
        "th,td{border:1px solid #dce4ee;"
        "padding:7px;text-align:left}th{background:#f3f6fa}pre{white-space:pre-wrap}"
        "code{background:#f3f6fa;padding:1px 3px;border-radius:3px}"
        "svg{width:100%;height:auto}.notice{padding:12px;background:#fff7e6;border-left:4px solid #f08c00}"
        "@media print{body{margin:0;max-width:none}.table-wrap{overflow:visible}}</style>"
        "</head><body><p class=\"notice\">Experimental report; small synthetic benchmark only. "
        "Do not interpret as evidence of general superiority.</p>"
        + chart_svg
        + '<h2>Measured requirement intelligence metrics</h2>'
        + stage_chart_svg
        + '<h2>Measured average runtime</h2>'
        + runtime_chart_svg
        + '<h2>Ground-truth and predicted status counts</h2>'
        + status_chart_svg
        + '<h2>D_combined confusion matrix</h2>'
        + confusion_chart_svg
        + f"<main>{_markdown_html(markdown)}</main></body></html>"
    )


def run_benchmark(
    *,
    dataset_path: Path = DEFAULT_DATASET,
    output_dir: Path = DEFAULT_OUTPUT,
    test_timeout: float = 3.0,
    security_timeout: float = 30.0,
) -> dict[str, Any]:
    """Execute every dataset program and write machine/human-readable outputs."""
    for name, value in (
        ("test_timeout", test_timeout),
        ("security_timeout", security_timeout),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"{name} must be a positive number.")
    dataset_path = dataset_path.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    dataset, raw_dataset = _read_dataset(dataset_path)
    tracemalloc.start()
    try:
        analyzed_programs = [
            _analyze_program(
                program,
                test_timeout=float(test_timeout),
                security_timeout=float(security_timeout),
            )
            for program in dataset["programs"]
        ]
        peak_traced_python_bytes = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    aggregate, _ = _aggregate(dataset, analyzed_programs)
    aggregate["intelligence_and_runtime"] = _aggregate_intelligence(
        analyzed_programs,
        peak_traced_python_bytes=peak_traced_python_bytes,
    )
    bandit_versions = sorted({
        security.get("source_tool_version")
        for program in analyzed_programs
        for security in [program["raw_analyzer_results"].get("security", {})]
        if isinstance(security.get("source_tool_version"), str)
    })
    git = _git_metadata()
    metadata = {
        "dataset_path": str(dataset_path),
        "dataset_sha256": hashlib.sha256(raw_dataset).hexdigest(),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "git": git,
        "versions": {
            "python": platform.python_version(),
            "python_implementation": platform.python_implementation(),
            "platform": platform.platform(),
            "processor": platform.processor() or platform.machine(),
            "logical_cpu_count": os.cpu_count(),
            "trustcode": "working-tree source; no package version declared",
            "git_revision": git.get("revision"),
            "bandit": ", ".join(bandit_versions) if bandit_versions else None,
            "fastapi": _package_version("fastapi"),
            "httpx": _package_version("httpx"),
            "uvicorn": _package_version("uvicorn"),
            "pydantic": _package_version("pydantic"),
            "pytest": _package_version("pytest"),
        },
        "configuration": {
            "test_timeout_seconds": float(test_timeout),
            "security_timeout_seconds": float(security_timeout),
            "functional_test_execution": "TrustCode worker process",
            "static_analysis": "TrustCode AST structural analyzer",
            "security_analysis": "TrustCode Bandit adapter",
            "evidence_fusion": "TrustCode normalize_evidence + assess_requirements",
            "network_access_by_harness": "not used",
        },
    }
    result = {
        "schema_version": 1,
        "dataset": {
            "name": dataset["dataset_name"],
            "version": dataset["dataset_version"],
            "sha256": metadata["dataset_sha256"],
            "program_count": len(dataset["programs"]),
            "category_counts": aggregate["dataset_summary"]["category_counts"],
            "requirement_count": sum(
                len(program["requirements"]) for program in dataset["programs"]
            ),
            "ground_truth_labeling": "author-curated; basis and rationale retained per requirement",
        },
        "metadata": metadata,
        "aggregate": aggregate,
        "configurations": list(CONFIGURATIONS),
        "program_results": analyzed_programs,
    }
    markdown = _markdown_report(dataset, aggregate, analyzed_programs, metadata)
    chart = _chart_svg(aggregate)
    stage_chart = _stage_chart_svg(aggregate["intelligence_and_runtime"])
    runtime_chart = _runtime_chart_svg(aggregate["intelligence_and_runtime"])
    status_chart = _status_chart_svg(aggregate)
    confusion_chart = _confusion_matrix_svg(aggregate, dataset["dataset_name"])
    (output_dir / "benchmark-results.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (output_dir / "benchmark-metrics.csv").write_text(
        _metrics_csv(aggregate),
        encoding="utf-8",
        newline="",
    )
    (output_dir / "benchmark-stage-metrics.csv").write_text(
        _stage_metrics_csv(aggregate["intelligence_and_runtime"]),
        encoding="utf-8",
        newline="",
    )
    (output_dir / "benchmark-report.md").write_text(markdown, encoding="utf-8")
    (output_dir / "benchmark-chart.svg").write_text(chart, encoding="utf-8")
    (output_dir / "benchmark-stage-chart.svg").write_text(
        stage_chart,
        encoding="utf-8",
    )
    (output_dir / "benchmark-runtime-chart.svg").write_text(
        runtime_chart,
        encoding="utf-8",
    )
    (output_dir / "benchmark-status-chart.svg").write_text(
        status_chart,
        encoding="utf-8",
    )
    (output_dir / "benchmark-confusion-matrix.svg").write_text(
        confusion_chart,
        encoding="utf-8",
    )
    (output_dir / "benchmark-report.html").write_text(
        _html_report(
            markdown,
            chart,
            stage_chart,
            runtime_chart,
            status_chart,
            confusion_chart,
        ),
        encoding="utf-8",
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--test-timeout", type=float, default=3.0)
    parser.add_argument("--security-timeout", type=float, default=30.0)
    arguments = parser.parse_args()
    try:
        result = run_benchmark(
            dataset_path=arguments.dataset,
            output_dir=arguments.output_dir,
            test_timeout=arguments.test_timeout,
            security_timeout=arguments.security_timeout,
        )
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        parser.exit(2, f"Evaluation failed: {type(exc).__name__}: {exc}\n")
    print(
        f"Evaluated {result['dataset']['program_count']} programs and "
        f"{result['dataset']['requirement_count']} requirements. "
        f"Results: {arguments.output_dir.resolve()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
