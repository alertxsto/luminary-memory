# Concepts

Shared domain vocabulary for this project — entities, named processes, and status concepts with project-specific meaning. Seeded with core domain vocabulary, then accretes as ce-compound captures and refreshes learnings; direct edits are fine. Glossary only, not a spec or catch-all.

## Recall

### Strict recall

Recall mode in which a question is answered only when the retrieved evidence supports it. When support is weak or ambiguous the result is an **abstention** rather than the top-ranked row.

### Abstention

A recall outcome meaning the search ran and found nothing it can stand behind. Distinct from an empty result (nothing matched) and an unavailable result (every retrieval strategy failed): only an abstention reports that evidence was sought and judged insufficient.

### Semantic support floor

The minimum dense-similarity score a memory must reach for its embedding to count as evidence for the question. Resolved per embedding model, because the cosine value that separates a real answer from a topically adjacent memory depends on the model. An unmeasured model takes the conservative floor, so it can only abstain more, never answer more.

## Evaluation

### Gold fixture

A versioned set of memories and labelled query cases used to measure retrieval quality. Its labels are the benchmark's ground truth, so once a fixture has informed a threshold it is calibration and regression data, not independent holdout evidence.

### Known limitation case

A **gold fixture** case whose labels the shipped representation cannot separate, marked so its result is reported but excluded from the strict quality aggregates. It keeps its labels and is still executed; the marker records a measurement, it does not relabel the case, and it comes off only when a representation returns the labelled rows.

### Strict aggregate

A benchmark quality metric computed only over cases that count as pass/fail. A **known limitation case** is excluded from strict aggregates but still appears in per-case results, so a measured limitation stays visible without masking a regression in the cases the project can serve.
