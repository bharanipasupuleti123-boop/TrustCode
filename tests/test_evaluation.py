"""Tests for metric definitions and the reproducible benchmark harness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from evaluation.metrics import calculate_binary_metrics, calculate_verdict_metrics
from evaluation.run_benchmark import (
    CONFIGURATIONS,
    DEFAULT_DATASET,
    _analyze_program,
    _build_requirement_records,
    _read_dataset,
    run_benchmark,
)
from backend.verification.test_runner import execution_sandbox_status


pytestmark_requires_sandbox = pytest.mark.skipif(
    not execution_sandbox_status()["enabled"],
    reason="Linux Bubblewrap sandbox is unavailable",
)

def test_multiclass_metrics_use_ground_truth_rows_and_prediction_columns() -> None:
    metrics = calculate_verdict_metrics(
        ["SATISFIED", "SATISFIED", "NOT_SATISFIED", "UNKNOWN"],
        ["SATISFIED", "UNKNOWN", "SATISFIED", "UNKNOWN"],
        evidence_coverage_count=2,
        mapping_coverage_count=1,
    )

    matrix = metrics["confusion_matrix"]["rows_ground_truth_columns_prediction"]
    assert matrix["SATISFIED"]["SATISFIED"] == 1
    assert matrix["SATISFIED"]["UNKNOWN"] == 1
    assert matrix["NOT_SATISFIED"]["SATISFIED"] == 1
    assert metrics["accuracy"] == 0.5
    assert metrics["weighted_f1"] == 0.4167
    assert metrics["satisfied_vs_rest"]["false_positive_rate"] == 0.5
    assert metrics["satisfied_vs_rest"]["false_negative_rate"] == 0.5
    assert metrics["per_class"]["NOT_SATISFIED"]["false_negative_rate"] == 1.0
    assert metrics["per_class"]["NOT_SATISFIED"]["false_positive_rate"] == 0.0
    assert metrics["classification_coverage"] == 0.5
    assert metrics["evidence_coverage"] == 0.5
    assert metrics["mapping_coverage"] == 0.25
    assert metrics["false_assurance"]["denominator_count"] == 2
    assert metrics["false_assurance"]["incorrectly_declared_satisfied_count"] == 1
    assert metrics["false_assurance"]["rate"] == 0.5


def test_binary_metrics_return_standard_confusion_counts() -> None:
    metrics = calculate_binary_metrics(
        ["POSITIVE", "POSITIVE", "NEGATIVE", "NEGATIVE"],
        ["POSITIVE", "NEGATIVE", "POSITIVE", "NEGATIVE"],
        positive_label="POSITIVE",
    )

    assert metrics["accuracy"] == 0.5
    assert metrics["precision"] == 0.5
    assert metrics["recall"] == 0.5
    assert metrics["f1"] == 0.5
    assert metrics["false_positive_rate"] == 0.5
    assert metrics["false_negative_rate"] == 0.5


def test_metric_input_validation_rejects_mismatched_labels_and_counts() -> None:
    with pytest.raises(ValueError, match="equal lengths"):
        calculate_verdict_metrics(
            ["UNKNOWN"],
            [],
            evidence_coverage_count=0,
            mapping_coverage_count=0,
        )
    with pytest.raises(ValueError, match="evidence_coverage_count"):
        calculate_verdict_metrics(
            ["UNKNOWN"],
            ["UNKNOWN"],
            evidence_coverage_count=2,
            mapping_coverage_count=0,
        )


def test_curated_dataset_labels_and_extraction_ids_are_consistent() -> None:
    dataset, raw = _read_dataset(DEFAULT_DATASET)

    assert len(dataset["programs"]) == 25
    assert sum(len(program["requirements"]) for program in dataset["programs"]) == 30
    assert raw
    for program in dataset["programs"]:
        records = _build_requirement_records(program)
        assert [item["requirement_id"] for item in records] == [
            item["requirement_id"] for item in program["requirements"]
        ]


def test_dataset_validation_rejects_unknown_requirement_references(
    tmp_path: Path,
) -> None:
    dataset, _ = _read_dataset(DEFAULT_DATASET)
    dataset["programs"][0]["test_cases"][0]["requirement_id"] = "REQ-MISSING"
    invalid = tmp_path / "invalid.json"
    invalid.write_text(json.dumps(dataset), encoding="utf-8")

    with pytest.raises(ValueError, match="references unknown requirement"):
        _read_dataset(invalid)


@pytestmark_requires_sandbox
def test_configuration_outputs_use_real_pipeline_and_preserve_abstention() -> None:
    dataset, _ = _read_dataset(DEFAULT_DATASET)
    program = dataset["programs"][0]

    result = _analyze_program(program, test_timeout=2, security_timeout=20)

    for configuration in ("A_functional_only", "D_combined"):
        assert result["predictions"][configuration][0]["status"] == "SATISFIED"
    assert result["predictions"]["B_mapping_only"][0]["status"] == "UNKNOWN"
    assert result["predictions"]["C_static_security_only"][0]["status"] == "UNKNOWN"
    assert result["analyzer_summaries"]["functional"]["status"] == "COMPLETED"
    assert result["analyzer_summaries"]["mapping"]["status"] == "COMPLETED"


@pytestmark_requires_sandbox
def test_benchmark_writes_reproducible_tables_and_chart(tmp_path: Path) -> None:
    dataset, _ = _read_dataset(DEFAULT_DATASET)
    small_dataset = {
        key: value
        for key, value in dataset.items()
        if key != "programs"
    }
    small_dataset["programs"] = [dataset["programs"][0]]
    dataset_path = tmp_path / "small-benchmark.json"
    dataset_path.write_text(json.dumps(small_dataset), encoding="utf-8")
    output_dir = tmp_path / "results"

    result = run_benchmark(
        dataset_path=dataset_path,
        output_dir=output_dir,
        test_timeout=2,
        security_timeout=20,
    )

    assert result["dataset"]["program_count"] == 1
    assert result["dataset"]["requirement_count"] == 1
    assert set(result["configurations"]) == set(CONFIGURATIONS)
    assert "accuracy" in (output_dir / "benchmark-metrics.csv").read_text(
        encoding="utf-8",
    )
    assert "<svg" in (output_dir / "benchmark-chart.svg").read_text(
        encoding="utf-8",
    )
    assert "<svg" in (output_dir / "benchmark-stage-chart.svg").read_text(
        encoding="utf-8",
    )
    assert "<svg" in (output_dir / "benchmark-runtime-chart.svg").read_text(
        encoding="utf-8",
    )
    assert "<svg" in (output_dir / "benchmark-status-chart.svg").read_text(
        encoding="utf-8",
    )
    assert "<svg" in (output_dir / "benchmark-confusion-matrix.svg").read_text(
        encoding="utf-8",
    )
    assert "false_assurance_rate" in (output_dir / "benchmark-metrics.csv").read_text(
        encoding="utf-8",
    )
    assert "atomic_f1" in (output_dir / "benchmark-stage-metrics.csv").read_text(
        encoding="utf-8",
    )
    html_report = (output_dir / "benchmark-report.html").read_text(encoding="utf-8")
    assert "<svg" in html_report
    assert "<table>" in html_report
    assert json.loads(
        (output_dir / "benchmark-results.json").read_text(encoding="utf-8"),
    )["dataset"]["sha256"] == result["dataset"]["sha256"]
