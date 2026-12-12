# Configuration reference

This page documents **every** configuration input for luminary-memory, where it
can be set, its default, and what changing it actually does. It is the single
authoritative list, generated from the two real sources of truth:

- `src/luminary_memory/config.py` → `Settings` dataclass (library-level, read
  from `LUMINARY_*` environment variables).
- `src/luminary_memory/hermes/config.py` → `_DEFAULTS` (Hermes provider config,
  persisted to `$HERMES_HOME/luminary/config.json` and surfaced in the
  dashboard).

There are two layers by design:

1. **Library settings** (`Settings` + `LUMINARY_*` env vars) control the core
   engine: recall, embeddings, consolidation, pruning, LLM enrichment.
2. **Provider config** (`config.json` + dashboard) controls how the provider
   hooks into Hermes: which AI agent session triggers auto-recall and automatic
   turn curation,
   what gets injected into the system prompt, and LLM endpoint settings.

---

## Tables of contents

| Layer | Where set | Link |
|-------|-----------|------|
| Optional config file | `~/.luminary/luminary.env` (native integrations + CLI) | [section below](#config-file-for-native-integrations-and-cli) |
| Library settings (`Settings`) | `LUMINARY_*` env vars | [section below](#library-settings-settings) |
| Provider config (`_DEFAULTS`) | `$HERMES_HOME/luminary/config.json` + dashboard | [section below](#provider-config-defaults) |
| Dashboard-only secrets | `LUMINARY_LLM_API_KEY` | [section below](#secrets) |

---

# Config file for native integrations and CLI

Native agent adapters (OpenCode, pi, omp) and the `luminary-memory` CLI load an
optional env-style file before constructing `Settings`. This keeps durable
operator settings in one place instead of host-specific shell configuration.

| Input | Value |
|-------|-------|
| Default path | `~/.luminary/luminary.env` |
| Override path | `LUMINARY_CONFIG_FILE=/absolute/path/to/file` |
| Disable loading | `LUMINARY_CONFIG_FILE=none` (also `off`, `false`, `0`, `-`) |

The format is one `KEY=VALUE` pair per line. Blank lines and lines beginning
with `#` are ignored; an optional `export ` prefix and matching single or double
quotes are supported. Only keys matching `LUMINARY_*` are applied, there is no
variable interpolation, and values are never logged.

Precedence is:

1. process environment,
2. config file,
3. built-in default.

`LUMINARY_CONFIG_FILE`, `LUMINARY_BRIDGE_SOURCE`, and the
`LUMINARY_INSPECTOR_*` authority/control channels are never read from the file.
An inspector returns `unavailable` for an explicitly selected missing file or
an unreadable or oversized file rather than opening a fallback store. Native
adapters read it again for every operation (reads share one long-lived process,
writes use a fresh one), so edits apply on the next tool call without restarting
the host. Direct library users keep
environment-only behaviour unless they call `load_config_file()` themselves.

```ini
# ~/.luminary/luminary.env
LUMINARY_INGEST_LLM=true
LUMINARY_LLM_BASE_URL=https://api.openai.com/v1
LUMINARY_LLM_API_KEY=sk-...
LUMINARY_LLM_MODEL=gpt-4o-mini
LUMINARY_TOKEN_BUDGET=4096
```

The file may contain an API key. Restrict its permissions to the account that
runs the agent. The `config.json` layer below remains Hermes-specific; this file
is the library layer shared by native integrations and the CLI.

---

# Library settings (`Settings`)

Read once at startup from environment variables. Native integrations and the
CLI first apply the optional config file described above; direct library callers
have no file layer unless they call `load_config_file()`. No dashboard is
involved. Every field is documented with:

- field name, env var, default, allowed values, and what it controls.

> Tip: values set here are engine-level and shared everywhere. If you only use
> the Hermes provider, most of these have a `config.json` counterpart that
> overrides them per agent profile.

## Storage backends

| Field | Env var | Default | Meaning |
|-------|---------|---------|---------|
| `backend` | `LUMINARY_BACKEND` | `sqlite` | Which store to use: `sqlite` (zero-config, stdlib) or `pgvector` (Postgres + vector index; install with `pip install 'luminary-memory[postgres]'`). |
| `db_path` | `LUMINARY_DB_PATH` | `luminary_memory.db` | Filesystem path of the SQLite DB (used when `backend=sqlite`). |
| `pg_dsn` | `LUMINARY_PG_DSN` | `postgresql://localhost/luminary_memory` | Postgres connection string (used when `backend=pgvector`). |
| `pg_hnsw_index` | `LUMINARY_PG_HNSW_INDEX` | `false` | Build an HNSW vector index on the embeddings table (faster ANN search on large stores). |
| `pg_hnsw_m` | `LUMINARY_PG_HNSW_M` | `16` | HNSW graph degree (higher = more accurate, slower build). |
| `pg_hnsw_ef_construction` | `LUMINARY_PG_HNSW_EF_CONSTRUCTION` | `64` | HNSW build-time exploration factor (higher = better recall at build cost). |

## Embeddings

| Field | Env var | Default | Meaning |
|-------|---------|---------|---------|
| `embedding_model` | `LUMINARY_EMBEDDING_MODEL` | `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` | Sentence-transformer used for semantic similarity. Language coverage follows the selected model; the memory pipeline does not classify durability from vocabulary. The default is multilingual so a question asked in the user's own language can reach a memory stored in that language. |
| `embedding_dim` | `LUMINARY_EMBEDDING_DIM` | `768` | Embedding vector dimension, must match the model output and the pgvector column. It follows `embedding_model` by default; set it explicitly only when you pin a model the library does not know. |

## Recall

Controls how stored memories are matched and ranked against a query.

| Field | Env var | Default | Meaning |
|-------|---------|---------|---------|
| `rrf_k` | `LUMINARY_RRF_K` | `60` | Reciprocal Rank Fusion constant. Higher smooths score differences across the fusion strategies. |
| `strategy_weights.semantic` | `LUMINARY_WEIGHT_SEMANTIC` | `0.4` | Fusion weight for embedding similarity. |
| `strategy_weights.keyword` | `LUMINARY_WEIGHT_KEYWORD` | `0.3` | Fusion weight for lexical/FTS keyword match. |
| `strategy_weights.graph` | `LUMINARY_WEIGHT_GRAPH` | `0.2` | Fusion weight for entity-graph relationships. |
| `strategy_weights.temporal` | `LUMINARY_WEIGHT_TEMPORAL` | `0.1` | Fusion weight for recency. |
| `recall_cliff_threshold` | `LUMINARY_RECALL_CLIFF_THRESHOLD` | `0.45` | Adaptive cutoff: results that drop more than 45% below the top score are trimmed. Higher = more aggressive trimming. |
| `dedup_jaccard_threshold` | `LUMINARY_DEDUP_JACCARD_THRESHOLD` | `0.85` | Near-duplicates (token-overlap Jaccard ≥ this) are removed before ranking. Lower = more aggressive dedup. |
| `token_budget` | `LUMINARY_TOKEN_BUDGET` | `4096` | Cap on the recall context. Measured in UTF-8 bytes unless the caller supplies a tokenizer, which turns it into a token cap. Serialization overhead is not counted. |
| `importance_recall_boost` | `LUMINARY_IMPORTANCE_RECALL_BOOST` | `1.0` | Ranking multiplier applied to memories at importance ≥ 0.8, so durable rules surface before chit-chat in recall. |
| `recall_min_score` | `LUMINARY_RECALL_MIN_SCORE` | `0.0` | Score floor for recall results; memory below this is dropped (0 = off). Provider/CLI may return an empty result when no evidence survives. |
| `query_planner` | `LUMINARY_QUERY_PLANNER` | `true` | Apply conservative strategy guards (for example, skip graph when no entity signal exists, or temporal when a strong lexical match is present). Semantic and keyword candidates remain enabled. |
| `query_planner_keyword_threshold` | `LUMINARY_QUERY_PLANNER_KEYWORD_THRESHOLD` | `0.9` | Score above which a keyword match is trusted so the planner skips semantic/graph passes. |

> ### Persistent context (removed in v0.2.18)
>
> The importance-based persistent-context family (`context_top_n`,
> `context_budget`, `context_min_importance`) was removed. Importance is now
> used **only** for query retrieval/recall and pruning — it no longer pins
> memory into the system prompt as rules that could override a live user
> instruction. Durable rules that must always be present belong in **core
> memory** (below).

## Accuracy and isolation safety

| Field | Env var | Default | Meaning |
|-------|-----------|---------|---------|
| `strict_recall` | `LUMINARY_STRICT_RECALL` | `true` | Enables abstention when support is weak or ambiguous. Set `LUMINARY_STRICT_RECALL=0` only for a caller that deliberately wants permissive recall. |
| `scope_include_global` | `LUMINARY_SCOPE_INCLUDE_GLOBAL` | `false` | Explicitly includes fully unowned records in scoped reads; partial ownership is not a global grant. |
| `abstention_min_confidence` | `LUMINARY_ABSTENTION_MIN_CONFIDENCE` | `0.34` | Minimum conservative confidence for strict recall. |
| `abstention_min_margin` | `LUMINARY_ABSTENTION_MIN_MARGIN` | `0.04` | Minimum top-vs-second margin for ambiguous strict results. |
| `evidence_required` | `LUMINARY_EVIDENCE_REQUIRED` | `true` | Requires evidence/source provenance for returned facts and maintenance proposals. Legacy rows without a quote stop being returned until repaired. |

### Semantic support floor

Strict recall discards a semantic signal that is not strong enough to answer the
question. Where that boundary sits depends on the embedding model, so it is not
a `Settings` field: `config.semantic_support_floor(model_name)` returns the
floor measured for the configured model.

| Model | Floor | Source |
|-------|-------|--------|
| `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` (default) | `0.39` | keeps every micro-fixture no-answer case out; the answer and no-answer bands overlap on a denser store, so it is not a universal no-answer guard |
| `BAAI/bge-small-en-v1.5` | `0.635` | midpoint of the measured answer/no-answer gap on both gold fixtures |
| any model without a measurement | `0.78` | conservative default |

The multilingual default exists for language coverage: an English-only encoder
cannot read a question asked in the language the user actually writes in. On
the English micro fixture both models measure recall@10 `0.85` with
`wrong_hit_rate` `0.00`; on the extended fixture both measure `0.91` with
`0.09` once its documented known-limitation case is excluded. Set
`LUMINARY_EMBEDDING_MODEL=BAAI/bge-small-en-v1.5` only when you want the
English-only model, then run `luminary-memory reindex` so the stored vectors
match the new width.

The conservative default matters: switching `LUMINARY_EMBEDDING_MODEL` to an
unmeasured model cannot make strict recall answer more, only abstain more.

### Abstention gate

`abstention_min_confidence` is also model-scoped, because the gate is the score
of a candidate that only just clears the floor. `config.abstention_confidence_floor(model_name)`
returns `0.27` for the multilingual default, `0.34` for
`BAAI/bge-small-en-v1.5`, and `0.34` for any unmeasured model. Rows without a
usable embedding keep the `0.34` gate regardless of model: their score comes
from lexical overlap, which has no calibrated scale.
Re-measure before lowering a floor for a new model — the gold fixture is the
reference, and `benchmarks/baselines/README.md` explains how to run it.

Provider and CLI also disable destructive semantic rule replacement. Direct
library clients retain the historical default for compatibility; use
`rule_auto_replace=False` when correctness is more important than legacy
behavior.

## Runtime scope identity

Scope is an API/provider concern rather than a `Settings` field. The library
accepts a `scope` mapping or explicit ownership arguments on ingest; the CLI
reads these environment variables for the current process:

| Environment variable | Memory field |
|---|---|
| `LUMINARY_USER_ID` | `user_id` |
| `LUMINARY_WORKSPACE_ID` | `workspace_id` |
| `LUMINARY_AGENT_ID` | `agent_id` |
| `LUMINARY_SESSION_ID` | `session_id` |

Identity fields are applied before candidate generation. A scoped durable read
requires all of `user_id`, `workspace_id`, and `agent_id`; omitted fields are
not wildcards. An omitted session permits durable records across sessions of
that exact identity; a supplied session restricts it. An unscoped client sees
only records with all four fields absent. Setting `scope_include_global=true`
also exposes fully unowned records to a scoped reader, but does not authorize
their mutation or expose partially owned records. See
[ownership migration](api.md#ownership-and-legacy-migration).

## Core memory (DB-backed, auto-loaded system prompt)

The Luminary equivalent of Hermes `MEMORY.md`, stored in the DB.

| Field | Env var | Default | Meaning |
|-------|---------|---------|---------|
| `core_tag` | `LUMINARY_CORE_TAG` | `core` | Tag marking DB-backed core memories. Active rows carrying this tag are eligible for the every-session prompt block, bounded by `core_top_n` and `core_budget`. |
| `core_top_n` | `LUMINARY_CORE_TOP_N` | `12` | Max core memories injected into the system prompt. |
| `core_budget` | `LUMINARY_CORE_BUDGET` | `8000` | Max character budget for the core-memory block. |

## Store lifecycle

| Field | Env var | Default | Meaning |
|-------|---------|---------|---------|
| `max_memories` | `LUMINARY_MAX_MEMORIES` | `0` | Hard cap on store size, `0` means no cap; when set, oldest/lowest importance are pruned when exceeded (pinned at ≥ 0.9 are exempt). |
| `episode_max_rows` | `LUMINARY_EPISODE_MAX_ROWS` | `10000` | Keep the newest scoped episode rows; `0` disables ledger pruning. |
| `event_max_rows` | `LUMINARY_EVENT_MAX_ROWS` | `50000` | Keep the newest scoped audit-event rows; `0` disables ledger pruning. |
| `evidence_max_rows` | `LUMINARY_EVIDENCE_MAX_ROWS` | `50000` | Keep the newest scoped evidence rows; `0` disables ledger pruning. |
| `retention_interval_seconds` | `LUMINARY_RETENTION_INTERVAL_SECONDS` | `3600` | Minimum interval between safe retention passes for a store and scope; `0` makes every trigger due. |
| `ttl_default_seconds` | `LUMINARY_TTL_DEFAULT_SECONDS` | `0` (none) | Default TTL for memories without an explicit expiry; after this they are candidates for pruning. |
| `prune_min_importance` | `LUMINARY_PRUNE_MIN_IMPORTANCE` | `0.2` | Memories below this importance are pruned during lifecycle cleanup. |
| `consolidate_jaccard_threshold` | `LUMINARY_CONSOLIDATE_JACCARD_THRESHOLD` | `0.9` | Token-overlap threshold for merging near-identical memories. |
| `consolidate_semantic` | `LUMINARY_CONSOLIDATE_SEMANTIC` | `true` | Merge paraphrases using embedding cosine (falls back to Jaccard when embeddings missing/degenerate). |
| `importance_auto` | `LUMINARY_IMPORTANCE_AUTO` | `true` | Auto-estimate each memory's importance from access count, recency, and graph centrality. |

## Ingest

| Field | Env var | Default | Meaning |
|-------|---------|---------|---------|
| `scope_mode` | `LUMINARY_SCOPE_MODE` | `isolated` | `isolated` keeps each workspace and agent separate. `user` shares one memory across all of a user's workspaces and agents; different users stay separate. Hermes then opens `~/.luminary/memory.db` (or `LUMINARY_DB_PATH`) and uses `LUMINARY_USER_ID` or the OS user on the CLI, so every harness reads the same store. Hermes takes the mode from each profile's own `scope_mode` instead of this variable. Editable in every inspector. |
| `ingest_llm` | `LUMINARY_INGEST_LLM` | `false` | Enrich retained turns and run the provider's grounded incremental review (drops chit-chat, stores a factual summary, and checks for captures/corrections instead of storing raw transcript). |
| `ingest_whitelist` | `LUMINARY_INGEST_WHITELIST` | `[]` | Comma-separated list of content prefixes/tags allowed to be ingested; empty = everything. |

## LLM enrichment

| Field | Env var | Default | Meaning |
|-------|---------|---------|---------|
| `llm_base_url` | `LUMINARY_LLM_BASE_URL` | (none) | OpenAI-compatible endpoint for the enricher (supports standard endpoints and gateway envelopes like Cline Pass). |
| `llm_api_key` | `LUMINARY_LLM_API_KEY` | (none) | API key for the enricher (secret). |
| `llm_model` | `LUMINARY_LLM_MODEL` | `gpt-4o-mini` | Enricher model id. |
| `llm_timeout` | `LUMINARY_LLM_TIMEOUT` | `10` | Request timeout (seconds). |
| `llm_max_tokens` | `LUMINARY_LLM_MAX_TOKENS` | `512` | Max completion tokens for the enricher output. |

## Compatibility and explicit replacement

These fields remain for compatibility with older callers. They do not classify
durability from words or language. Durable core membership is explicit (`core`
tag or core tool), structured importance comes from the caller/enricher or the
behavioral estimator, and conflicting claims require an explicit supersession.

| Field | Env var | Default | Meaning |
|-------|---------|---------|---------|
| `rule_keywords` | `LUMINARY_RULE_KEYWORDS` | `""` | Compatibility input for callers of the standalone phrase matcher. It is not read by the active durability/importance pipeline. |
| `rule_importance` | `LUMINARY_RULE_IMPORTANCE` | `0.9` | Pin threshold used by core/importance protection. It is not assigned because a phrase matches. |
| `rule_auto_replace` | `LUMINARY_RULE_AUTO_REPLACE` | `true` (legacy library default) | Enables the explicit replacement compatibility path. A `supersedes_id` is still required; without it, different same-key claims remain auditable conflicts. Hermes/CLI disable this path by default. |
| `rule_auto_replace_threshold` | `LUMINARY_RULE_AUTO_REPLACE_THRESHOLD` | `0.85` | Similarity threshold used only after the caller explicitly authorizes replacement. |

---

# Provider config (`_DEFAULTS`)

Persisted to `$HERMES_HOME/luminary/config.json` (created on first save, mode
`0600`). Missing keys fall back to these defaults, so the file is optional and
forward-compatible. This is what the dashboard (`Settings → Memory`) and
`hermes memory setup luminary` read/write.

| Key | Default | Meaning | In dashboard? |
|-----|---------|---------|---------------|
| `mode` | `hybrid` | Injection mode: `context` (auto-inject only), `tools` (tool-only), `hybrid` (both). | ✅ |
| `db_path` | `""` | Override store path; empty = `$HERMES_HOME/luminary/memory.db`. | ✅ |
| `backend` | `sqlite` | `sqlite` or `pgvector`. | ✅ |
| `recall_limit` | `10` | Top-N memories returned per recall. | ✅ |
| `max_memories` | `0` | Hard cap on store size, `0` means no cap; when set, oldest/lowest importance pruned when exceeded. | ✅ |
| `token_budget` | `2048` | Recall context budget, measured as described above (bytes by default). | ✅ |
| `auto_recall` | `true` | Enable per-turn background recall. | ✅ |
| `auto_retain` | `true` | Record accepted turns in the exact-session continuity ledger and queue completed batches for curation; uncurated automatic transcripts are not promoted into durable memory. | ✅ |
| `recall_sync` | `false` | Synchronous (live) recall instead of warm prefetch. | ✅ |
| `retain_every_n_turns` | `1` | Batch N turns into one store write. | ✅ |
| `retain_user_prefix` | `User` | Structural prefix supplied to the optional curator for user content. | ✅ |
| `retain_assistant_prefix` | `Assistant` | Structural prefix supplied to the optional curator for assistant content. | ✅ |
| `scope_mode` | `""` | `user` shares one memory across this user's agents and workspaces. Empty and `isolated` keep this profile's own store. Only this profile's config decides; `LUMINARY_SCOPE_MODE` is not read, so one profile cannot change another. | ✅ |
| `ingest_llm` | `false` | LLM curation on retain plus serialized post-turn reconciliation (drops chit-chat, stores factual summary, and requires current-turn evidence for mutations). | ✅ |
| `auto_maintain` | `false` | LLM store review at session end (keeps/updates/deletes stale or duplicate facts; requires `ingest_llm`). | ✅ |
| `consolidate_semantic` | `true` | Embedding-cosine consolidation in lifecycle. | ✅ |
| `importance_auto` | `true` | Auto importance estimation on ingest/lifecycle. | ✅ |
| `llm_base_url` | `""` | OpenAI-compatible endpoint for the enricher (supports standard endpoints and gateway envelopes like Cline Pass). | ✅ |
| `llm_model` | `""` | Enricher model. | ✅ |
| `llm_timeout` | `60` | Enricher request timeout (seconds). | ✅ |
| `recall_indicator` | `true` | Show `🌙 Luminary, recalled N memories`. | ✅ |
| `retain_indicator` | `true` | Show `🌙 Luminary, memory saved`. | ✅ |
| `core_tag` | `core` | Tag marking DB-backed core memories. | ✅ |
| `core_top_n` | `12` | Max core memories injected into the system prompt. | ✅ |
| `core_budget` | `8000` | Max characters of core memory injected. | ✅ |
| `extract_on_session_end` | `false` | Compatibility/dashboard flag; the current provider does not run a second extraction mode from this key. Session end drains accepted retains and may run `auto_maintain`. | ✅ |
| `importance_recall_boost` | `1.0` | Ranking multiplier for memories at importance ≥ 0.8 — durable rules surface first in recall. | ✅ |
| `recall_min_score` | `0.0` | Score floor for recall results (0 = off; weak results may be empty). | ✅ |

---

# Secrets

| Key | Env var / config | Default | Meaning |
|-----|------------------|---------|---------|
| `llm_api_key` | `LUMINARY_LLM_API_KEY` | `""` | Enricher API key. Treated as a secret by the provider schema (never echoed by the CLI/setup). Appears as a secret field in the dashboard. |

---

## Env var → config.json mapping (quick per-layer cheat sheet)

Since the two layers can both tune overlapping behavior, here is what wins when
both are set: the **provider `config.json` value** is used by the Hermes
provider for its own behavior, but the **library `Settings` env var** is used
for engine internals (recall/consolidation) and for tools (`luminary_recall`
etc.). When they disagree, engine-level tuning tends to be the actual behavior
because the tools call straight into `MemoryClient`.

If you depend on a specific value, set it in **both** places, or keep one layer
at default and tune the other.

## Hermes activation boundary

These three values live in Hermes' `$HERMES_HOME/config.yaml`, not in
Luminary's `$HERMES_HOME/luminary/config.json`:

```yaml
memory:
  provider: luminary
  memory_enabled: false
  user_profile_enabled: false
```

`provider` selects the public Luminary entry point. The two boolean switches
disable Hermes' native `MEMORY.md` and `USER.md` prompt/tool surfaces, leaving
one persistent authority. `hermes/install.sh` updates this block idempotently
in the root config and in profile configs that already exist; it does not
create profiles, rewrite Hermes source, or require a Hermes version number. If
a provider update leaves either native switch enabled, treat the installation
as incomplete rather than merging the stores implicitly.

The provider runtime does not import Hermes' private Python modules. Its
optional setup callback is only a convenience for Hermes CLIs that expose that
callback; the on-disk activation helper and the installer remain the portable
path across Hermes updates.

## Exact-session continuity is not another config layer

When Hermes `auto_retain` is enabled, each accepted completed turn is written
to the backend's immutable episode ledger with the current `session_id`,
ownership scope, and sequence metadata before the durable curation queue runs.
If durable recall returns no usable block, the provider may read only the
current session's recent episodes (up to four rows, bounded by the existing
`token_budget` and an internal character ceiling) as untrusted reference
context. The current user request remains authoritative.

This fallback is intentionally not exposed as a new toggle or provider key:
turns in the ledger are continuity evidence, not semantic memories, and they
are never used to widen a query into another session, user, workspace, or
agent. Set `auto_retain=false` only when automatic episode admission and
automatic durable curation should both be disabled.
