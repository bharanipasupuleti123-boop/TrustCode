# TrustCode benchmark results

> Exploratory results on a small, synthetic, hand-curated dataset. These results do not establish superiority or generalize to arbitrary software.

## Dataset and run

- Dataset: TrustCode Curated Requirement Verification Benchmark v1.0.0
- Programs: 12
- Requirement instances: 13
- Dataset SHA-256: `0795a9d3c8443f0f2f977402fe7ddf8b1bcb7de0f133fdd4d8b102fb73556ae9`
- Python: `3.14.3` (Windows-11-10.0.26200-SP0)
- Bandit: `1.9.4`
- FastAPI: `0.165.0`
- Git revision: `f448bc3deacbbd63be75c65033235776742a5625` (working tree dirty: `True`)
- Functional timeout: 3.0 s; Bandit timeout: 30.0 s

## Requirement verdict metrics

| Configuration | Accuracy | Macro P | Macro R | Macro F1 | Macro FPR | Macro FNR | SAT precision | SAT recall | SAT FPR | SAT FNR | Classified coverage | Evidence coverage | Mapping coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A_functional_only | 69.2% | 80.0% | 83.3% | 70.8% | 8.3% | 16.7% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 69.2% | 0.0% |
| B_mapping_only | 7.7% | 1.9% | 25.0% | 3.6% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 84.6% |
| C_static_security_only | 7.7% | 1.9% | 25.0% | 3.6% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| D_combined | 69.2% | 80.0% | 83.3% | 70.8% | 8.3% | 16.7% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 69.2% | 84.6% |
| ablation_no_functional | 7.7% | 1.9% | 25.0% | 3.6% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 84.6% |
| ablation_no_mapping | 69.2% | 80.0% | 83.3% | 70.8% | 8.3% | 16.7% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 69.2% | 0.0% |
| ablation_no_static | 69.2% | 80.0% | 83.3% | 70.8% | 8.3% | 16.7% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 69.2% | 84.6% |
| ablation_no_security | 69.2% | 80.0% | 83.3% | 70.8% | 8.3% | 16.7% | 100.0% | 100.0% | 0.0% | 0.0% | 61.5% | 69.2% | 84.6% |

Macro metrics use the four verdict classes with one-vs-rest counts; undefined per-class precision/recall contributes zero to the macro average. Macro FPR/FNR average one-vs-rest class rates, treating undefined rates as zero. SAT FPR/FNR treat `SATISFIED` as positive and the other three labels as negative. Classification coverage is the share predicted other than `UNKNOWN`; evidence coverage is the share with explicitly requirement-mapped normalized evidence. Mapping coverage is AST keyword-to-location coverage and is not correctness evidence.

## Confusion matrices

Rows are ground truth; columns are prediction. Label order: SATISFIED, PARTIALLY_SATISFIED, NOT_SATISFIED, UNKNOWN

### A_functional_only

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 5 | 0 | 0 | 0 |
| PARTIALLY_SATISFIED | 0 | 1 | 0 | 0 |
| NOT_SATISFIED | 0 | 0 | 2 | 4 |
| UNKNOWN | 0 | 0 | 0 | 1 |

### B_mapping_only

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 5 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 6 |
| UNKNOWN | 0 | 0 | 0 | 1 |

### C_static_security_only

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 5 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 6 |
| UNKNOWN | 0 | 0 | 0 | 1 |

### D_combined

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 5 | 0 | 0 | 0 |
| PARTIALLY_SATISFIED | 0 | 1 | 0 | 0 |
| NOT_SATISFIED | 0 | 0 | 2 | 4 |
| UNKNOWN | 0 | 0 | 0 | 1 |

### ablation_no_functional

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 5 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 6 |
| UNKNOWN | 0 | 0 | 0 | 1 |

### ablation_no_mapping

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 5 | 0 | 0 | 0 |
| PARTIALLY_SATISFIED | 0 | 1 | 0 | 0 |
| NOT_SATISFIED | 0 | 0 | 2 | 4 |
| UNKNOWN | 0 | 0 | 0 | 1 |

### ablation_no_static

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 5 | 0 | 0 | 0 |
| PARTIALLY_SATISFIED | 0 | 1 | 0 | 0 |
| NOT_SATISFIED | 0 | 0 | 2 | 4 |
| UNKNOWN | 0 | 0 | 0 | 1 |

### ablation_no_security

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 5 | 0 | 0 | 0 |
| PARTIALLY_SATISFIED | 0 | 1 | 0 | 0 |
| NOT_SATISFIED | 0 | 0 | 2 | 4 |
| UNKNOWN | 0 | 0 | 0 | 1 |

## Planted-pattern security detection

- Evaluated programs: 2
- Accuracy: 100.0%
- Precision / recall / F1: 100.0% / 100.0% / 100.0%
- This is only a tiny, pattern-specific Bandit check; it is not evidence that a program is secure.

## Per-program analyzer status

| Program | Family | Variant | Functional | Static | Security | Mapping | Errors |
|---|---|---|---|---|---|---|---:|
| sort-correct | sorting | correct | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| sort-contradiction | sorting | incorrect-direction | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| parity-complete | multi-scope | correct | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| parity-partial | multi-scope | odd-scope-defect | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| invoice-requirement-gap | missing-requirement | total-present-limit-missing | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| symbol-mismatch-correct | mapping-boundary | correct-with-uninformative-name | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| symbol-match-defective | mapping-boundary | matching-name-wrong-behavior | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| omitted-feature | missing-requirement | unimplemented-requirement | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| security-eval | security | unsafe-evaluation | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| security-literal-safe | security | literal-only-parser | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |
| runtime-error-requirement | execution-error | valid-input-raises | COMPLETED_WITH_ERRORS | COMPLETED | COMPLETED | COMPLETED | 0 |
| underspecified-no-tests | insufficient-evidence | vague-requirement | COMPLETED | COMPLETED | COMPLETED | COMPLETED | 0 |

## Interpretation limits

- Labels and examples are synthetic and author-curated, not independently adjudicated.
- A source-inspection ground truth is less reproducible than a deterministic oracle and is marked in the dataset.
- The benchmark is small, deliberately balanced around known edge cases, and not sampled from real-world AI-generated code.
- Functional tests use the current worker and are not a complete security sandbox; all benchmark tests are benign and the `eval` source is never executed.
- AST mapping is heuristic navigation metadata. It is not expected to determine a verdict.
- Static/security observations currently have no requirement-level support/contradiction mapping policy, so fusion should not treat them as functional proof.
- UNKNOWN is an explicit abstention, not equivalent to a correct or incorrect implementation unless the dataset's independently assigned label says so.
- No statistical significance or superiority claim is made from this sample.

## Files

- `benchmark-results.json`: per-program analyzer output, predictions, and aggregate metrics.
- `benchmark-metrics.csv`: one row per configuration.
- `benchmark-chart.svg`: accuracy, macro-F1, and classified coverage visualization.
- `benchmark-report.html`: standalone report with the embedded chart.
