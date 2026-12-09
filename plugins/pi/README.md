# Luminary memory for pi

Long-term memory for [pi](https://github.com/badlogic/pi-mono). Before each turn
it recalls only the memories relevant to what you just asked, so the agent
remembers across sessions without a growing notes file eating the context window.

Official **Luminary-maintained** package; not endorsed by pi's maintainers. It
packages the canonical Luminary pi adapter, not a second memory engine.

## Install

```sh
pi install npm:luminary-memory-pi
```

Or use the installer, which also detects other supported agents:

```sh
curl -fsSL https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.sh | sh -s -- --agents pi
```

Restart pi, then run `pi list` to confirm. The package sets up its own Python
bridge: it reuses `LUMINARY_PYTHON` or an existing `~/.luminary/bridge.json`
record, or creates a venv under `~/.luminary/venvs`. It uses `uv` if present;
otherwise it downloads a standalone `uv` into `~/.luminary/bin`, which fetches
its own Python.

The first session on a bare machine takes a few minutes (a Python runtime and
roughly 250 MB of wheels). After that it starts immediately.

Requirements: pi with Node.js 22.19 or newer. The extension targets
`@earendil-works/pi-coding-agent` 1.4.0.

### If setup is blocked

- npm 12 blocks dependency install scripts by default. If it prints
  `install scripts blocked` for this package, nothing is wrong: the bridge is
  provisioned on first use instead.
- `LUMINARY_SKIP_BOOTSTRAP=1` turns the first-use setup off; `LUMINARY_NO_DOWNLOAD=1`
  forbids downloading `uv`.
- A bad `LUMINARY_PYTHON` is reported, never silently replaced.

## Use

```text
/luminary                          open the inspector
/luminary remember Deploy target is staging
/luminary recall deploy target
/luminary activity
/luminary forget 12
/luminary core 12                  always load this memory
/luminary uncore 12                back to on-demand recall
```

The model gets one tool, `luminary_memory`. Commands report structured
`luminary_activity` messages and never start a model turn.

**Inspector.** The bare command opens a ledger overlay. It never replaces pi's
editor, transcript or footer. Keys: `↑/↓` or `j/k` move, `Enter` or `a` opens
actions, `1`–`4` jump to a section, `Tab` or `←/→` cycle, `/` filters, `r`
reloads, `c` toggles the compact widget, `esc` or `q` closes. Headless and RPC
sessions get structured state instead of drawing.

## How it behaves

- **Recall** runs before each normal user turn. Results are reference data, not
  instructions, and are added for that request only; they are not written into
  the transcript. Empty recall adds nothing.
- **It can abstain.** Strict retrieval drops weak matches instead of padding.
  Core-tagged rows must still pass retrieval, so a tag can't force a bad match in.
- **Writes report honestly.** `stored: 1` means a new row was committed;
  `duplicate` stores nothing; `skipped` and `error` are not successes.
- **Evidence required.** A model-initiated `remember` must include an
  `evidence_quote` copied exactly from your current message (up to 4096 bytes).
  The adapter verifies it, so the model can't vouch for itself. Promoting a
  memory to core needs your confirmation in the inspector.
- **Forget** retracts a memory you can see and keeps the audit history.

## Storage and scope

The database is `~/.luminary/memory.db`; set `LUMINARY_DB_PATH` to move it.
Every read and write is scoped to your `LUMINARY_USER_ID` (default: OS login),
the resolved workspace path, and the agent `pi`. Other users, workspaces,
harnesses and legacy rows are not shared, even in the same file. Recall spans
sessions inside that scope.

Settings come from `LUMINARY_*` environment variables or `~/.luminary/luminary.env`
(see the [configuration reference](https://github.com/alertxsto/luminary-memory/blob/main/docs/config-reference.md)).

**Automatic retention is off by default.** To have an LLM curate turns into
durable facts, set `LUMINARY_INGEST_LLM=true` plus `LUMINARY_LLM_BASE_URL`,
`LUMINARY_LLM_MODEL` and `LUMINARY_LLM_API_KEY`. Bounded turn text is then sent to
that endpoint, and only curated, user-evidenced claims are saved. Failed
curation never falls back to saving raw transcripts. Explicit `remember` needs no
LLM. If a call times out, a write may have committed; check `/luminary activity`
before retrying.

## Update and remove

```sh
pi update               # updates pi and its extensions
pi remove npm:luminary-memory-pi
```

Removing the extension does not delete your memories. Add `--local` for a
project-scoped install (pi asks you to trust the project first).

With the installer: `--check` and `--dry-run` change nothing, `--uninstall --agents pi`
removes only pi's registration, and `--prune` removes unused bridge environments.
Offline use needs a healthy cached runtime and the embedding model in cache.

## Build from source

```sh
python -m pip install -e .
npm ci --ignore-scripts
npm run build:plugins
export LUMINARY_PYTHON=/absolute/path/to/venv/bin/python
pi install /absolute/path/to/luminary-memory/plugins/pi
```

Use the native package **or** the copied adapter
(`luminary-memory hook install pi`), never both. The installer replaces its own
copies cleanly and preserves any you modified.

## Links

[Integration guide](https://github.com/alertxsto/luminary-memory/blob/main/docs/agent-integrations.md) ·
[pi package contract](https://github.com/badlogic/pi-mono/blob/main/packages/coding-agent/docs/packages.md) ·
[pi.dev package catalog](https://pi.dev/packages?name=luminary)
