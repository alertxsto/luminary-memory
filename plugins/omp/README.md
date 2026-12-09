# Luminary memory for omp

Long-term memory for [oh-my-pi](https://github.com/can1357/oh-my-pi) (omp). Before
each turn it recalls only the memories relevant to what you just asked, so the
agent remembers across sessions without a growing notes file eating the context
window.

Official **Luminary-maintained** package; not endorsed by omp's maintainers. It
packages the canonical Luminary omp adapter, not a second memory engine.

## Install

```sh
omp plugin install luminary-memory-omp
```

Or use the installer, which also detects other supported agents:

```sh
curl -fsSL https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.sh | sh -s -- --agents omp
```

```powershell
irm https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.ps1 | iex
```

Restart omp, then run `omp plugin list` to confirm. The package provisions its
own Python bridge on first use, so no separate Python or Bun setup is needed; omp
supplies its embedded Bun runtime.

The extension targets omp v18.12.6. Building from source uses Node.js 22.22.2 or
newer in the 22.x line.

## Use

```text
/luminary                          open native dialogs
/luminary remember Deploy target is staging
/luminary recall deploy target
/luminary activity
/luminary forget 12
/luminary core 12                  always load this memory
/luminary uncore 12                back to on-demand recall
```

The model gets one tool, `luminary_memory`. Commands report structured
`luminary_activity` messages and never start a model turn. Dialogs and status
need omp's native UI; headless callers pass the action explicitly.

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
the resolved workspace path, and the agent `omp`. Other users, workspaces,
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
omp plugin install luminary-memory-omp     # re-run to move to the current release
omp plugin uninstall luminary-memory-omp
```

Removing the plugin does not delete your memories. With the installer, `--check`
and `--dry-run` change nothing, `--uninstall --agents omp` removes only omp's
registration, and `--prune` removes unused bridge environments. Offline use needs
a healthy cached runtime and the embedding model in cache.

### Project scope

Native omp plugins are **user-wide only**. The omp CLI shows a `--scope` flag but
its plugin manager ignores it for npm, git and link installs, so the installer
refuses `--project` for omp instead of silently installing globally. For a
project-local install use the copied adapter:

```sh
luminary-memory hook install omp
```

Use the native package **or** the copied adapter, never both.

## Build from source

```sh
python -m pip install -e .
npm ci --ignore-scripts
npm run build:plugins
export LUMINARY_PYTHON=/absolute/path/to/venv/bin/python
omp plugin link /absolute/path/to/luminary-memory/plugins/omp
```

Rebuild in place and restart omp after changes; npm and git upgrades do not
update local links.

## Links

[Integration guide](https://github.com/alertxsto/luminary-memory/blob/main/docs/agent-integrations.md) ·
[omp plugin manager contract](https://github.com/can1357/oh-my-pi/blob/v18.12.6/docs/plugin-manager-installer-plumbing.md) ·
[omp extension loading](https://github.com/can1357/oh-my-pi/blob/v18.12.6/docs/extension-loading.md)
