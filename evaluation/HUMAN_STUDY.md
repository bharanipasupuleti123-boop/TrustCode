# Proposed pilot: requirement-level explanation usability

## Research question

Can a reader correctly interpret a TrustCode requirement verdict and its
supporting, contradicting, or insufficient evidence, and do the explanations
help the reader decide what to inspect next?

This is a proposed pilot protocol, not a report of completed human research.

## Participants and ethics

- Recruit approximately 8-12 adult participants with basic Python familiarity.
  Treat this as a feasibility sample, not a powered effectiveness study.
- Obtain informed consent before collecting responses. Explain the task,
  voluntary participation, withdrawal, data retention, and intended use.
- Follow the institution's research-ethics review requirements before
  recruitment. Do not collect names, student IDs, employer details, or other
  unnecessary identifiers.
- Store responses under random participant codes, separately from any consent
  records. Delete raw data on a stated schedule.

## Design and procedure

Use a within-subject, counterbalanced pilot. Prepare 4-6 short requirement
scenarios from the benchmark, including satisfied, partial, contradicted, and
unknown outcomes. For each participant, show paired views of equivalent
evidence:

1. A verdict-only view with the requirement and status.
2. The same content with the TrustCode explanation and traceable evidence.

Counterbalance which view appears first and rotate scenarios so participants
do not see the same scenario twice in immediate succession. Do not alter the
underlying verdict or evidence between views. Give participants a short
practice example that is not included in the analysis.

For each view, ask participants to:

- identify the requirement's status;
- identify whether evidence supports, contradicts, or is insufficient;
- identify one missing test or evidence gap, if shown; and
- choose the next action they would take.

Then ask them to rate clarity, usefulness, confidence, and perceived effort on
five-point agreement scales, and collect an optional free-text comment. Keep
the questionnaire exploratory and do not describe the custom items as a
validated psychometric scale.

## Measures and analysis

- Primary descriptive measures: status/evidence comprehension accuracy and
  task completion time by view.
- Secondary descriptive measures: item-level Likert response distributions,
  median and interquartile range, plus a qualitative summary of comments.
- Report participant and scenario counts, missing responses, exact questions,
  view order, and any protocol deviations.
- With this small convenience sample, emphasize descriptive results and
  participant feedback. Do not infer population-level effects or claim
  statistical superiority. If inferential comparisons are later planned,
  pre-register the hypotheses, outcome, exclusion rules, and power analysis.
- Have a second researcher independently code free-text feedback where
  feasible; document the codebook and disagreements.

## Materials and safeguards

Use only synthetic benchmark scenarios. Tell participants that `UNKNOWN`
means insufficient evidence, not a failed implementation. Do not ask them to
run submitted code or assess real personal data. Provide an accessible
alternative for participants who cannot use the default report interface.

## What to publish

Publish the de-identified aggregate data, questionnaire, scenario order,
analysis script, consent/ethics statement, and protocol deviations only when
approved by the institution and consistent with participant consent. Do not
include raw free-text that could identify a participant.
