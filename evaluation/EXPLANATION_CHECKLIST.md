# Manual explanation review checklist

Use this checklist on each report explanation included in a benchmark run.
The reviewer should inspect the serialized evidence records and source file,
not only the wording of the explanation. Record the run ID, program ID,
requirement ID, reviewer, and review date with each completed checklist.

For each explanation, mark **Yes**, **No**, or **Not applicable**:

1. Does every evidence ID named by the explanation exist in the result JSON?
2. Does each named evidence record refer to the requirement being explained?
3. Are functional outcomes described with their actual status, including
   `NOT_RUN`, errors, timeouts, and failed assertions?
4. Are source file and line references present in the evidence record and
   consistent with the submitted source?
5. Are contradictory findings preserved alongside supporting findings?
6. Does the explanation identify absent evidence when evidence is insufficient?
7. Does the explanation avoid presenting a candidate AST mapping or test link
   as proof that the behavior is correct?
8. Does the stated verdict follow from the cited evidence and the documented
   evidence-fusion rules?
9. For `UNKNOWN`, does the explanation state what evidence is missing or why
   the available evidence cannot resolve the requirement?
10. Is any claim in the explanation unsupported by its evidence records?

Report counts for reviewed explanations, Yes/No/Not applicable responses, and
reviewer disagreements. Resolve disagreements through a documented second
review. Do not turn the checklist into an automated score based on explanation
wording alone. No manual explanation-review results are included in this
repository.
