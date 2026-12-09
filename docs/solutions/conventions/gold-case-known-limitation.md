---
title: Reclassify an unseparable gold case as a known limitation, never relabel it
date: 2026-12-08
category: conventions
module: recall evaluation
problem_type: convention
component: testing_framework
severity: medium
applies_when:
  - "A gold-fixture case returns topically related rows instead of the labelled answer, and no floor or threshold change separates them"
  - "You are about to change a relevance label so a benchmark aggregate improves"
  - "A candidate representation change is proposed as the fix for one failing gold case"
tags: [recall, gold-fixture, known-limitation, benchmark-governance, embedding-model]
---

# Reclassify an unseparable gold case as a known limitation, never relabel it

## Context

`release_paraphrase` in `benchmarks/gold_extended.jsonl` asks "Where does a
deploy go after review?" and labels the two deploy-target memories as relevant.
On the default embedding model the three release-process memories rank above
both of them, and the case returns three wrong rows instead of an abstention.

Issue #34 named three options: index the structured claim instead of the whole
sentence, adopt a larger embedding model, or reclassify the case with a
documented rationale. It also required that a reclassification never be silent.

## Guidance

Measure every option the issue names before taking the reclassification, and
record the measurements where the fixture lives. Only then mark the case.

A case that survives that measurement is marked `known_limitation: true` in the
fixture. It keeps its labels, stays in the fixture, and is still executed and
reported. `benchmarks/run_benchmarks.py` excludes only its result from the
strict aggregates and reports `known_limitation_cases` so the exclusion is
visible. The measured rationale goes into the fixture's `meta.known_limitations`
and the tracked recall guide (`docs/recall.md`); `benchmarks/README.md` states
the flag contract and points at the fixture rationale.

Removing the flag is a new measurement, not a cleanup. The flag is the
benchmark's statement that the shipped representation cannot separate the case;
when a representation does, the case returns the labelled rows and the flag
comes off in the same change that makes it true.

## Why This Matters

A relevance label is the benchmark's only ground truth. Editing one to make an
aggregate look better destroys the signal that aggregate exists to carry: the
next person tuning retrieval would be measured against a question the store no
longer answers. Marking the case instead keeps the evidence — the fixture still
says what the right answer is, and the report still shows the failure — while
stopping a known, measured limitation from masking a regression in the cases
the project can actually serve.

Silence is the failure mode either way. A deleted case and a silently relabelled
case both leave a future reader unable to tell a real improvement from a
benchmark that stopped asking.

## When to Apply

- A gold case fails and the candidate rows are topically related rather than
  off-topic, so the query itself is ambiguous to the representation.
- A floor, gate, or fusion change fixes the case only by breaking other cases
  in the same fixture.
- A representation change is proposed for one failing case; measure it on the
  whole fixture before adopting it, because a model that wins the case can
  lose the no-answer band.

Do not apply this to a case whose answer is simply missing from the store, or
to one that a real defect in eligibility, scoping, or ordering caused. Those
are defects to fix, and the flag would hide them.

## Examples

Measured on `release_paraphrase`, best distractor against the correct row:

| Representation | Best distractor | Deploy fact |
| --- | ---: | ---: |
| default model | `bg_release-review` 0.6389 | 0.3697 / 0.3584 |
| curated per-claim text index | `bg_release-review` 0.655 / `bg_rollback` 0.528 (two forms) | 0.284–0.330 |
| `multilingual-e5-large` | `bg_rollback` 0.804, `bg_release-review` 0.791 | 0.767 |
| `Qwen3-Embedding-0.6B` | `bg_release-review` 0.648 | 0.436 |
| `embeddinggemma-300m` | `bg_rollback` 0.543, `bg_release-review` 0.539 | 0.341 |

Every option kept at least one distractor above the correct row, so the case
was flagged rather than fixed or relabelled. The claim-text row was measured in
two forms and each keeps a distractor first: a compact triple puts
`bg_rollback` at `0.528` against `0.284`/`0.330`, and one that keeps the source
articles puts `bg_release-review` at `0.655` against `0.298`/`0.326`. The
fixture keeps `"relevant": ["deploy_production_u1", "indonesian_fact"]` and
gains `"known_limitation": true`; the strict aggregates exclude it and the
report names the count.

Contrast with the correct handling of a case that did separate: the 0.3.5
default-model switch made `latest_only` and `preference` pass without touching
their labels, so those stayed strict pass/fail cases.

## Related

- `benchmarks/README.md` — the tracked statement of the flag contract.
- `docs/recall.md` — the full measurement narrative for this case.
- `tests/test_gold_benchmark.py` — pins that a flagged case stays visible but
  does not move the strict aggregates.
- Issue #34 (option 3) and PR #35; PR #33 corrected the earlier floor claim.
