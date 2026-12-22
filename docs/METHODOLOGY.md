# TrustCode methodology

This document describes the implemented heuristics and evidence rules. It
distinguishes navigation metadata from evidence that can change a requirement
verdict.

## Requirement extraction

`backend.requirements.extractor.extract_requirements` splits input at sentence
terminators (`.`, `!`, `?`, `;`) and newlines, then checks coordinated `and`
clauses against a fixed list of action verbs. When both sides contain a known
action and the right side begins with an allowed modal/adverb prefix, it
duplicates the shared subject/modal and emits separate atomic texts. Each
record keeps the complete original input, receives a sequential `REQ-###` ID,
and gets lower-case keywords after punctuation and stop-word removal.

Ambiguity detection is a fixed phrase/pattern list for terms such as
“approximately”, “various”, “appropriate”, “fast”, and “secure”. A match sets
`is_ambiguous` and supplies a phrase-based reason. It is a transparent
lexical heuristic: it does not establish semantic ambiguity, infer hidden
requirements, or guarantee that a compound sentence was decomposed correctly.
Priority defaults to `MEDIUM`; extraction does not infer priority from the
input.

## AST mapping

`backend.mapping.ast_mapper` calls `ast.parse` and visits functions, methods,
classes, imports, and assignments. It records qualified names, line ranges,
docstrings, parameters and identifiers. It tokenizes identifiers such as
`finalCheckout` and compares location terms with requirement keywords. A
matching location is labelled `candidate`; no match is listed as unmapped.
Invalid Python returns `parsed=false` with a syntax error summary. Submitted
source is not imported or executed during this stage.

## Test mapping

`backend.mapping.test_mapper` accepts an array or a `test_cases`/`tests`
wrapper. A test's explicit `requirement_id` or `requirement_ids` is recorded as
an `explicit` association when the ID exists. Otherwise, overlap between
keywords from the test description and requirement terms creates an `inferred`
candidate. Coverage output keeps explicit references, inferred candidates,
and uncovered requirements separate. Aggregate mapping coverage may include
both explicit and inferred links and must not be interpreted as test success.

## Functional and static evidence

The functional runner validates structured JSON arguments and an expected
value. Passing cases linked to a requirement can support it. A failing case
contradicts only when `expected_behavior_valid` is explicitly `true`; without
that assertion the failure is insufficient evidence. `ERROR`, `TIMEOUT`, and
`NOT_RUN` are insufficient, never a contradiction. On a host without the
required sandbox, submitted tests remain `NOT_RUN`.

The structural analyzer and Bandit produce source observations. They retain
tool status, finding details, and locations. The absence of findings is not a
security guarantee. Static, AST, and quality records are treated as
`INSUFFICIENT` by fusion. Security evidence can affect a verdict only when the
requirement is explicitly classified as security-related and the evidence's
security relevance is explicitly confirmed.

## Evidence normalization and fusion

`normalize_evidence` creates validated records with source, evidence type,
relationship, confidence, requirement ID, location, and original tool data.
It copies a requirement ID only from an explicit field. It does not associate
findings to requirements by text, filename, or code mapping.

`assess_requirements` uses only evidence explicitly mapped to each requirement:

| Mapped evidence | Verdict |
|---|---|
| No mapped evidence or only insufficient observations | `UNKNOWN` |
| Direct contradiction and no support | `NOT_SATISFIED` |
| Support with no gaps or conflict | `SATISFIED` |
| Partial support | `PARTIALLY_SATISFIED` |
| Support and contradiction on the same/undeclared scope | `UNKNOWN` |
| Support and contradiction on distinct declared sub-scopes | `PARTIALLY_SATISFIED` |
| Support on only some declared sub-scopes | `PARTIALLY_SATISFIED` |

An assessment is scoped to the supplied requirement and test evidence. A
`SATISFIED` result means available mapped evidence supports the tested scope,
not that all behavior is correct. The generated report recomputes verdicts
from the evidence records and only retains the supplied assessment status when
it agrees with the evidence-derived result.

## Trust Score formula

Let `C` be the set of requirements whose verdict is not `UNKNOWN`. Each
requirement receives `p(r) = 100` for `SATISFIED`, `50` for
`PARTIALLY_SATISFIED`, and `0` for `NOT_SATISFIED`:

```text
Trust Score = round(sum(p(r) for r in C) / |C|)
```

If `|C| = 0`, the score is `N/A`. Unknown requirements are excluded, so the
score must be read alongside the number and proportion of requirements with
conclusive evidence.

## Benchmark methodology and result

The benchmark is deterministic and synthetic. It has manually labelled
requirement text, ambiguity, code locations, test links, and expected verdicts
for 25 programs and 30 requirement instances. The evaluation runner compares
extraction, AST candidate mapping, test mapping, verdict classes, analyzer
coverage/status, and stage timing. It includes baseline configurations and
ablations, but mapping/static/security observations intentionally do not
directly decide verdicts in this implementation.

The latest checked-in report is
[`../evaluation/results/benchmark-report.md`](../evaluation/results/benchmark-report.md).
That recorded Windows run had zero executed functional cases and 25 program
errors; Bandit hit its 1-second configured timeout. The combined verdict
accuracy was 13.3%, with all predicted verdicts `UNKNOWN`. These numbers expose
the unsupported local worker and analyzer conditions; they do not show that
the framework performs well in production. For dataset, metric definitions,
label caveats, and reproduction commands, see
[`../evaluation/README.md`](../evaluation/README.md).
