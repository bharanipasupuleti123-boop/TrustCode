"""Run the curated benchmark against TrustCode's actual analysis components."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import platform
import re
import subprocess
import tempfile
from collections import Counter
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from backend.evidence.fusion import assess_requirements
from backend.evidence.normalizer import normalize_evidence
from backend.mapping.ast_mapper import map_requirements_to_code
from backend.requirements.extractor import extract_requirements
from backend.verification.pipeline import run_pipeline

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
    "C_static_security_only": frozenset({"static", "security"}),
    "D_combined": frozenset({"functional", "mapping", "static", "security"}),
    "ablation_no_functional": frozenset({"mapping", "static", "security"}),
    "ablation_no_mapping": frozenset({"functional", "static", "security"}),
    "ablation_no_static": frozenset({"functional", "mapping", "security"}),
    "ablation_no_security": frozenset({"functional", "mapping", "static"}),
}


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
            scopes = requirement.get("sub_requirements", [])
            if (
                not isinstance(scopes, list)
                or any(not isinstance(scope, str) or not scope.strip() for scope in scopes)
                or len(scopes) != len(set(scopes))
            ):
                raise ValueError(f"{program_id}/{requirement_id} has invalid sub-requirements.")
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
    if isinstance(value, str):
        return value.replace(str(source_path), "submission.py")
    if isinstance(value, dict):
        return {key: _redact_paths(item, source_path) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_paths(item, source_path) for item in value]
    return value


def _analyze_program(
    program: dict[str, Any],
    *,
    test_timeout: float,
    security_timeout: float,
) -> dict[str, Any]:
    requirement_records = _build_requirement_records(program)
    atomic_requirements = extract_requirements(
        "\n".join(requirement["text"] for requirement in program["requirements"]),
    )
    with tempfile.TemporaryDirectory(prefix="trustcode-eval-") as workdir:
        root = Path(workdir)
        source_path = root / "submission.py"
        report_dir = root / "reports"
        source_path.write_text(program["source_code"], encoding="utf-8")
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
        # Recompute the map as a source-specific configuration input. This
        # mirrors the pipeline's mapper using its extracted requirement objects.
        mapping = map_requirements_to_code(program["source_code"], atomic_requirements)
        raw = pipeline["raw_analyzer_results"]
        functional = raw.get("functional", [])
        static = raw.get("static", [])
        security = raw.get("security", {})
        assessments: dict[str, list[dict[str, Any]]] = {}
        evidence_by_configuration: dict[str, list[dict[str, Any]]] = {}

        for configuration, enabled_sources in CONFIGURATIONS.items():
            if configuration == "B_mapping_only":
                evidence: list[dict[str, Any]] = []
            else:
                evidence = normalize_evidence(
                    functional_results=(
                        functional if "functional" in enabled_sources else []
                    ),
                    static_findings=static if "static" in enabled_sources else [],
                    security_findings=security if "security" in enabled_sources else {},
                )
            prediction = assess_requirements(requirement_records, evidence)
            if configuration == "D_combined":
                if prediction != pipeline["requirement_assessments"]:
                    raise RuntimeError(
                        f"{program['program_id']}: combined assessment differs "
                        "from run_pipeline output.",
                    )
                evidence = pipeline["normalized_evidence"]
            assessments[configuration] = prediction
            evidence_by_configuration[configuration] = evidence

        if mapping != pipeline["requirement_mappings"]:
            raise RuntimeError(
                f"{program['program_id']}: standalone mapper differs from pipeline output.",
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
                prediction = predictions_by_id[requirement_id]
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
        "| Configuration | Accuracy | Macro P | Macro R | Macro F1 | Macro FPR | Macro FNR | SAT precision | SAT recall | SAT FPR | SAT FNR | Classified coverage | Evidence coverage | Mapping coverage |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in configuration_names:
        metric = aggregate[name]
        positive = metric["satisfied_vs_rest"]
        lines.append(
            f"| {name} | {_percent(metric['accuracy'])} | "
            f"{_percent(metric['macro_precision'])} | "
            f"{_percent(metric['macro_recall'])} | {_percent(metric['macro_f1'])} | "
            f"{_percent(metric['macro_false_positive_rate'])} | "
            f"{_percent(metric['macro_false_negative_rate'])} | "
            f"{_percent(positive['precision'])} | {_percent(positive['recall'])} | "
            f"{_percent(positive['false_positive_rate'])} | "
            f"{_percent(positive['false_negative_rate'])} | "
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
        "Classification coverage is the share predicted other than `UNKNOWN`; evidence "
        "coverage is the share with explicitly requirement-mapped normalized evidence. "
        "Mapping coverage is AST keyword-to-location coverage and is not correctness evidence.",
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
        "- `benchmark-chart.svg`: accuracy, macro-F1, and classified coverage visualization.",
        "- `benchmark-report.html`: standalone report with the embedded chart.",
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
        "macro_false_positive_rate",
        "macro_false_negative_rate",
        "satisfied_precision",
        "satisfied_recall",
        "satisfied_false_positive_rate",
        "satisfied_false_negative_rate",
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
            "macro_false_positive_rate": metric["macro_false_positive_rate"],
            "macro_false_negative_rate": metric["macro_false_negative_rate"],
            "satisfied_precision": positive["precision"],
            "satisfied_recall": positive["recall"],
            "satisfied_false_positive_rate": positive["false_positive_rate"],
            "satisfied_false_negative_rate": positive["false_negative_rate"],
            "classification_coverage": metric["classification_coverage"],
            "evidence_coverage": metric["evidence_coverage"],
            "mapping_coverage": metric["mapping_coverage"],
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


def _html_report(markdown: str, chart_svg: str) -> str:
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
    analyzed_programs = [
        _analyze_program(
            program,
            test_timeout=float(test_timeout),
            security_timeout=float(security_timeout),
        )
        for program in dataset["programs"]
    ]
    aggregate, _ = _aggregate(dataset, analyzed_programs)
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
            "platform": platform.platform(),
            "trustcode": "working-tree source; no package version declared",
            "git_revision": git.get("revision"),
            "bandit": ", ".join(bandit_versions) if bandit_versions else None,
            "fastapi": _package_version("fastapi"),
            "httpx": _package_version("httpx"),
            "uvicorn": _package_version("uvicorn"),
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
    (output_dir / "benchmark-results.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (output_dir / "benchmark-metrics.csv").write_text(
        _metrics_csv(aggregate),
        encoding="utf-8",
        newline="",
    )
    (output_dir / "benchmark-report.md").write_text(markdown, encoding="utf-8")
    (output_dir / "benchmark-chart.svg").write_text(chart, encoding="utf-8")
    (output_dir / "benchmark-report.html").write_text(
        _html_report(markdown, chart),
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
