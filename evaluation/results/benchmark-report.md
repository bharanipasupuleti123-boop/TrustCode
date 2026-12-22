# TrustCode benchmark results

> Exploratory results on a small, synthetic, hand-curated dataset. These results do not establish superiority or generalize to arbitrary software.

## Dataset and run

- Dataset: TrustCode Curated Requirement Verification Benchmark v1.0.0
- Programs: 25
- Requirement instances: 30
- Categories: `{'ambiguity': 1, 'authentication': 1, 'data-processing': 1, 'error-handling': 1, 'execution-error': 1, 'file-handling': 1, 'input-validation': 3, 'insufficient-evidence': 1, 'mapping-boundary': 2, 'mathematical-calculation': 1, 'missing-functionality': 1, 'missing-requirement': 2, 'multi-scope': 2, 'password-hashing': 1, 'security': 2, 'security-deserialization': 1, 'security-hardcoded-credential': 1, 'security-subprocess': 1, 'sorting': 2}`
- Dataset SHA-256: `efd67948538a2e5eca107673a96caf192adf767b533be755c6a7d0010aa8f9d9`
- Python: `3.13.11` (Windows-11-10.0.26300-SP0)
- Bandit: `unknown`
- FastAPI: `0.135.1`
- Git revision: `08c7f127e2e99061a972e6fbe743546ee5c6dc3c` (working tree dirty: `True`)
- Functional timeout: 1.0 s; Bandit timeout: 1.0 s

## Requirement verdict metrics

| Configuration | Accuracy | Macro P | Macro R | Macro F1 | Weighted F1 | Macro FPR | Macro FNR | SAT precision | SAT recall | SAT FPR | SAT FNR | False assurance (n/denom, rate) | Classified coverage | Evidence coverage | Mapping coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A_functional_only | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 60.0% | 0.0% |
| B_mapping_only | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 0.0% | 86.7% |
| C_static_only | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 0.0% | 0.0% |
| C_security_only | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 0.0% | 0.0% |
| C_static_security_only | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 0.0% | 0.0% |
| D_combined | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 60.0% | 86.7% |
| ablation_no_functional | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 0.0% | 86.7% |
| ablation_no_mapping | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 60.0% | 0.0% |
| ablation_no_static | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 60.0% | 86.7% |
| ablation_no_security | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 60.0% | 86.7% |
| ablation_no_evidence_fusion | 13.3% | 3.3% | 25.0% | 5.9% | 3.1% | 25.0% | 75.0% | N/A | 0.0% | 0.0% | 100.0% | 0/18 (0.0%) | 0.0% | 0.0% | 0.0% |

Macro metrics use the four verdict classes with one-vs-rest counts; undefined per-class precision/recall contributes zero to the macro average. Macro FPR/FNR average one-vs-rest class rates, treating undefined rates as zero. SAT FPR/FNR treat `SATISFIED` as positive and the other three labels as negative. False-assurance rate is the number predicted SATISFIED among ground-truth non-SATISFIED requirements divided by the count of all ground-truth non-SATISFIED requirements. Classification coverage is the share predicted other than `UNKNOWN`; evidence coverage is the share with explicitly requirement-mapped normalized evidence. Mapping coverage is AST keyword-to-location coverage and is not correctness evidence.

## Requirement extraction and mapping

- Atomic requirement matching: 30 matched out of 30 expected and 30 predicted; precision / recall / F1 = 100.0% / 100.0% / 100.0%.
- Ambiguity detection: 3 true positives, 0 false positives, 1 false negatives; F1 = 85.7%.
- IDs unique: 30/30; original input preserved: 30/30.
- Code candidate links: 29 matches; precision / recall / F1 = 100.0% / 90.6% / 95.1%.
- Unmapped requirement detection: precision / recall / F1 = 25.0% / 100.0% / 40.0%.
- Test-to-requirement links: 23 matches; precision / recall / F1 = 100.0% / 100.0% / 100.0%.
- Untested requirement detection F1: 100.0%.
- Text matching uses one-to-one greedy token-set Jaccard matching with threshold 0.5; near-threshold pairs are exported for human review. The metric does not establish semantic equivalence.
- Candidate code mapping is assessed against manually recorded qualified names and remains separate from verdict correctness.

## Runtime and resource observations

