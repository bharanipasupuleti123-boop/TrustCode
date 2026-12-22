"""Metrics for requirement extraction and candidate mapping stages.

The scoring functions operate on manually annotated benchmark records and
TrustCode predictions. They deliberately score candidate mappings separately
from verification outcomes: a matching function name is not proof of correct
behavior.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any


_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokens(value: str) -> set[str]:
    return set(_WORD_RE.findall(value.casefold()))


def _text_similarity(left: str, right: str) -> float:
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    if not left_tokens and not right_tokens:
        return 1.0
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def _prf(expected: set[Any], predicted: set[Any]) -> dict[str, Any]:
    true_positive = len(expected & predicted)
    false_positive = len(predicted - expected)
    false_negative = len(expected - predicted)
    precision = true_positive / len(predicted) if predicted else None
    recall = true_positive / len(expected) if expected else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else 0.0
    )
    return {
        "expected_count": len(expected),
        "prediction_count": len(predicted),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "f1": round(f1, 4),
    }


def _best_text_pairs(
    expected: Sequence[Mapping[str, Any]],
    predicted: Sequence[Mapping[str, Any]],
    *,
    threshold: float,
) -> tuple[list[tuple[int, int, float]], list[dict[str, Any]]]:
    candidates = [
        (i, j, _text_similarity(str(left["text"]), str(right["atomic_text"])))
        for i, left in enumerate(expected)
        for j, right in enumerate(predicted)
    ]
    candidates.sort(key=lambda item: (-item[2], item[0], item[1]))
    used_expected: set[int] = set()
    used_predicted: set[int] = set()
    pairs: list[tuple[int, int, float]] = []
    for expected_index, predicted_index, similarity in candidates:
        if similarity < threshold:
            continue
        if expected_index in used_expected or predicted_index in used_predicted:
            continue
        pairs.append((expected_index, predicted_index, similarity))
        used_expected.add(expected_index)
        used_predicted.add(predicted_index)
    uncertain = [
        {
            "expected_requirement_id": str(expected[i].get("requirement_id", "")),
            "predicted_requirement_id": str(predicted[j].get("requirement_id", "")),
            "similarity": round(similarity, 4),
        }
        for i, j, similarity in candidates
        if threshold * 0.65 <= similarity < threshold
    ]
    return pairs, uncertain


def evaluate_extraction(
    original_input: str,
    expected_requirements: Sequence[Mapping[str, Any]],
    predicted_requirements: Sequence[Mapping[str, Any]],
    *,
    similarity_threshold: float = 0.5,
) -> dict[str, Any]:
    """Score atomic extraction with deterministic one-to-one text matching.

    A pair is accepted when token-set Jaccard similarity reaches the threshold.
    The result exposes near-threshold pairs for human review; the threshold is
    not a claim that lexical equivalence proves semantic equivalence.
    """
    if not 0.0 <= similarity_threshold <= 1.0:
        raise ValueError("similarity_threshold must be between zero and one.")
    pairs, uncertain = _best_text_pairs(
        expected_requirements,
        predicted_requirements,
        threshold=similarity_threshold,
    )
    true_positive = len(pairs)
    false_positive = len(predicted_requirements) - true_positive
    false_negative = len(expected_requirements) - true_positive
    precision = true_positive / len(predicted_requirements) if predicted_requirements else None
    recall = true_positive / len(expected_requirements) if expected_requirements else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else 0.0
    )
    expected_ambiguous = 0
    predicted_ambiguous = 0
    ambiguity_tp = 0
    paired_predicted = {predicted_index for _, predicted_index, _ in pairs}
    paired_expected = {expected_index for expected_index, _, _ in pairs}
    for expected_index, predicted_index, _ in pairs:
        expected_flag = bool(expected_requirements[expected_index].get("is_ambiguous", False))
        predicted_flag = bool(predicted_requirements[predicted_index].get("is_ambiguous", False))
        expected_ambiguous += int(expected_flag)
        predicted_ambiguous += int(predicted_flag)
        ambiguity_tp += int(expected_flag and predicted_flag)
    expected_ambiguous += sum(
        bool(item.get("is_ambiguous", False))
        for index, item in enumerate(expected_requirements)
        if index not in paired_expected
    )
    predicted_ambiguous += sum(
        bool(item.get("is_ambiguous", False))
        for index, item in enumerate(predicted_requirements)
        if index not in paired_predicted
    )
    ambiguity_fp = predicted_ambiguous - ambiguity_tp
    ambiguity_fn = expected_ambiguous - ambiguity_tp
    ambiguity_precision = (
        ambiguity_tp / predicted_ambiguous if predicted_ambiguous else None
    )
    ambiguity_recall = ambiguity_tp / expected_ambiguous if expected_ambiguous else None
    ambiguity_f1 = (
        2 * ambiguity_precision * ambiguity_recall / (ambiguity_precision + ambiguity_recall)
        if ambiguity_precision is not None
        and ambiguity_recall is not None
        and ambiguity_precision + ambiguity_recall
        else 0.0
    )
    ids = [str(item.get("requirement_id", "")) for item in predicted_requirements]
    preserved = sum(item.get("original_text") == original_input for item in predicted_requirements)
    aligned_ids = sum(
        expected_requirements[expected_index].get("requirement_id")
        == predicted_requirements[predicted_index].get("requirement_id")
        for expected_index, predicted_index, _ in pairs
    )

    return {
        "matching": {
            "method": "one-to-one token-set Jaccard; greedy highest-score pairs",
            "threshold": similarity_threshold,
            "uncertain_candidates_for_review": uncertain,
        },
        "atomic_requirements": {
            "expected_count": len(expected_requirements),
            "prediction_count": len(predicted_requirements),
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "precision": round(precision, 4) if precision is not None else None,
            "recall": round(recall, 4) if recall is not None else None,
            "f1": round(f1, 4),
            "matched_pairs": [
                {
                    "expected_requirement_id": expected_requirements[i].get("requirement_id"),
                    "predicted_requirement_id": predicted_requirements[j].get("requirement_id"),
                    "similarity": round(similarity, 4),
                }
                for i, j, similarity in pairs
            ],
        },
        "requirement_ids": {
            "prediction_count": len(ids),
            "unique_count": len(set(ids)),
            "duplicate_count": len(ids) - len(set(ids)),
            "unique": len(ids) == len(set(ids)),
            "aligned_count": aligned_ids,
        },
        "original_wording_preservation": {
            "preserved_count": preserved,
            "prediction_count": len(predicted_requirements),
            "rate": round(preserved / len(predicted_requirements), 4)
            if predicted_requirements
            else None,
        },
        "ambiguity": {
            "expected_positive_count": expected_ambiguous,
            "predicted_positive_count": predicted_ambiguous,
            "true_positive": ambiguity_tp,
            "false_positive": ambiguity_fp,
            "false_negative": ambiguity_fn,
            "precision": round(ambiguity_precision, 4)
            if ambiguity_precision is not None
            else None,
            "recall": round(ambiguity_recall, 4) if ambiguity_recall is not None else None,
            "f1": round(ambiguity_f1, 4),
        },
    }


def evaluate_code_mapping(
    expected_requirements: Sequence[Mapping[str, Any]],
    mapping: Mapping[str, Any],
) -> dict[str, Any]:
    """Score requirement-to-location candidate links against manual labels."""
    expected_pairs = {
        (str(requirement["requirement_id"]), str(location))
        for requirement in expected_requirements
        for location in requirement.get("expected_locations", [])
    }
    predicted_pairs: set[tuple[str, str]] = set()
    for item in mapping.get("mappings", []):
        if not isinstance(item, Mapping):
            continue
        requirement_id = str(item.get("requirement_id", ""))
        for location in item.get("locations", []):
            if not isinstance(location, Mapping):
                continue
            name = location.get("qualified_name") or location.get("name")
            if isinstance(name, str) and name:
                predicted_pairs.add((requirement_id, name))
    expected_ids = {str(item["requirement_id"]) for item in expected_requirements}
    expected_unmapped = {
        str(item["requirement_id"])
        for item in expected_requirements
        if not item.get("expected_locations", [])
    }
    predicted_unmapped = set(map(str, mapping.get("unmapped_requirement_ids", [])))
    return {
        "candidate_links": _prf(expected_pairs, predicted_pairs),
        "unmapped_requirement_detection": _prf(expected_unmapped, predicted_unmapped),
        "mapping_coverage": {
            "requirement_count": len(expected_ids),
            "mapped_count": len({requirement_id for requirement_id, _ in predicted_pairs}),
            "expected_mapped_count": len(expected_ids - expected_unmapped),
        },
    }


def evaluate_test_mapping(
    requirements: Sequence[Mapping[str, Any]],
    expected_mappings: Sequence[Mapping[str, Any]],
    predicted_mapping: Mapping[str, Any],
) -> dict[str, Any]:
    """Score test-to-requirement links and detection of untested requirements."""
    expected_pairs = {
        (str(item["test_id"]), str(requirement_id))
        for item in expected_mappings
        for requirement_id in item.get("requirement_ids", [])
    }
    predicted_pairs = {
        (str(item.get("test_id", "")), str(requirement_id))
        for item in predicted_mapping.get("mappings", [])
        if isinstance(item, Mapping)
        for requirement_id in item.get("requirement_ids", [])
    }
    requirement_ids = {str(item["requirement_id"]) for item in requirements}
    expected_tested = {requirement_id for _, requirement_id in expected_pairs}
    predicted_tested = {requirement_id for _, requirement_id in predicted_pairs}
    expected_untested = requirement_ids - expected_tested
    predicted_untested = set(map(str, predicted_mapping.get("uncovered_requirement_ids", [])))
    return {
        "test_requirement_links": _prf(expected_pairs, predicted_pairs),
        "untested_requirement_detection": _prf(expected_untested, predicted_untested),
        "requirement_coverage": {
            "requirement_count": len(requirement_ids),
            "expected_tested_count": len(expected_tested),
            "predicted_tested_count": len(predicted_tested),
            "expected_untested_ids": sorted(expected_untested),
            "predicted_untested_ids": sorted(predicted_untested),
        },
    }


def aggregate_prf(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Micro-aggregate ``expected_count``, ``prediction_count`` and TP fields."""
    true_positive = sum(int(item.get("true_positive", 0)) for item in records)
    false_positive = sum(int(item.get("false_positive", 0)) for item in records)
    false_negative = sum(int(item.get("false_negative", 0)) for item in records)
    expected_count = true_positive + false_negative
    prediction_count = true_positive + false_positive
    precision = true_positive / prediction_count if prediction_count else None
    recall = true_positive / expected_count if expected_count else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else 0.0
    )
    return {
        "expected_count": expected_count,
        "prediction_count": prediction_count,
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "f1": round(f1, 4),
    }
