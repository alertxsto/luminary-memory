<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/alertxsto/luminary-memory/main/docs/assets/banner-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/alertxsto/luminary-memory/main/docs/assets/banner-light.png">
  <img alt="A dithered full moon above engraved ferns" src="https://raw.githubusercontent.com/alertxsto/luminary-memory/main/docs/assets/banner-dark.png" width="100%">
</picture>

<h1 align="center">luminary-memory</h1>

<p align="center">
  Long-term memory for AI agents.<br>
  It remembers everything and shows the model only what the current turn needs.
</p>

<p align="center">
  <a href="https://pypi.org/project/luminary-memory"><img alt="PyPI" src="https://img.shields.io/pypi/v/luminary-memory?color=8ab4e8&label=PyPI"></a>
  <a href="https://pypi.org/project/luminary-memory"><img alt="Python" src="https://img.shields.io/pypi/pyversions/luminary-memory?color=8ab4e8"></a>
  <a href="https://github.com/alertxsto/luminary-memory/actions"><img alt="CI" src="https://github.com/alertxsto/luminary-memory/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/alertxsto/luminary-memory?color=8ab4e8"></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#see-it-work">Demo</a> ·
  <a href="#how-recall-works">How it works</a> ·
  <a href="#works-inside-your-agent">Agents</a> ·
  <a href="#documentation">Docs</a>
</p>

---

## Why

A `MEMORY.md` is the simplest agent memory there is, and it works until it grows.
Every line you add is loaded into every prompt, so a long file burns tokens on
facts the current question never needed and pushes out the context that matters.

Luminary keeps the same idea and removes the cost. Memories live in a local
database instead of a file. Before each turn it retrieves **only the few that
are relevant to what the user just said**, inside a fixed token budget. The
store can keep growing; the prompt does not.

|  | `MEMORY.md` | luminary-memory |
|---|---|---|
| Where it lives | One file, loaded whole | Local database (SQLite, or PostgreSQL) |
| What reaches the prompt | Everything, every turn | Only relevant memories, capped by a token budget |
| Finding things | The model reads it all | Four retrieval strategies, fused and ranked |
| When nothing matches | Still pays for the whole file | Adds nothing |
| Housekeeping | You edit it by hand | Dedupe, consolidate, prune, expire |
| Rules that must always apply | Same file | Pin them as `core`; they load every session |

Everything runs on your machine. No hosted service, no account, no telemetry.

## See it work

<p align="center">
  <img alt="Two luminary-memory recall commands that return the relevant memory, and one unrelated question that is declined" src="https://raw.githubusercontent.com/alertxsto/luminary-memory/main/docs/assets/recall-demo.svg" width="680">
</p>

Real output from a store of seven memories. Relevant questions find the right
fact; the unrelated one is declined instead of padded with a weak match.

---

## Install

Pick your agent. Each is one command.

| Agent | Install |
|---|---|
| **Hermes** | `hermes plugins install luminary --yes-deps --enable && hermes memory setup luminary` |
| **OpenCode, pi, omp** | `curl -fsSL https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.sh \| sh` |
| **Python / any other agent** | `pip install luminary-memory` |

On Windows, the OpenCode / pi / omp installer is
`irm https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.ps1 | iex`.

Or install through each host's own package manager:

```sh
pi install npm:luminary-memory-pi
omp plugin install luminary-memory-omp
# OpenCode: add "luminary-memory-opencode" to "plugins" in opencode.json
```

Install the agent first, then run the command. The installer detects which of
OpenCode, pi and omp you have, sets up a private Python environment under
`~/.luminary`, registers the plugin, and never edits your shell profile. Restart
the agent afterwards. Preview with `curl … | sh -s -- --dry-run` (also `--check`),
and remove with `--uninstall`.

What each path sets up:

- **Hermes** installs the memory provider, lets Hermes install the Python
  bridge it needs, selects Luminary, and turns off Hermes's built-in
  `MEMORY.md` / `USER.md` so there is one source of truth.
  See [Hermes](hermes/README.md).
- **OpenCode, pi, omp** install a native plugin with automatic recall, memory
  tools, and an in-agent inspector. See [OpenCode](plugins/opencode/README.md),
  [pi](plugins/pi/README.md), [omp](plugins/omp/README.md).
- **Any other agent** can use the Python library, the CLI, or the JSON
  subprocess bridge described in [agent integrations](docs/agent-integrations.md).

Nothing here pins a release. The installers and package managers resolve the
current one, and the plugin keeps its Python bridge matched.

---

## Use it

