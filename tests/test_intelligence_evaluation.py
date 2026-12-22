"""Tests for extraction, mapping, and runtime benchmark evaluation metrics."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evaluation.intelligence import (
    evaluate_code_mapping,
    evaluate_extraction,
    evaluate_test_mapping,
)
from evaluation.metrics import calculate_verdict_metrics
from evaluation.run_benchmark import (
    DEFAULT_DATASET,
    _direct_test_assessments,
    _percentile_95,
    _read_dataset,
)


def test_extraction_matching_reports_precision_recall_ids_and_ambiguity() -> None:
    result = evaluate_extraction(
        "Return values in descending order.",
        [
            {
                "requirement_id": "REQ-001",
                "text": "Return values in descending order.",
                "is_ambiguous": True,
            },
        ],
        [
            {
                "requirement_id": "REQ-001",
                "atomic_text": "Return values descending.",
                "original_text": "Return values in descending order.",
                "is_ambiguous": False,
            },
        ],
    )

    assert result["atomic_requirements"]["precision"] == 1.0
    assert result["atomic_requirements"]["recall"] == 1.0
    assert result["requirement_ids"]["unique"] is True
    assert result["requirement_ids"]["aligned_count"] == 1
    assert result["original_wording_preservation"]["rate"] == 1.0
    assert result["ambiguity"]["false_negative"] == 1
    assert result["ambiguity"]["f1"] == 0.0


def test_extraction_text_matching_marks_near_threshold_pairs_for_review() -> None:
    result = evaluate_extraction(
        "The account must reject invalid tokens.",
        [{"requirement_id": "REQ-001", "text": "The account must reject invalid tokens now."}],
        [{"requirement_id": "REQ-001", "atomic_text": "Reject account invalid."}],
    )

    assert result["matching"]["method"].startswith("one-to-one token-set Jaccard")
    assert len(result["matching"]["uncertain_candidates_for_review"]) == 1


def test_code_mapping_metrics_separate_candidates_from_unmapped_requirements() -> None:
    metrics = evaluate_code_mapping(
        [
            {"requirement_id": "REQ-001", "expected_locations": ["calculate_total"]},
            {"requirement_id": "REQ-002", "expected_locations": []},
        ],
        {
            "mappings": [
                {
                    "requirement_id": "REQ-001",
                    "locations": [{"qualified_name": "calculate_total"}],
                },
            ],
            "unmapped_requirement_ids": ["REQ-002"],
        },
    )

    assert metrics["candidate_links"]["f1"] == 1.0
    assert metrics["unmapped_requirement_detection"]["f1"] == 1.0
    assert metrics["mapping_coverage"] == {
        "requirement_count": 2,
        "mapped_count": 1,
        "expected_mapped_count": 1,
    }


def test_test_mapping_detects_untested_requirements() -> None:
    metrics = evaluate_test_mapping(
        [
            {"requirement_id": "REQ-001"},
            {"requirement_id": "REQ-002"},
        ],
        [{"test_id": "TEST-001", "requirement_ids": ["REQ-001"]}],
        {
            "mappings": [
                {"test_id": "TEST-001", "requirement_ids": ["REQ-001"]},
            ],
            "uncovered_requirement_ids": ["REQ-002"],
        },
    )

    assert metrics["test_requirement_links"]["f1"] == 1.0
    assert metrics["untested_requirement_detection"]["f1"] == 1.0
    assert metrics["requirement_coverage"]["predicted_untested_ids"] == ["REQ-002"]


def test_zero_division_and_unknown_status_keep_defined_counts() -> None:
    mapping = evaluate_code_mapping(
        [{"requirement_id": "REQ-001", "expected_locations": []}],
        {"mappings": [], "unmapped_requirement_ids": ["REQ-001"]},
    )
    verdict = calculate_verdict_metrics(
        ["UNKNOWN", "NOT_SATISFIED"],
        ["SATISFIED", "UNKNOWN"],
        evidence_coverage_count=0,
        mapping_coverage_count=0,
    )

    assert mapping["candidate_links"]["precision"] is None
    assert mapping["candidate_links"]["recall"] is None
    assert mapping["candidate_links"]["f1"] == 0.0
    assert verdict["confusion_matrix"]["rows_ground_truth_columns_prediction"]["UNKNOWN"]["SATISFIED"] == 1
    assert verdict["false_assurance"] == {
        "denominator_definition": "Ground-truth requirements whose status is not SATISFIED.",
        "denominator_count": 2,
        "incorrectly_declared_satisfied_count": 1,
        "rate": 0.5,
    }


def test_dataset_includes_manual_ground_truth_for_requested_categories() -> None:
    dataset, raw = _read_dataset(DEFAULT_DATASET)
    categories = {program["category"] for program in dataset["programs"]}
    ids = {program["program_id"] for program in dataset["programs"]}

    assert raw
    assert len(dataset["programs"]) == 25
    assert sum(len(program["requirements"]) for program in dataset["programs"]) == 30
    assert {"input-validation", "password-hashing", "file-handling", "data-processing"} <= {
        category for value in categories for category in value.split(",")
    }
    assert {
        "ambiguous-examples",
        "unsafe-subprocess-fixture",
        "unsafe-deserialization-fixture",
        "hardcoded-demo-credential-fixture",
    } <= ids


def test_dataset_validation_rejects_duplicate_location_ground_truth(tmp_path: Path) -> None:
    dataset, _ = _read_dataset(DEFAULT_DATASET)
    dataset["programs"][0]["requirements"][0]["expected_locations"] = [
        "sort_values",
        "sort_values",
    ]
    invalid = tmp_path / "invalid-ground-truth.json"
    invalid.write_text(json.dumps(dataset), encoding="utf-8")

    with pytest.raises(ValueError, match="expected_locations"):
        _read_dataset(invalid)


def test_runtime_p95_is_omitted_below_minimum_sample_count() -> None:
    assert _percentile_95([float(i) for i in range(19)]) is None
    assert _percentile_95([float(i) for i in range(20)]) == 18.0


def test_no_fusion_baseline_preserves_partial_and_unknown_outcomes() -> None:
    requirements = [
        {"requirement_id": "REQ-001", "sub_requirements": ["email", "age"]},
        {"requirement_id": "REQ-002"},
    ]
    cases = [
        {"test_id": "TEST-EMAIL", "requirement_id": "REQ-001", "sub_requirement_id": "email"},
        {"test_id": "TEST-AGE", "requirement_id": "REQ-001", "sub_requirement_id": "age"},
        {"test_id": "TEST-OTHER", "requirement_id": "REQ-002"},
    ]
    results = [
        {"test_id": "TEST-EMAIL", "status": "PASSED"},
        {"test_id": "TEST-AGE", "status": "FAILED"},
        {"test_id": "TEST-OTHER", "status": "NOT_RUN"},
    ]

    assessments = _direct_test_assessments(requirements, cases, results)

    assert [item["status"] for item in assessments] == [
        "PARTIALLY_SATISFIED",
        "UNKNOWN",
    ]