| Stage (per program) | Samples | Average seconds | Median seconds | p95 seconds |
|---|---:|---:|---:|---:|
| extraction_seconds | 25 | 0.00107 | 0.000316 | 0.001091 |
| code_mapping_seconds | 25 | 0.001067 | 0.000844 | 0.002467 |
| test_mapping_seconds | 25 | 0.000425 | 0.000315 | 0.000939 |
| functional_analyzer_seconds | 25 | 0.001083 | 0.000711 | 0.003006 |
| static_analysis_seconds | 25 | 0.001784 | 0.001197 | 0.004124 |
| security_analysis_seconds | 25 | 1.036502 | 1.037429 | 1.046819 |
| pipeline_seconds | 25 | 1.065122 | 1.059997 | 1.084429 |
| functional_execution_seconds | 25 | 0.0 | 0.0 | 0.0 |
| total_seconds | 25 | 1.08094 | 1.070744 | 1.099627 |

- Functional worker results: 24 total; 0 passed, 0 errors, 0 timeouts, 24 not run.
- Program-level errors: 25/25.
- Peak traced runner memory: 970314 bytes; child-process and operating-system memory are not included.
- p95 is emitted only with at least 20 program samples; otherwise it is N/A.
- Test execution durations are summed from worker records and reported separately from extraction, mapping, and pipeline time.

## Confusion matrices

Rows are ground truth; columns are prediction. Label order: SATISFIED, PARTIALLY_SATISFIED, NOT_SATISFIED, UNKNOWN

### A_functional_only

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### B_mapping_only

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### C_static_only

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### C_security_only

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### C_static_security_only

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### D_combined

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### ablation_no_functional

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### ablation_no_mapping

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### ablation_no_static

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### ablation_no_security

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

### ablation_no_evidence_fusion

| Ground truth \\ Prediction | SATISFIED | PARTIALLY_SATISFIED | NOT_SATISFIED | UNKNOWN |
|---|---:|---:|---:|---:|
| SATISFIED | 0 | 0 | 0 | 12 |
| PARTIALLY_SATISFIED | 0 | 0 | 0 | 1 |
| NOT_SATISFIED | 0 | 0 | 0 | 13 |
| UNKNOWN | 0 | 0 | 0 | 4 |

## Planted-pattern security detection

- Evaluated programs: 0
- Accuracy: N/A
- Precision / recall / F1: N/A / N/A / N/A
- This is only a tiny, pattern-specific Bandit check; it is not evidence that a program is secure.

## Per-program analyzer status

| Program | Family | Variant | Functional | Static | Security | Mapping | Errors |
|---|---|---|---|---|---|---|---:|
| sort-correct | sorting | correct | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| sort-contradiction | sorting | incorrect-direction | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| parity-complete | multi-scope | correct | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 3 |
| parity-partial | multi-scope | odd-scope-defect | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 3 |
| invoice-requirement-gap | missing-requirement | total-present-limit-missing | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| symbol-mismatch-correct | mapping-boundary | correct-with-uninformative-name | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| symbol-match-defective | mapping-boundary | matching-name-wrong-behavior | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| omitted-feature | missing-requirement | unimplemented-requirement | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |
| security-eval | security | unsafe-evaluation | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |
| security-literal-safe | security | literal-only-parser | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| runtime-error-requirement | execution-error | valid-input-raises | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| underspecified-no-tests | insufficient-evidence | vague-requirement | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |
| compound-validation-password | correct-implementation | two-atomic-actions | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 4 |
| input-validation-age | correct-implementation | inclusive-boundaries | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 4 |
| file-reading-lines | correct-implementation | utf8-trimmed-nonempty-lines | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |
| positive-data-filter | correct-implementation | stable-positive-filter | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| authentication-token | correct-implementation | registered-token-match | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 3 |
| incorrect-average | incorrect-implementation | returns-sum-instead-of-mean | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| partial-account-validation | partial-implementation | email-checked-age-omitted | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 3 |
| empty-notification | missing-functionality | empty-function-body | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |
| missing-error-handling | incorrect-implementation | invalid-input-raises | COMPLETED_WITH_ERRORS | COMPLETED | TIMEOUT | COMPLETED | 2 |
| ambiguous-examples | ambiguous-requirements | speed-security-usability | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |
| unsafe-subprocess-fixture | security-pattern | shell-true-static-only | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |
| unsafe-deserialization-fixture | security-pattern | pickle-loads-static-only | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |
| hardcoded-demo-credential-fixture | security-pattern | synthetic-placeholder-static-only | COMPLETED | COMPLETED | TIMEOUT | COMPLETED | 1 |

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
- `benchmark-stage-metrics.csv`: extraction, mapping, and runtime measures.
- `benchmark-chart.svg`: verdict accuracy, macro-F1, and classified coverage.
- `benchmark-stage-chart.svg`: extraction and mapping F1 scores.
- `benchmark-runtime-chart.svg`: average measured seconds by stage.
- `benchmark-status-chart.svg`: ground-truth versus combined status counts.
- `benchmark-confusion-matrix.svg`: D_combined confusion counts by class.
- `benchmark-report.html`: standalone report with the embedded charts.