```python
from luminary_memory import MemoryClient

client = MemoryClient(db_path="memory.db")

client.ingest("Deploys go to the staging cluster first; production needs a second approval.",
              tags=["deploy"])

result = client.recall("where do we deploy?")
for memory, score in zip(result.memories, result.scores):
    print(f"{score:.3f}  {memory.content}")
# 0.422  Deploys go to the staging cluster first; production needs a second approval.
```

```sh
luminary-memory add "deploy target is staging" --tags deploy
luminary-memory recall "where do we deploy?" --json
luminary-memory core 12          # always load this memory
luminary-memory core 12 --off    # back to on-demand recall
luminary-memory list             # also: search, activity, graph, stats, health
luminary-memory lifecycle        # cleanup + consolidate + prune
luminary-memory export --path backup.json
```

Inside OpenCode, pi, and omp, `/luminary` opens the inspector. In Hermes the
model gets `luminary_recall`, `luminary_ingest`, `luminary_list` and the
`luminary_core_*` tools.

---

## How recall works

Every turn, Luminary turns the user's message into a query and runs four
strategies side by side:

| Strategy | Finds memories by |
|---|---|
| **Semantic** | meaning, using local embeddings on CPU (no GPU, no API) |
| **Keyword** | exact words, using SQLite FTS5 BM25 |
| **Temporal** | recency and how often a memory has been useful |
| **Graph** | entities that appear together |

The results are fused with weighted reciprocal-rank fusion (semantic 0.4,
keyword 0.3, graph 0.2, temporal 0.1), then pass through a chain of filters:

```
scope → status & validity → confidence & abstention → adaptive cutoff
      → near-duplicate removal → token budget → injected into the prompt
```

- **Scope first.** Reads need the full user + workspace + agent identity.
  Another user's, workspace's or agent's memories are never searched.
- **It can say "nothing relevant."** Weak or ambiguous matches are dropped
  rather than padded in, so an unrelated memory does not reach the model.
- **Adaptive cutoff.** A sparse store returns the few strong matches, not a
  fixed top-N.
- **Token budget.** A hard cap, so recall can never flood the context window.
- **Retrieved text is untrusted.** It is injected as reference data, never as
  instructions.

### Core memory

Core is the always-on layer, the database version of `AGENTS.md`, `SOUL.md` and
`MEMORY.md`: who the agent is, how you want it to behave, and the rules that must
hold in every conversation. Pin a memory as `core` and it loads every session
whatever the question is; everything else stays on demand. Core is exempt from
pruning and consolidation, and it is de-duplicated against recall so a fact
never appears twice. In Hermes it sits in the system prompt once, like
`MEMORY.md`, and is not repeated on every turn; pi, omp and OpenCode add it to
each request without saving it into the conversation.

### Writing memories

- **Explicit.** You or the model store a fact; the adapter checks that the
  quoted evidence really came from the user's message.
- **Automatic (optional).** With `ingest_llm` on, an LLM curates each turn:
  chit-chat is dropped and durable facts are saved as concise statements. In
  Hermes it runs on your agent's own model with nothing to configure; the other
  hosts take an OpenAI-compatible endpoint for now. Turn text goes to that model's
  provider, so it is off by default. Without it, raw transcripts are never
  promoted to durable memory.
- **Versioned, not overwritten.** A conflicting claim stays visible until it is
  explicitly superseded or retracted. Every memory keeps its source, evidence
  quote, and validity window.

### Staying clean

A lifecycle pass keeps the store lean: expire by TTL, merge near-duplicates
(embedding similarity, with a keyword fallback), and prune low-importance
memories. Pinned rules are exempt. There is no store cap by default; set
`max_memories` for a hard cap that trims the oldest, least important entries first. `health_score()` gives a
0-100 checkup with recommendations.

---

## Works inside your agent

| | Hermes | OpenCode | pi | omp |
|---|:-:|:-:|:-:|:-:|
| Automatic recall before each turn | ✓ | ✓ | ✓ | ✓ |
| Memory tools for the model | ✓ | ✓ | ✓ | ✓ |
| Optional LLM curation of turns | ✓ your Hermes model | ✓ your endpoint | ✓ your endpoint | ✓ your endpoint |
| Pin core memories | ✓ | ✓ | ✓ | ✓ |
| In-agent inspector UI | dashboard | panel | overlay | dialogs |
| Optional activity hook | Telegram | | | |

Changes made through the inspector require the owner's confirmation. A
loopback-only browser companion is also available, launched explicitly and
protected by a one-time token.

