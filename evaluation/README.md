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
python -m evaluation.run_benchmark
```

Functional benchmark cases execute only on Linux hosts with Bubblewrap
(`bwrap`) installed and a Python runtime under `/usr`. On unsupported hosts,
functional results are honestly reported as `NOT_RUN`; no setting can enable
unsandboxed execution.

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
- `evaluation/results/benchmark-stage-metrics.csv`: extraction, mapping, and
  runtime metrics in long form.
- `evaluation/results/benchmark-chart.svg` and
  `evaluation/results/benchmark-stage-chart.svg`: self-contained SVG charts.
- `evaluation/results/benchmark-runtime-chart.svg`: measured average runtime
  by pipeline stage.
- `evaluation/results/benchmark-status-chart.svg`: ground-truth and full-pipeline
  verdict distributions.
- `evaluation/results/benchmark-confusion-matrix.svg`: D_combined confusion
  counts by verdict class.
- `evaluation/results/benchmark-report.html`: standalone report with both
  metric charts, runtime chart, status distribution, and confusion matrix.

The runner records the active Git revision and whether the working tree is
dirty. Preserve the dataset SHA-256, Python and Bandit versions, command-line
timeouts, and Git state when citing a run. Re-running may change elapsed-time
fields produced by workers; timing is not used in the classification metrics.
The benchmark uses no random sampling or network access.

## Dataset and labeling

`dataset/benchmark.json` is versioned synthetic source authored for this
project. It currently contains **25 program variants and 30 requirement
instances** across input validation, password hashing, arithmetic, file
handling, data processing, authentication, partial and incorrect
implementations, missing behavior, ambiguity, and planted security patterns.
The set includes a two-scope partial implementation, an omitted feature, an
unmapped-but-correct implementation, a misleading code-name match, an
underspecified requirement, a runtime error, a paired unsafe/safe literal
parser, and static-only subprocess, pickle, and synthetic credential fixtures.
The security fixtures are never executed. File handling has source-inspection
ground truth because the current functional runner does not provide a file
fixture interface.

Ground truth is explicit per requirement and includes the original input,
expected atomic text, unique requirement ID, ambiguity label, candidate
qualified code locations, expected functional test IDs, relevant expected
evidence, verdict, label basis, and rationale. Samples include known ambiguity
and limitation notes. Test mapping labels are stored as expected
test-ID-to-requirement-ID links. Oracle-backed
verdicts use deterministic expected outputs and valid test inputs. Some
missing-feature labels use source inspection without a test; they are more
judgment-dependent and must not be presented as independently validated.
Labels were manually reviewed against each synthetic source and oracle, but
have not been independently adjudicated. The `UNKNOWN` cases are deliberately
underspecified and have no oracle.

Extraction matching is deterministic one-to-one greedy matching by token-set
Jaccard similarity with a 0.5 threshold. Near-threshold pairs are written to
raw JSON for human review. This is a screening rule, not a semantic oracle.
Candidate code mappings are scored as `(requirement_id, qualified_name)` pairs
against manually annotated locations. Test links and untested-requirement
identification are scored separately from test pass/fail outcomes.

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
| C1 | Static analysis only | TrustCode static observations normalized and fused alone; they are not treated as functional proof. |
| C2 | Security analysis only | Bandit observations normalized and fused alone; findings are not treated as requirement-level proof. |
| C | Static AST observations and Bandit | Observations are normalized and fused. They do not have a requirement-level proof mapping, so they cannot establish functional verdicts. The planted security pattern also has a separate program-level detector metric. |
| D | Full combined pipeline | Actual `run_pipeline` result, including functional, static, security, and mapping stages. |
| E | No-fusion test baseline | Direct classification from explicit functional test outcomes without `assess_requirements`; `NOT_RUN`, errors, or timeouts remain `UNKNOWN`. This is a transparent test-only baseline, not a same-source ablation of every evidence type. |

The ablations remove functional testing, mapping, static analysis, and security
analysis one at a time from D. Mapping removal is expected to leave verdicts
unchanged in the current architecture because mappings do not enter evidence
fusion; this is a measured architectural property, not a bug in the benchmark.
Static/security removal may also leave verdicts unchanged because those
observations are deliberately not promoted to requirement support or
contradiction. The no-fusion baseline uses direct test outcomes because the
current architecture does not offer a public switch that bypasses fusion while
retaining every evidence source. It must not be interpreted as a controlled
same-input ablation of all sources.

## Metrics and label mapping

The four labels are kept distinct and ordered as
`SATISFIED`, `PARTIALLY_SATISFIED`, `NOT_SATISFIED`, `UNKNOWN`.

- Accuracy is exact multiclass label agreement.
- Precision, recall, and F1 are reported per class using one-vs-rest counts;
  macro values are the arithmetic mean across all four classes. Undefined
  per-class precision or recall is set to zero for the macro calculation.
  Weighted F1 averages per-class F1 by ground-truth support.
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
- False-assurance rate is the number of ground-truth non-`SATISFIED`
  requirements predicted `SATISFIED`, divided by the count of all
  ground-truth non-`SATISFIED` requirements. Both counts are emitted with the
  rate.
- Runtime reports per-program average and median for extraction, code mapping,
  test mapping, functional analyzer, static analysis, security analysis,
  remaining pipeline work, summed worker test time, and total work. p95 is
  omitted below 20 programs. `tracemalloc` reports runner Python allocations;
  it excludes worker and operating-system memory.

The metric implementation is dependency-free in `metrics.py` and
`intelligence.py`. The harness writes machine-readable JSON and CSV, Markdown
and HTML reports, and SVG charts without adding a charting dependency. The
benchmark is small and synthetic, so its estimates are not reliable for broad
claims; it does not support confidence intervals or statistical significance
claims. Do not claim that TrustCode is superior based on these results.

## Human evaluation proposal

See [HUMAN_STUDY.md](HUMAN_STUDY.md) for a small, consent-based pilot protocol.
No participant data or human-evaluation results are included in this
repository.

Use [EXPLANATION_CHECKLIST.md](EXPLANATION_CHECKLIST.md) to manually review
whether explanations are grounded in evidence IDs, source locations,
contradictions, missing evidence, and the documented fusion rules. The
repository contains no completed human explanation-review results.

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
