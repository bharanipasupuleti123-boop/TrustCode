# TrustCode experimental evaluation

This directory contains a reproducible, exploratory evaluation harness for
the current TrustCode implementation. The benchmark is intentionally small
and synthetic. It is suitable for validating the experiment pipeline and
discussing edge cases in a student project; it is not representative evidence
about arbitrary AI-generated software.

## Reproduce the benchmark

From the repository root, install the backend dependencies if needed and run:

```powershell
python -m pip install -r evaluation/requirements-evaluation.txt
$env:TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION = "1"
python -m evaluation.run_benchmark
```

The benchmark runs only its curated, benign source fixtures. The environment
setting explicitly opts into unsandboxed worker execution and must not be used
for untrusted programs. Clear it after running with
`Remove-Item Env:TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION`.

The evaluation requirements pin the directly used backend tools to the
versions observed in the checked-in run. They include the repository's base
constraints, but are not a full transitive lockfile; the result JSON records
the versions actually loaded on each run.

Optional arguments:

```powershell
python -m evaluation.run_benchmark `
  --dataset evaluation/dataset/benchmark.json `
  --output-dir evaluation/results `
  --test-timeout 3 `
  --security-timeout 30
```

The runner invokes the existing requirement extractor, `run_pipeline`,
functional worker, AST mapper, static analyzer, Bandit adapter, evidence
normalizer, and evidence fusion. It stores:

- `evaluation/results/benchmark-results.json`: versions, dataset hash,
  analyzer output, per-requirement predictions, and aggregate metrics.
- `evaluation/results/benchmark-metrics.csv`: one row per configuration.
- `evaluation/results/benchmark-report.md`: metric tables, confusion
  matrices, analyzer status, and limitations.
- `evaluation/results/benchmark-chart.svg`: self-contained SVG chart.
- `evaluation/results/benchmark-report.html`: standalone report with the chart.

The runner records the active Git revision and whether the working tree is
dirty. Preserve the dataset SHA-256, Python and Bandit versions, command-line
timeouts, and Git state when citing a run. Re-running may change elapsed-time
fields produced by workers; timing is not used in the classification metrics.
The benchmark uses no random sampling or network access.

## Dataset and labeling

`dataset/benchmark.json` is versioned synthetic source authored for this
project. It contains **12 program variants and 13 requirement instances**,
including correct and intentionally defective code, a two-scope partial
implementation, an omitted feature, an unmapped-but-correct implementation,
a misleading code-name match, an underspecified requirement, a runtime error,
and a paired unsafe/safe literal parser.

Ground truth is explicit per requirement and includes a `label_basis` and
rationale. Oracle-backed labels use deterministic expected outputs and valid
test inputs. Partial labels require declared sub-scopes and tests for each
scope. Some missing-feature labels use source inspection because no test is
provided; these are inherently more judgment-dependent and must not be
presented as independently validated. The `UNKNOWN` example is deliberately
underspecified and has no oracle. Labels were curated for this benchmark and
have not been independently adjudicated.

The security subset is only a planted-pattern check: `eval` is the positive
case and `ast.literal_eval` is its negative control. The security label says
whether that specific pattern is present, not whether the whole program is
secure. The `eval` program has no functional test and is never executed by the
benchmark. All functional test inputs are benign.

Before using this dataset for a thesis claim, have at least one reviewer who
did not write the examples adjudicate the requirement text, oracle inputs,
expected outputs, and source-inspection labels. Record disagreements and
resolution rules instead of silently changing labels.

## Compared configurations

| ID | Enabled source | Interpretation |
|---|---|---|
| A | Functional tests | TrustCode test results normalized and fused without mapping, static, or security evidence. |
| B | AST/code mapping | Reports keyword-matched code locations. Since mapping is navigation metadata, verdicts remain `UNKNOWN`; mapping coverage is reported separately. |
| C | Static AST observations and Bandit | Observations are normalized and fused. They do not have a requirement-level proof mapping, so they cannot establish functional verdicts. The planted security pattern also has a separate program-level detector metric. |
| D | Full combined pipeline | Actual `run_pipeline` result, including functional, static, security, and mapping stages. |

The ablations remove functional testing, mapping, static analysis, and security
analysis one at a time from D. Mapping removal is expected to leave verdicts
unchanged in the current architecture because mappings do not enter evidence
fusion; this is a measured architectural property, not a bug in the benchmark.
Static/security removal may also leave verdicts unchanged because those
observations are deliberately not promoted to requirement support or
contradiction.

## Metrics and label mapping

The four labels are kept distinct and ordered as
`SATISFIED`, `PARTIALLY_SATISFIED`, `NOT_SATISFIED`, `UNKNOWN`.

- Accuracy is exact multiclass label agreement.
- Precision, recall, and F1 are reported per class using one-vs-rest counts;
  macro values are the arithmetic mean across all four classes. Undefined
  per-class precision or recall is set to zero for the macro calculation.
- False-positive and false-negative rates are reported per class in JSON and
  macro-averaged across the four classes; undefined per-class rates contribute
  zero to the macro average.
- The confusion matrix uses ground truth for rows and predictions for columns.
- False-positive and false-negative rates are additionally reported for a
  binary view where `SATISFIED` is positive and the other three labels are
  negative. Thus an unsupported `SATISFIED` prediction is a false positive;
  predicting `UNKNOWN` for a truly satisfied requirement is a false negative.
- Classification coverage is the share of requirements predicted other than
  `UNKNOWN`. It should be read alongside accuracy: abstaining on hard cases
  can improve accuracy while reducing coverage.
- Evidence coverage is the share with explicitly requirement-mapped normalized
  evidence for that configuration. Mapping coverage is separate AST location
  coverage and must not be interpreted as correctness evidence.
- The security subset reports binary precision, recall, F1, accuracy, and
  false-positive/negative rates only for cases whose Bandit analysis completed.
  Analyzer-unavailable cases are listed as excluded, not counted as negative.

The metric implementation is dependency-free in `metrics.py`. The benchmark is
too small for reliable estimates, confidence intervals, or statistical
significance testing. Do not claim that TrustCode is superior based on these
results.

## Human evaluation proposal

See [HUMAN_STUDY.md](HUMAN_STUDY.md) for a small, consent-based pilot protocol.
No participant data or human-evaluation results are included in this
repository.

## Safety and limitations

The benchmark runner uses TrustCode's worker process for functional tests, but
the project documentation correctly states that this is not a complete
sandbox. Run only the curated benign tests on a disposable, unprivileged
environment. Static analysis parses source but does not execute it. The
unsafe `eval` fixture is scanned by Bandit and is not passed to a test case.

Other limitations include small sample size, synthetic and author-written
examples, label-author bias, lexical AST mapping, only one planted security
pattern, and no broad corpus of real AI-generated submissions. Static/security
observations are not requirement-mapped; this evaluation does not add a new
mapping policy or change TrustCode verdict semantics.
