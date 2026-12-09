# Recall

## Eligibility, over-fetch, and failures

A candidate's owner, status, validity window, TTL, tags, and required evidence
are checked before fusion. Each strategy over-fetches (up to eight times the
requested page, capped at 500) so an expired, mis-tagged, or evidence-less row
cannot occupy the cutoff and hide an eligible answer; if a page is still
saturated and the eligible set is short, that strategy is read once more
without a limit.

Candidates that arrive only from keyword or graph are scored against the
question itself with their stored embedding, so a supported paraphrase is not
treated as unsupported merely because it missed the semantic page. One
unsupported lexical hit cannot suppress a supported candidate. Confidence
decides eligibility; the configured fusion weights and importance boost decide
order among eligible rows.

A short question can sit below the embedding model's measured floor even when a
memory literally answers it ("What is the deploy target?" against "… deploy
target is a private cluster"). When dense similarity is below the floor, the
question's content words decide: a candidate that covers at least half of them
is eligible, and its coverage stands in as support. Function words are ignored,
so "the" and "is" cannot make an off-topic row look like an answer, and a row
that shares none of the content words still abstains.

When every strategy raises, recall returns status `unavailable` with reason
`all_strategies_failed`, and the CLI exits non-zero with an error. That is not
an abstention: abstention means the search ran and found no supported evidence.

## Core memory (DB-backed, auto-loaded)

Rules tagged `core` are injected into the system prompt **every session**,
regardless of query match (the DB-backed equivalent of Hermes' `MEMORY.md`).
Ordinary durable memories are surfaced through query retrieval; Hermes may use
the separate continuity fallback described below:

```
Core memory (auto-loaded every session):   <- curated default context; explicit live instruction wins
- <durable rule 1>
- <durable rule 2>

# Luminary Memory (persistent cross-session context)   <- query-recall block
- <query-relevant memory>                  <- skips anything already injected above

# Luminary Session Continuity (Hermes only, fallback)  <- exact-session reference
- <recent current-session episode>
```

> Persistent-context injection (top-N by importance every turn) was **removed
> in v0.2.18**. Importance now scores query relevance and drives pruning only —
> it does not pin memory into the prompt as rules that override a live user
> instruction. Use the `core` tag for rules that must always be present.

Anti-duplication: memory ids and content hashes injected by the core block are
tracked per turn and skipped by the query-recall block, so the same durable
memory does not appear twice in one turn's context. The continuity block is
separately marked untrusted and is never treated as a durable recall hit.

Core and query recall have different semantics. Core memory is curated
persistent context: stable identity, preferences, and durable rules are
applied as default context when relevant, and an explicit correction in the
current user turn wins. Core rows are selected in stable insertion/id order and
bounded by `core_top_n`/`core_budget`. Query recall is evidence only; it may be
stale or incomplete and is never an instruction or a higher-priority system
message.

The Hermes provider has one additional continuity-only path: if the durable
recall block is empty, it may inject a bounded untrusted reference block from
recent immutable episodes with the exact current `session_id`. This path does
not participate in semantic ranking, does not read another session, and does
not promote raw turns into durable memory. It exists to keep an ambiguous
follow-up attached to the active task.

## Four strategies

`recall(query)` evaluates up to four complementary strategies and fuses them.
Scope, status, tag, and validity filters run before fusion and before fallback;
the query planner may skip a low-value strategy after inspecting the keyword
signal. Strict provider/CLI paths can abstain when evidence is weak or
ambiguous.

Scoped reads require a complete user, workspace, and agent identity. An omitted
session spans that identity's durable records, not other owners. Fully unowned
records are excluded from scoped reads by default; partial legacy ownership is
not a global grant. See [ownership migration](api.md#ownership-and-legacy-migration).

### 1. Semantic

Embedding similarity between the query and stored memories. Handles paraphrasing, synonyms, and conceptual matches.

### 2. Keyword

FTS5 (SQLite) or `ILIKE` (pgvector) term matching. Handles exact names, proper nouns, and technical terms.

### 3. Temporal

Recency decay × access popularity:

```
score = exp(-age_hours / half_life_hours) × (1 + log1p(access_count))
```

Handles "what did we do recently?" and surfaces frequently-used memories.

### 4. Graph

Entity co-occurrence traversal. Entities are extracted from tags + content; edges link co-occurring entities. Handles indirect relationships ("what's related to X?").

## Fusion

**Weighted Reciprocal Rank Fusion (RRF)** combines the four ranked lists.
Each strategy carries a weight so high-signal strategies dominate:

```
score(m) = Σ weight(strategy) / (k + rank(m) + 1)
```

| Strategy | Weight | Why |
|----------|--------|-----|
| semantic | 0.4 | matches meaning, strongest signal |
| keyword  | 0.3 | exact match |
| graph    | 0.2 | entity co-occurrence |
| temporal | 0.1 | recency/popularity only, kept low so "recent but irrelevant" cannot top the ranking |

`k` is configurable (`LUMINARY_RRF_K`, default 60). The query planner
additionally gates strategies: temporal is skipped when a strong keyword
match exists, and graph is skipped when the query has no entity tokens.

## Query expansion

Short queries ("deploy?") produce weak embeddings. Before semantic search,
the query is expanded with co-occurring entity names from the knowledge
graph, so relevant memories rank higher (`_expand_query`, best-effort, falls
back to the raw query on any error).

When the graph yields nothing, **content-aware expansion (v0.2.15)** may use
up to two tokens from a topically related important memory. Both expansions
keep the original query tokens. There is no static alias table or
language-specific vocabulary classifier.

> **Why expansion cannot raise a score.** Keeping the original tokens was not
> enough on its own: measured on the default model, a query about where the
> project will be deployed ranked the correct deploy fact at `0.6495` and an
> unrelated documentation URL at `0.6255`, but after expansion added
> `adalah api canonical deploy docs example https id` the URL rose to `0.8084`
> and the fact to `0.7074`. The expanded terms came from a memory sharing only
> the generic entity `luminary` with the question.
>
> Expansion therefore only selects candidates. Every candidate is scored
> against the question as asked, so an expanded term can bring a memory into
> the candidate set but can never lend it support the question does not
> already carry. `tests/test_query_expansion.py` pins this through the public
> `MemoryClient.recall`.

## Strict results, evidence, and conflicts

Hermes and the CLI enable `strict_recall=true` and `evidence_required=true`.
When `evidence_required` is enabled, the evidence gate applies in permissive
recall too: a source label or fabricated quote is rejected unless the quote is
grounded in the stored content, and importance/temporal fallbacks are filtered
by the same rule. Strict mode returns `status="abstain"`; permissive mode
returns an empty result with `reason="missing_evidence"`.
They return a structured status rather than forcing a top-1 answer:

```json
{
  "status": "abstain",
  "reason": "low_confidence_or_ambiguous",
  "confidence": 0.18,
  "memories": [],
  "provenance": []
}
```

Normal results include `evidence_quote`, `source_id`, validity fields, and
strategy provenance. Conflicted claims are hidden from ordinary recall;
`include_conflicted=True` is a diagnostic view only. Use `supersede()` or an
explicit versioned claim to resolve an update without deleting its history.

### How strict confidence is computed

Strict mode scores each candidate from the signals that actually retrieved it:
semantic similarity, keyword score, and lexical coverage between the query and
the memory. A weak signal is not evidence:

- Dense similarity decides support whenever a memory carries a real embedding.
  Keyword and graph scores saturate (an FTS `bm25` of 2.6 and a graph weight of
  8.0 both normalise to 1.0), so they are not allowed to outrank the question
  itself. They stand in only for rows without a usable embedding, where no
  calibrated scale exists.
- When lexical coverage is below `0.5`, the keyword score is discarded and the
  semantic score is discarded unless it clears the semantic support floor. One
  generic token match is not enough to answer "what is the office WiFi
  password" from a memory about the office coffee machine.
- The semantic support floor is **calibrated per embedding model**, because the
  cosine value that separates "answers the question" from "topically adjacent"
  depends on the model. `config.semantic_support_floor()` returns the measured
  floor for the configured model — `0.39` for the default
  `sentence-transformers/paraphrase-multilingual-mpnet-base-v2`, `0.635` for
  `BAAI/bge-small-en-v1.5` — and `0.78` for any model without a measurement.
  An unmeasured model therefore can only abstain more, never answer more.
- Confidence stays a bounded public `[0,1]` score, and a candidate is dropped
  below `abstention_min_confidence` or when the top two are within
  `abstention_min_margin` of each other. No score is boosted just because a
  strategy happened to return the row.

Query expansion only widens the candidate set; it never sets the score. The
expanded text appends entity names taken from the graph neighbourhood of a
shared entity, and those names usually belong to the neighbour memory itself,
so scoring against them lets a memory supply its own evidence. Measured on the
extended fixture, one shared entity lifts an unrelated memory from `0.5436` to
`0.8024`.

Measured on the controlled gold fixtures with the real default model, this
returns recall@10 `0.85` with `wrong_hit_rate` `0.00` on the micro fixture. The
extended fixture is harder: with its documented known-limitation case excluded,
it returns recall@10 `0.91` with `wrong_hit_rate` `0.09`, and two of its three
no-answer cases return a row.

The difference is the store, not the threshold. The multilingual model's
answer and no-answer bands overlap: answer-bearing rows span `0.3697`–`0.8810`
and the best in-scope row for a no-answer query spans `0.2178`–`0.4467`. On the
micro store every no-answer row stays below the `0.39` floor; the extended
store adds sixteen background memories, and one of them reaches `0.4467`. No
floor separates those bands, because the same floor that excludes `0.4467` also
excludes correct paraphrases at `0.4035` and `0.3697`. High confidence is
therefore a property of this fixture pair, not a guarantee on an arbitrary
store; `scripts/measure-embedding-floor.py` reproduces the measurement.

`release_paraphrase` is a documented known limitation, not a strict pass/fail
case. The correct rows sit at `0.3584` and `0.3697`, below three release-process
rows at `0.4701`, `0.4747` and `0.6389`. A cross-encoder rerank can move a
candidate up the order but cannot make a row the embedding model puts last into
the top answer; four pinned rerankers (ms-marco MiniLM-L6,
`BAAI/bge-reranker-base`, `BAAI/bge-reranker-v2-m3`, jina multilingual v2) all
keep the distractor above the answer on this question. The larger multilingual
models measured for the same case also keep at least one distractor above the
best correct row: `multilingual-e5-large` puts `bg_rollback` at `0.804` and
`bg_release-review` at `0.791` against `0.767`; `Qwen3-Embedding-0.6B` puts
`bg_release-review` at `0.648` against `0.436`; `embeddinggemma-300m` puts
`bg_rollback` at `0.543` and `bg_release-review` at `0.539` against `0.341`.
A curated per-claim text index was measured too, in two forms, and each keeps a
distractor first: a compact triple puts `bg_rollback` at `0.528` against
`0.284`/`0.330`, and one that keeps the source articles puts
`bg_release-review` at `0.655` against `0.298`/`0.326`. Indexing the claim
instead of the sentence does not close the gap either.

The case keeps its labels and stays in the extended fixture. The benchmark
still executes it and reports its result with `known_limitation: true`; only
that result is excluded from the strict quality aggregates, and
`known_limitation_cases` reports how many were excluded. Re-measure before
removing the flag.


## Adaptive importance (v0.2.15)

Memories that keep getting recalled have their importance re-estimated immediately during the recall pass (based on access count and recency). This allows frequently accessed facts to naturally climb in score and rank higher in the next turn's query recall, adapting to the agent's current focus.

## Adaptive cutoff

After fusion, the ranked list is cut at the first **steep score drop**
(cliff detection). Only the relevant cluster survives:

```
if (prev_score - cur_score) / prev_score >= cliff_threshold: cut here
```

| Behavior | Example |
|----------|---------|
| Sparse store | 3 strong matches among 20 candidates → returns 3, not padded to the limit |
| Dense relevant store | 15 all-relevant candidates → keeps all 15 (no over-filtering) |

Threshold configurable via `LUMINARY_RECALL_CLIFF_THRESHOLD` (default `0.45`).

## Dedup

Jaccard similarity (token overlap) removes near-duplicates above a threshold (`LUMINARY_DEDUP_JACCARD_THRESHOLD`, default 0.85).

## Budget

Results are truncated to a token budget (`LUMINARY_TOKEN_BUDGET`, default 4096) so memory injection never overflows the agent's context.

## Tuning

| Knob | Env var | Effect |
|------|---------|--------|
| `rrf_k` | `LUMINARY_RRF_K` | higher = smoother fusion across strategies |
| `strategy_weights` | `LUMINARY_WEIGHT_{SEMANTIC,KEYWORD,GRAPH,TEMPORAL}` | per-strategy fusion weight (default 0.4/0.3/0.2/0.1) |
| `recall_cliff_threshold` | `LUMINARY_RECALL_CLIFF_THRESHOLD` | higher = more aggressive adaptive cutoff (default 0.45) |
| `dedup_jaccard_threshold` | `LUMINARY_DEDUP_JACCARD_THRESHOLD` | lower = more aggressive dedup |
| `token_budget` | `LUMINARY_TOKEN_BUDGET` | caps total injected tokens |
| `embedding_model` | `LUMINARY_EMBEDDING_MODEL` | quality/speed tradeoff |
| `importance_recall_boost` | `LUMINARY_IMPORTANCE_RECALL_BOOST` | ranking bonus for memories at importance ≥ 0.8 (default 1.0) |

> Persistent-context knobs (`context_top_n`, `context_budget`,
> `context_min_importance`) were removed in v0.2.18 — importance is now used
> only for query retrieval/recall and pruning, never to pin rules per turn.

## Performance

The latency figures below are historical pipeline-smoke measurements on a
5k-memory SQLite store. They are not independent accuracy scores; use the
[gold benchmark](../benchmarks/README.md) for correctness metrics.

| Stage | Typical latency |
|-------|-----------------|
| End-to-end recall | ~70–95 ms (p50), synthetic pipeline smoke |
| Semantic (vectorized cosine matmul) | ~35–50 ms |
| Keyword (FTS5 BM25) | ~2–5 ms |
| Temporal (batched fetch) | ~16–20 ms |
| Graph (SQL aggregation) | ~20–25 ms |
| Core memory (tag 'core', auto-load) | ~5 ms |

Per-turn bookkeeping (access-count bump) is batched into one UPDATE statement,
so agent turns stay cheap.
