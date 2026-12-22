"""Metric calculations for TrustCode's four-class requirement verdicts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


VERDICT_LABELS = (
    "SATISFIED",
    "PARTIALLY_SATISFIED",
    "NOT_SATISFIED",
    "UNKNOWN",
)


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _f1(precision: float | None, recall: float | None) -> float:
    if precision is None or recall is None or precision + recall == 0:
        return 0.0
    return round(2 * precision * recall / (precision + recall), 4)


def calculate_verdict_metrics(
    ground_truth: Sequence[str],
    predictions: Sequence[str],
    *,
    evidence_coverage_count: int,
    mapping_coverage_count: int,
) -> dict[str, Any]:
    """Calculate multiclass and SATISFIED-vs-rest metrics.

    Confusion-matrix rows are ground truth and columns are predictions. Per-
    class and macro metrics use one-vs-rest counts, with undefined precision
    or recall represented as zero for macro-F1 calculation. The separate
    SATISFIED-vs-rest false-positive/negative rates support straightforward
    interpretation of unsupported success claims and missed satisfied cases.
    """
    if len(ground_truth) != len(predictions):
        raise ValueError("ground_truth and predictions must have equal lengths.")
    if not ground_truth:
        raise ValueError("At least one ground-truth label is required.")
    unknown_labels = (set(ground_truth) | set(predictions)) - set(VERDICT_LABELS)
    if unknown_labels:
        raise ValueError(f"Unknown verdict label(s): {', '.join(sorted(unknown_labels))}.")
    total = len(ground_truth)
    for label, count in (
        ("evidence_coverage_count", evidence_coverage_count),
        ("mapping_coverage_count", mapping_coverage_count),
    ):
        if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= total:
            raise ValueError(f"{label} must be an integer between zero and {total}.")

    confusion = {
        actual: {
            predicted: sum(
                true_label == actual and predicted_label == predicted
                for true_label, predicted_label in zip(ground_truth, predictions)
            )
            for predicted in VERDICT_LABELS
        }
        for actual in VERDICT_LABELS
    }

    per_class: dict[str, dict[str, float | int | None]] = {}
    macro_false_positive_rates: list[float] = []
    macro_false_negative_rates: list[float] = []
    for label in VERDICT_LABELS:
        true_positive = confusion[label][label]
        false_positive = sum(
            confusion[actual][label]
            for actual in VERDICT_LABELS
            if actual != label
        )
        false_negative = sum(
            confusion[label][predicted]
            for predicted in VERDICT_LABELS
            if predicted != label
        )
        true_negative = total - true_positive - false_positive - false_negative
        precision = _ratio(true_positive, true_positive + false_positive)
        recall = _ratio(true_positive, true_positive + false_negative)
        false_positive_rate = _ratio(
            false_positive,
            false_positive + true_negative,
        )
        false_negative_rate = _ratio(
            false_negative,
            false_negative + true_positive,
        )
        macro_false_positive_rates.append(
            false_positive_rate if false_positive_rate is not None else 0.0,
        )
        macro_false_negative_rates.append(
            false_negative_rate if false_negative_rate is not None else 0.0,
        )
        per_class[label] = {
            "precision": precision if precision is not None else 0.0,
            "recall": recall if recall is not None else 0.0,
            "f1": _f1(precision, recall),
            "false_positive_rate": false_positive_rate,
            "false_negative_rate": false_negative_rate,
            "support": sum(confusion[label].values()),
        }

    satisfied = "SATISFIED"
    true_positive = confusion[satisfied][satisfied]
    false_positive = sum(
        confusion[actual][satisfied]
        for actual in VERDICT_LABELS
        if actual != satisfied
    )
    false_negative = sum(
        confusion[satisfied][predicted]
        for predicted in VERDICT_LABELS
        if predicted != satisfied
    )
    true_negative = total - true_positive - false_positive - false_negative
    satisfied_precision = _ratio(true_positive, true_positive + false_positive)
    satisfied_recall = _ratio(true_positive, true_positive + false_negative)
    classified = sum(prediction != "UNKNOWN" for prediction in predictions)
    false_assurance_denominator = sum(
        label != satisfied for label in ground_truth
    )

    return {
        "sample_count": total,
        "accuracy": _ratio(sum(
            actual == predicted
            for actual, predicted in zip(ground_truth, predictions)
        ), total),
        "macro_precision": round(
            sum(value["precision"] for value in per_class.values()) / len(VERDICT_LABELS),
            4,
        ),
        "macro_recall": round(
            sum(value["recall"] for value in per_class.values()) / len(VERDICT_LABELS),
            4,
        ),
        "macro_f1": round(
            sum(value["f1"] for value in per_class.values()) / len(VERDICT_LABELS),
            4,
        ),
        "weighted_f1": round(
            sum(
                value["f1"] * value["support"]
                for value in per_class.values()
            ) / total,
            4,
        ),
        "macro_false_positive_rate": round(
            sum(macro_false_positive_rates) / len(VERDICT_LABELS),
            4,
        ),
        "macro_false_negative_rate": round(
            sum(macro_false_negative_rates) / len(VERDICT_LABELS),
            4,
        ),
        "per_class": per_class,
        "confusion_matrix": {
            "labels": list(VERDICT_LABELS),
            "rows_ground_truth_columns_prediction": confusion,
        },
        "satisfied_vs_rest": {
            "precision": satisfied_precision,
            "recall": satisfied_recall,
            "f1": _f1(satisfied_precision, satisfied_recall),
            "false_positive_rate": _ratio(false_positive, false_positive + true_negative),
            "false_negative_rate": _ratio(false_negative, false_negative + true_positive),
            "true_positive": true_positive,
            "false_positive": false_positive,
            "true_negative": true_negative,
            "false_negative": false_negative,
        },
        "false_assurance": {
            "denominator_definition": (
                "Ground-truth requirements whose status is not SATISFIED."
            ),
            "denominator_count": false_assurance_denominator,
            "incorrectly_declared_satisfied_count": false_positive,
            "rate": _ratio(false_positive, false_assurance_denominator),
        },
        "classification_coverage": _ratio(classified, total),
        "evidence_coverage": _ratio(evidence_coverage_count, total),
        "mapping_coverage": _ratio(mapping_coverage_count, total),
    }


def calculate_binary_metrics(
    ground_truth: Sequence[str],
    predictions: Sequence[str],
    *,
    positive_label: str,
) -> dict[str, Any]:
    """Calculate binary precision/recall/F1 and false-positive/negative rates."""
    if len(ground_truth) != len(predictions):
        raise ValueError("ground_truth and predictions must have equal lengths.")
    if not ground_truth:
        return {"sample_count": 0, "accuracy": None}
    classes = set(ground_truth) | set(predictions)
    if positive_label not in classes:
        raise ValueError(f"positive_label {positive_label!r} is absent from input labels.")

    true_positive = sum(
        actual == positive_label and predicted == positive_label
        for actual, predicted in zip(ground_truth, predictions)
    )
    false_positive = sum(
        actual != positive_label and predicted == positive_label
        for actual, predicted in zip(ground_truth, predictions)
    )
    false_negative = sum(
        actual == positive_label and predicted != positive_label
        for actual, predicted in zip(ground_truth, predictions)
    )
    true_negative = len(ground_truth) - true_positive - false_positive - false_negative
    precision = _ratio(true_positive, true_positive + false_positive)
    recall = _ratio(true_positive, true_positive + false_negative)
    return {
        "sample_count": len(ground_truth),
        "accuracy": _ratio(true_positive + true_negative, len(ground_truth)),
        "precision": precision,
        "recall": recall,
        "f1": _f1(precision, recall),
        "false_positive_rate": _ratio(false_positive, false_positive + true_negative),
        "false_negative_rate": _ratio(false_negative, false_negative + true_positive),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "true_negative": true_negative,
        "false_negative": false_negative,
    }