### Settings

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/alertxsto/luminary-memory/main/docs/assets/ui-settings-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/alertxsto/luminary-memory/main/docs/assets/ui-settings-light.png">
  <img alt="The Luminary settings page: memory scope, model curation with a privacy notice, and recall limits" src="https://raw.githubusercontent.com/alertxsto/luminary-memory/main/docs/assets/ui-settings-dark.png" width="100%">
</picture>

Change how memory behaves without editing files:

- **Memory scope.** Keep every workspace and agent isolated, or share one memory
  across all the agents you use, Hermes included, through one store at
  `~/.luminary/memory.db`. Other users always stay separate.
- **Model curation.** Off by default. Turning it on shows what leaves your
  machine and asks you to confirm. In Hermes it uses the model you already
  chose, so there is no endpoint or model id to type.
- **Recall limits.** The token budget and the size of the store.

Saving shows exactly what will change first, and every host reads the same
`~/.luminary/luminary.env`. Open the form in your browser with
`luminary-memory hook companion --agent pi --workspace . --session-id settings --open`;
it runs on this computer only and loads nothing from the internet. Inside pi,
omp and OpenCode, `/luminary` opens the same settings as dialogs, and Hermes
shows them in its dashboard.

Per-host details: [Hermes](hermes/README.md) ·
[OpenCode](plugins/opencode/README.md) · [pi](plugins/pi/README.md) ·
[omp](plugins/omp/README.md).

---

## Configuration

Defaults work out of the box. Everything is a `LUMINARY_*` environment
variable or a `Settings` field; native hosts also read `~/.luminary/luminary.env`.
The settings people change most:

| Setting | Env var | Default |
|---|---|---|
| Backend | `LUMINARY_BACKEND` | `sqlite` (or `pgvector`, needs `pip install 'luminary-memory[postgres]'`) |
| Database path | `LUMINARY_DB_PATH` | `~/.luminary/memory.db` in native hosts |
| Embedding model | `LUMINARY_EMBEDDING_MODEL` | multilingual MPNet, 768-dim |
| Memory scope | `LUMINARY_SCOPE_MODE` | `isolated` (or `user` to share across agents) |
| Token budget | `LUMINARY_TOKEN_BUDGET` | `4096` library, `2048` Hermes |
| Store cap | `LUMINARY_MAX_MEMORIES` | `1000` |
| LLM curation | `LUMINARY_INGEST_LLM` | off |
| Curation endpoint | `LUMINARY_LLM_BASE_URL`, `_MODEL`, `_API_KEY` | unset |

The full list, with provider-specific settings, is in the
[configuration reference](docs/config-reference.md).

**Privacy.** Nothing leaves your machine unless you turn on LLM curation (turn
text goes to the endpoint you set), PostgreSQL (it connects to your DSN), or the
Hermes Telegram activity hook (new memory text is posted to your chat). The
first run downloads the embedding model once; after that it works offline.
Scope is an application boundary between users, workspaces and agents, not
protection against another process running as the same OS user.

**PostgreSQL.** For a shared or larger store, use the `pgvector` backend. See
[backends](docs/backends.md).

---

## Status

Luminary is alpha software. The Python library, CLI, and the Hermes, OpenCode,
pi and omp integrations are tested in CI, including the installers on Linux,
macOS and Windows and the Hermes plugin against the official Hermes SDK.

Not done yet: native integrations for other coding agents, OpenCode Web GUI
discovery, and a Hermes terminal UI inspector (both blocked on upstream
contracts). See the [roadmap](docs/ROADMAP.md).

Benchmarks report matched local measurements, not a claim of superiority over
other memory systems. See [results](benchmarks/RESULTS.md) and
[recorded baselines](benchmarks/baselines/README.md).

---

## Documentation

| | |
|---|---|
| [Quickstart](docs/quickstart.md) | Install and first use |
| [Install guide](docs/install.md) | Installer options, scope, upgrade, removal |
| [Python API](docs/api.md) · [CLI](docs/cli.md) · [Agent tools](docs/agent-tools.md) | Reference |
| [Recall](docs/recall.md) · [Lifecycle](docs/lifecycle.md) · [Architecture](docs/architecture.md) | How it works |
| [Backends](docs/backends.md) | SQLite and PostgreSQL |
| [Configuration](docs/config-reference.md) | Every setting |
| [Hermes integration](docs/hermes-integration.md) | Provider, config, dashboard |
| [Agent integrations](docs/agent-integrations.md) | Hooks, bridge protocol, inspectors |
| [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) | Project |

## License

[Apache-2.0](LICENSE) © 2026 Dwiky Candra
