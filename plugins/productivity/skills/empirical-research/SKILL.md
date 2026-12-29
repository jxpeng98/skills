---
name: empirical-research
description: "Turn project goals into acceptance tests and evaluate a proposal with existing evidence, experiments or paired benchmarks."
---

# Empirical Research

Identify the decision and what observation could reverse it. Look for
constraints and success criteria in the brief, project guidance and prior
decisions. A precedent may reflect a one-off constraint. Treat inferred
rules and new thresholds as proposals. When asked to record decisions,
use the project's existing records.

**Define success.** Connect the subsystem measure to the user's outcome.
State the population, baseline, measurement window and what must stay true.
For qualitative goals, give a pass and a counterexample. Keep post hoc
criteria visible and test them on fresh evidence. A planning request ends
with the plan.

**Test the difference.** Use existing evidence first. If needed and in
scope, run the smallest comparison that could disprove the claim. Match
inputs, vary one factor, check a likely failure case and repeat noisy runs.
Verify output fidelity alongside speed. Count failures in the denominator.
If only successes are timed, check whether the successful cases changed.

For paired timing data, `python scripts/compare_runs.py FILE.csv` from
this directory compares both cohorts. Use one row per attempted pair with
header `id,baseline,candidate`. Supply nonnegative times in the same unit
or `failed` for an observed failure. Investigate missing measurements
separately. The script cannot verify equivalent outputs.

**Decide.** Show each result against its criterion and how to reproduce it.
Separate observations from possible causes. A failed hard constraint blocks
adoption. If evidence is inconclusive, specify the smallest follow-up and
both decision branches. Say which observable result would rule the proposal
out even if the headline metric improves. A recommendation grants no rollout
authority.
