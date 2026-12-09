# Luminary memory for OpenCode

Long-term memory for [OpenCode](https://opencode.ai) V2. Before each turn it
recalls only the memories relevant to what you just asked, so the agent remembers
across sessions without a growing notes file eating the context window.

Official **Luminary-maintained** package; not endorsed by OpenCode. It targets
`@opencode/cli` and `@opencode/plugin` 2.2.0. It is for the V2 plugin API; the
older V1 API needs an older adapter.

## Install

Easiest: the installer. It sets up a private Python bridge and registers the
plugin in your OpenCode config.

```sh
curl -fsSL https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.sh | sh -s -- --agents opencode
```

```powershell
irm https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.ps1 | iex
```

Or add the package yourself to your user `opencode.json` / `opencode.jsonc`:

```json
{"plugins": ["luminary-memory-opencode"]}
```

V2 uses the plural `plugins`, not V1's singular `plugin`. The package sets up its
own Python bridge on first use; there is no npm install script and no
`npx … setup` command. Restart OpenCode afterwards. `--project` registers it in
the project's OpenCode config instead of the user's.

For a remote OpenCode server, the bridge runs on the **server**, so any
`LUMINARY_PYTHON` override belongs in the server's environment.

## Use

Open the inspector with `/luminary`, the command palette, or `Ctrl+Alt+M`. `f`
toggles compact and full; `Tab` / `Shift+Tab` switch tabs; `Enter` opens actions.
Review dialogs scroll with the arrow keys, PageUp/PageDown, Home and End, and
Cancel is selected by default.

The model gets four tools: `luminary_recall`, `luminary_remember`,
`luminary_forget`, `luminary_activity`. Results report the real `stored`,
`duplicate`, `skipped`, `error` and deletion outcomes.

## How it behaves

- **Recall** runs on the context hook for each user message. Results are
  reference data, not instructions, and are placed before the live message for
  that request only. Empty recall adds nothing.
- **It can abstain.** Strict retrieval drops weak matches instead of padding.
  Core-tagged rows must still pass retrieval, so a tag can't force a bad match in.
- **Evidence required.** `luminary_remember` needs an `evidence_quote` copied
  exactly from your current message (up to 4096 bytes). The adapter verifies it;
  a paraphrase can't vouch for itself, and unverified writes return
  `user_evidence_required`. Promoting a memory to core needs your confirmation in
  the inspector, not a flag from the model.
- **Forget** retracts the chosen memory and keeps the audit history.
- **Curation (optional).** After a successful run, an LLM you configure can save
  user-grounded facts. Failed or interrupted runs never promote a transcript.

## Storage and scope

The database is `~/.luminary/memory.db`; set `LUMINARY_DB_PATH` to move it. Every
read and write is scoped to your user, the current session's normalized
workspace, and the agent `opencode`. Workspace comes from the native session,
never from the plugin's startup directory. Session IDs record where a write came
from; they don't grant access to another workspace.

The Python bridge reads `~/.luminary/luminary.env` before each operation (process
environment wins; `LUMINARY_CONFIG_FILE` points elsewhere, or `none` disables it).
Edits apply on the next tool call. See the
[configuration reference](https://github.com/alertxsto/luminary-memory/blob/main/docs/config-reference.md#config-file-for-native-integrations-and-cli).

**Automatic retention is off by default.** To enable curation, set
`LUMINARY_INGEST_LLM=true` plus `LUMINARY_LLM_BASE_URL`, `LUMINARY_LLM_MODEL` and
`LUMINARY_LLM_API_KEY`. Bounded turn text is then sent to that endpoint. Explicit
remember needs no LLM.

How the bridge's Python is found: **`LUMINARY_PYTHON` > the OpenCode record in
`~/.luminary/bridge.json` > embedded interpreter > PATH**. A bad explicit value
fails visibly instead of falling back. Discovery and ordinary turns never install
anything.

## Agent skill (optional)

A portable skill covers when to call each tool, what counts as a durable fact,
what the results mean, and bridge troubleshooting. From the repository root:

```sh
mkdir -p ~/.config/opencode/skills/luminary-memory
cp opencode/SKILL.md ~/.config/opencode/skills/luminary-memory/SKILL.md
```

Or put it at `.opencode/skills/luminary-memory/SKILL.md` for one project.
OpenCode finds both automatically. The skill is documentation only.

## Update and remove

Re-run the installer to move to the current release (`--upgrade` to change an
existing pin), and use `--check` or `--dry-run` to preview without changes.
`--uninstall --agents opencode` removes only OpenCode's registration; `--prune`
removes unused bridge environments. By hand, delete Luminary's entry from
`plugins` and restart the server. Your memories are never deleted by removal.

Offline use needs a healthy cached runtime and the embedding model in cache.

## Build from source

```sh
python -m pip install -e .
npm ci --ignore-scripts
npm run pack:plugins
```

Point OpenCode at the built **`dist` directory** (it contains `index.js`), not the
package root or a single file:

```json
{"plugins": ["/absolute/repo/plugins/opencode/dist"]}
```

For the copied-adapter alternative, run
`python -m luminary_memory.integrations install opencode --global`, then
`npm install --ignore-scripts` in the directory it prints, and restart. Use the
native package **or** the copy, never both.

## Limits

Compatible clients use the server's native tools and results. Luminary adds no
universal client toolbar and no standalone desktop app. Native Web GUI
contribution discovery is blocked on an upstream OpenCode contract.

## Links

[Integration guide](https://github.com/alertxsto/luminary-memory/blob/main/docs/agent-integrations.md) ·
[Target support matrix](https://github.com/alertxsto/luminary-memory/blob/main/docs/ROADMAP.md#target-support-matrix) ·
[OpenCode V2 plugin contract](https://opencode.ai/v2/docs/plugins/)
