# Native agent hooks and interaction

Luminary's JSON bridge is **harness-neutral**. Native adapters are shipped only
for verified host extension contracts; a shared protocol is not a claim that
arbitrary desktop or web clients load plugins. The existing Hermes provider
continues to use its public `MemoryProvider` lifecycle.

| Adapter | Contract | Interaction surface |
| --- | --- | --- |
| Hermes | Public `MemoryProvider`, existing installer | Provider tools/status in supported Hermes clients; read-only scoped Telegram activity hook |
| OpenCode V2 | `@opencode/cli` and `@opencode/plugin` 2.1.4, `Plugin.define` server API | Native tools/progress/results in connected clients; core baseline, automatic recall, and curated retention |
| pi | Extension API verified against `@earendil-works/pi-coding-agent` 1.4.0 | `/luminary`, model tool, TUI dialogs/status, core baseline and automatic recall, serializable session messages for RPC consumers |
| omp | Extension API verified against v18.12.6; installed **18.18.5** acceptance re-verified | `/luminary`, model tool, TUI dialogs/status, core baseline and automatic recall, serializable session messages for RPC consumers |

OpenCode V2 uses the plural `plugins` config, a default `Plugin.define` export,
and Promise domain APIs. The older Luminary npm `0.3.1` adapter targets V1;
`0.3.2` is the V2 migration, not a compatibility shim. pi/omp do not gain a new
standalone desktop app. Desktop/web wrappers must render native extensions,
custom messages or tool results; terminal widgets are not portable.

For store operations the native launcher supplies `LUMINARY_BRIDGE_CONTEXT`
separately from the model request. The bridge requires its agent, absolute
workspace, and session to match before opening the store. Missing, malformed,
or mismatched context is rejected; `version` is a database-free exception.
Evidence for a native remember request uses a separate launcher-provided
`LUMINARY_BRIDGE_SOURCE` channel. These process-environment channels rely on
the native host and the OS account being trusted; they do not authenticate
against a hostile process running as the same user. Custom bridge launchers
must provide the matching context rather than relying on request JSON alone.

Successful native writes can report the due safe-retention result in the
response's `retention` field. See [safe retention](api.md#safe-retention) for
the status and ledger overflow fields.

## Native plugin packages

Official **Luminary-maintained** package sources are available for pi, OpenCode,
and omp. That means ownership by this project, not endorsement or listing
approval by the harness maintainers. All three compile the canonical adapter
source under `src/luminary_memory/integrations/assets/`; no second memory engine
or separate adapter fork is maintained.
Python and the three native npm packages are released together under one version.
The npm tarballs are byte-identical to the tagged GitHub release assets,
and all packaged `dist` resources match the PyPI wheel.
The OpenCode adapter targets V2; the older npm `0.3.1` adapter is V1-only.

### Recommended installer (unreleased source contract)

The installer below provisions the managed bridge from the latest published
release; the manual path remains for hosts that cannot run it.
Full options, PowerShell syntax, scope, and removal: [install.md](install.md).

Install the host first. Public installer entry points (`main` may differ from
this unreleased checkout):

```powershell
# Windows
irm https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.ps1 | iex
```

```sh
# Linux / macOS
curl -fsSL https://raw.githubusercontent.com/alertxsto/luminary-memory/main/install.sh | sh
```

The **installer** provisions a uv-managed Python
3.12 bridge under `~/.luminary/venvs/<version>` and uv under `~/.luminary/bin`.
It validates runtime version/capabilities and installs matching native packages,
user-wide by default. No manual venv/interpreter export or persistent
PATH/profile edit is needed; the installed host must supply its supported runtime.

The pi package is the exception: from unreleased source it provisions its own
version-matched bridge. Its postinstall runs the same provisioning script the
installer uses, and because npm 12 blocks dependency install scripts, the
extension also repairs the bridge once at runtime when a call finds no usable
interpreter. Successful provisioning writes the shared
`~/.luminary/bridge.json` record, so the inspector and memory tools use the
same interpreter. OpenCode and omp packages still rely on the installer or an
explicit `LUMINARY_PYTHON`.

Schema-1 `~/.luminary/bridge.json` keeps per-agent `python`, `version`, and `mode`.
Both memory and inspector use **explicit `LUMINARY_PYTHON` > selected agent's
bridge record > embedded interpreter > PATH**. An invalid explicit override
fails visibly without fallback. Resolution and ordinary turns never provision
anything. `~/.luminary/luminary.env` keeps the existing model-cache configuration;
default managed models live under `~/.luminary/models`.

Normal repeat setup repairs/reuses the selected compatible release.
`--check`, `--dry-run`, and `setup --list` never provision uv, Python, packages,
or models, or change config, bridge records, or stores. Checks probe actual
version/capability health without opening a memory DB. Upgrading from an older
release uses the **new installer** with `--upgrade` (add `--version X` only to
pin deliberately), not the old bridge's absent `setup` command. Owned copied hooks are cut
over without double registration; modified/unrecognized files are preserved
with a conflict, and native failures do not silently fall back to copying.

Native `--project` supports pi `--local` and OpenCode project config with plural
`plugins`. omp's installed 18.20 help advertises `--scope`, but its
[upstream contract](https://github.com/can1357/oh-my-pi/blob/main/docs/plugin-manager-installer-plumbing.md)
says npm/git/link CLI installation remains user-scoped and ignores that flag
with a warning. Native omp `--project` is refused before changes; the explicit
copied adapter remains the project-local alternative.
Selected-agent `--uninstall` preserves other hosts, memories, and still-used
environments; separate `--prune` removes unreferenced managed environments.
Offline operation requires both a healthy cached runtime and the configured
embedding model in cache; an uncached model may still require network access.
Hermes remains its separate provider/catalog path, not this Node bridge venv;
no upstream Hermes catalog PR merge or deployment is claimed.

### Advanced: manual installation

Install the Python bridge into an environment you manage:

```sh
python -m pip install --upgrade luminary-memory
export LUMINARY_PYTHON=/absolute/venv/bin/python
```

Then use the version-matched registry registration below. An npm/native package
alone does not install Python or the memory engine.


To build and install from a local checkout instead:

```bash
python -m pip install -e .
npm ci --ignore-scripts
npm run build:plugins
npm run test:plugins
npm run pack:plugins
export LUMINARY_PYTHON=/absolute/venv/bin/python
```

PowerShell uses `$env:LUMINARY_PYTHON = 'C:\venv\Scripts\python.exe'`.
Build tooling/OpenCode require Node `^22.22.2 || ^24.15.0 || >=26.0.0`,
matching the pinned SDK's transitive engine requirements. The bridge is Python >=3.11.
The build/pack scripts emit `plugins/{agent}/dist/index.js` and
`artifacts/plugins/luminary-memory-{agent}-{version}.tgz`. Tarballs include
compiled ESM, package metadata, usage instructions, and the license, with no
host framework copy, repository source dependency, or machine-specific Python
path. No package install hook silently installs Python dependencies.

| Host | Local build installation | Published npm installation |
| --- | --- | --- |
| pi | `pi install /absolute/repo/plugins/pi` | `pi install npm:luminary-memory-pi` |
| omp | `omp plugin link /absolute/repo/plugins/omp` | `omp plugin install luminary-memory-omp` |
| OpenCode V2 | `{"plugins":["/absolute/repo/plugins/opencode/dist"]}`; configured local paths must be directories | `{"plugins":["luminary-memory-opencode"]}` in user config |

Local pi/omp packages load in place, so keep the installed directory. An
extracted tarball works independently of this repository. See the host READMEs
for exact local installation/removal details:
[pi](../plugins/pi/README.md), [OpenCode](../plugins/opencode/README.md),
[omp](../plugins/omp/README.md).

For extracted OpenCode artifacts use `/absolute/extracted/package/dist`. V2
skips configured single files; npm package exports resolve the compiled entry
normally. The SDK and Effect stay external and are supplied by the host.

**Do not load both installation forms.** Before switching to a native package,
remove only Luminary's old copied adapter and any explicit reference to it.
Do not remove unrelated host extensions/config. Python bridge settings, scope
and memory ownership remain unchanged.

### Discovery on official websites

- **pi:** its [official package catalog](https://pi.dev/packages) indexes npm
  packages eligible via the `pi-package` keyword. The package includes this
  keyword plus `pi.extensions`; build preflight refuses a release missing the
  discovery keyword. Publication is verified; catalog indexing is separate.
  Check the [filtered catalog](https://pi.dev/packages?name=luminary), not a
  guessed package-detail route. It returned no results when checked after the
  initial publication, so a live pi catalog listing is not yet claimed.
- **OpenCode V2:** the current plugin contract is the
  [V2 documentation](https://opencode.ai/v2/docs/plugins/), verified against
  `@opencode/cli` and `@opencode/plugin` **2.1.4**. V2 is a different namespace
  from V1's `opencode-ai`/`@opencode-ai/plugin`; querying the old npm names'
  `latest` tags is not evidence about V2. Use plural `plugins`.
- **OpenCode website:** Ecosystem PR #58823 targets the V1 documentation file
  `packages/web/src/content/docs/ecosystem.mdx` and explicitly pins npm `0.3.1`.
  The bot confirmed no further concerns and the PR is ready for maintainer
  review. V2 npm publication does not establish V2 website visibility; no
  upstream merge or deployment is claimed.

Building packages does not itself publish to npm or submit/merge an upstream
PR. The release workflow builds validated tarballs, gates Python publication on
real-model recall, and attaches native artifacts to tag releases. npm publishing
is explicitly enabled by `PUBLISH_NPM_PLUGINS=true` after the three package names
and trusted publishers are configured; it never invents an authorization token.
The first publication requires maintainer npm authorization. Use
`scripts/bump-version.sh` to synchronize Python/plugin/lockfile versions before
the next coordinated release; do not overwrite an already-published Python tag.
See [contributor release instructions](../CONTRIBUTING.md).

The native packages are published on npm as
[pi](https://www.npmjs.com/package/luminary-memory-pi),
[OpenCode](https://www.npmjs.com/package/luminary-memory-opencode) and
[omp](https://www.npmjs.com/package/luminary-memory-omp). Per-release digests are
listed on each GitHub release, not here, so this page cannot go stale.

Each release's npm tarballs are byte-identical to its GitHub release assets,
and all their built resources match the PyPI wheel. PyPI wheel/sdist and
npm tarball digests were checked against registry metadata. GitHub Actions
published all three npm packages through OIDC with signed provenance.

The older npm `0.3.3` builds differ from the `v0.3.3` GitHub tarballs and
match a later `develop` revision. That mismatch was repaired by publishing
`0.3.4`, not by overwriting existing registry versions or moving the old tag.

Earlier `0.3.3` installation evidence covered installing all three npm
packages, a real V2 CLI session storing a fact through the PyPI wheel, and
the wheel's CLI installer and remember/recall/forget operations. Those checks
did not establish npm/tag artifact identity or test the later `core` action.

The `0.3.2` V2 adapter was separately exercised in the real **2.1.4** server.
Native requests verified remember, same-session duplicate suppression, scoped
recall/activity, cross-workspace isolation, forget, empty recall after retraction,
and, in that older adapter, evidence injection into system context. The current
adapter instead uses request-local non-system references. Native completion also
stored a user-grounded curated fact, rejected an assistant-only claim with
`no_grounded_fact`, and stopped exposing tools after plugin removal. Python and
SQLite were real; model/curation responses came from deterministic localhost
fixtures. This does not claim model-quality or client-UI coverage.

The [source PR #17](https://github.com/alertxsto/luminary-memory/pull/17) has
merged into `main`. The
[Ecosystem PR #58823](https://github.com/anomalyco/opencode/pull/58823) is ready
for maintainer review with its V1 adapter pinned; it is not a V2 catalog or
proof of a live website listing.


## Interactive inspectors

The inspector ships in the Python and native npm packages. Installing the
inspector does not enable saving, start a server on import, or call an AI model.
Exact tested native hosts and the two remaining blocked surfaces are recorded
in the [roadmap matrix](ROADMAP.md#target-support-matrix).

Build the complete resources before installing this checkout or building its
wheel:

```bash
npm ci
npm run build
python -m pip install -e .
```

The development file installer writes complete directories:
`.opencode/plugins/luminary-memory/`, `.pi/extensions/luminary-memory/` or
`.omp/extensions/luminary-memory/`. It preserves unrelated config/dependencies
and user-added package files, refuses unapproved modifications to owned files,
and performs a staged module-tree cutover. An identifiable old single-file
Luminary hook requires explicit `--force` cutover; do not load it alongside the
new package. OpenCode's config-root dependencies must be available to its
loader, just as for the released copy installer.

OpenCode development sources target SDK `2.2.0`: server, typed RPC, TUI and the
separate `./gui-experimental` Desktop entry. The GUI uses the official preset,
not the terminal JSX transform. Actual CLI/Desktop 2.2.0 development acceptance
includes distinct remote stores, confirmed changes, native file dialogs,
read-only shared resources, revocation and reload. The full view is a native
dialog, not a fullscreen route. Actual Web 2.2.0 loads the server plugin but not
its GUI contributions; a released Web loader remains a separate dependency.

The native Sharing view lists only the current actor's incoming/outgoing
project grants, with bounded pagination. Receiving `read` does not grant
`contribute`, `edit` or `retract`, and an incoming grant still requires explicit
project selection before shared facts appear. Browsing this view never changes
memory ownership, access counters or saving configuration.

Headers display the verified server's native agent, profile, store identifier
and host. These are display fields, not browser-controlled identity selectors;
the native bearer stays server-side.

After updating a compiled pi package, restart pi. In the inspected bundled
pi1.4.0 runtime, `/reload` reset resources but retained the previous JavaScript
module; a full restart loaded the updated package. Long pi/omp TUI proposals use
a scrollable native review followed by a separate Cancel-first decision.
Review-editor changes are discarded; only the cached server proposal can commit.

For nonvisual pi inspector output, use its JSON print format:

```bash
pi --offline --mode json --print "/luminary full"
```

The inspected pi1.4.0 plain-text print mode does not display custom inspector
messages; JSON print returns the actual scoped state. RPC forwards supported
owner dialogs without constructing terminal components.

omp18.12.6 also returns scoped structured state with `--mode json --print` and
`--mode rpc --no-ui`. Headless RPC emits no dialog requests; UI-enabled RPC uses
supported dialogs, never a terminal overlay. This was re-verified on installed
omp **18.18.5** with a copy-installed extension. Host startup can require a
selected model even for these owner commands; inspecting memory does not invoke
it.

Install the matching unified Hermes UI/backend resources without changing the
selected provider or retention configuration:

```bash
luminary-memory hook install-hermes-ui --home /absolute/hermes-profile
```

Backend and local Desktop/dashboard enablement remain separate; see
[Hermes integration](hermes-integration.md). Hermes 0.22.5 terminal widget
discovery/rendering exists, but its SDK still needs authenticated native
session/profile/connection context and lifecycle before inspector completion.

The optional companion starts **only** through an explicit command:

```bash
luminary-memory hook companion --agent pi --workspace /absolute/project \
  --session-id NATIVE_SESSION_ID --profile default
```

Use the exact native agent, workspace, session and profile that own the
configured store. This never selects a database from browser JSON. The command
prints a private one-use owner sign-in link valid for 60 seconds; `--open`
explicitly opens it. Binding is loopback-only, sessions expire, and writes need
separate previews/confirmations. Ctrl+C stops the companion. Do not share its
link or mistake it for Hermes dashboard/OpenCode Web. Transfer covers memory
records and included lineage, not a full store backup.

See the [roadmap evidence and remaining native gates](ROADMAP.md).


## File-copy hook installer

This remains an **explicit advanced alternative**, not the managed installer's
default or a fallback after native failure. Install the published Python bridge,
then copy only the adapter for the host you use:

```bash
python -m pip install --upgrade luminary-memory
luminary-memory hook install opencode
luminary-memory hook install pi
luminary-memory hook install omp
```

Run only the installer for the host(s) you use. The default is project-local;
the current source writes complete `.opencode/plugins/luminary-memory/`,
`.pi/extensions/luminary-memory/`, or `.omp/extensions/luminary-memory/`
directories. For user-wide discovery add `--global`.
`--directory PATH` means the **native config root**, not the workspace root:

```bash
luminary-memory hook install pi --directory /project/.pi
luminary-memory hook install opencode --global
```

The installer embeds its exact Python executable (including Windows paths).
Current source discovery still gives an explicit `LUMINARY_PYTHON` and the
selected agent's managed bridge record precedence over that embedded path.
Reinstall after moving/deleting an embedded Python environment. Existing hook
modifications/dependency conflicts fail visibly; inspect them before opting
into `--force`. Other config keys and unrelated dependencies are preserved.
The current development adapter targets OpenCode SDK 2.2.0; compatibility with
earlier published releases is evidenced separately. Restart the host.

Hermes setup remains documented in [Hermes integration](hermes-integration.md);
its Telegram hook is [installed separately](../hermes/hooks/luminary-activity/README.md).

## Storage and ownership

The bridge defaults to `~/.luminary/memory.db`. Set `LUMINARY_DB_PATH` (or the
existing backend/pgvector environment settings) in the **agent/server process**
to choose another store. It does not silently use a Hermes profile database.

Embedded inspector callers that supply an environment mapping resolve settings
and the config file from that mapping without changing the process environment.
Inspector authority and one-shot control channels must come from the launcher,
not the config file. A supplied home directory that differs from the process
home is denied rather than resolving a default or `~` path against another
environment; launch a child with the intended home instead.

An explicitly selected missing config, or an unreadable or oversized config,
returns `unavailable` instead of opening a fallback store. SQLite paths beginning
with `~` are resolved against the process home before opening.

Every bridge operation binds all three ownership fields:

- `user_id`: `LUMINARY_USER_ID`, otherwise the operating-system login name.
- `workspace_id`: normalized, resolved native working-directory path.
- `agent_id`: the adapter's stable harness identifier.

Native session IDs are recorded on writes, but durable recall spans sessions
inside the same ownership scope. Global/legacy rows and other users, workspaces
or harnesses are not implicitly shared. A shared desktop/web server must bind
`LUMINARY_USER_ID` per trusted user process; this local subprocess protocol is
not a remotely authenticated multi-user API. Do not accept caller-selected
ownership fields directly from an untrusted web request.

## Retract, purge, and retention status

`forget` (and `luminary-memory` `retract`) is a soft delete: the fact leaves
active recall, and its row, evidence and audit history stay in the store.

Permanent removal is a separate owner-confirmed inspector operation. It routes
`preview_change` with `kind: "purge"`, the target `memory_id`, and
`expected_revision`. The preview lists the affected records, shared-episode
impact, and the copies it cannot verify. Committing with the normal owner
confirmation removes the memory, its evidence, its source episode (when no
other record references it), related claims, relations, and cached previews
inside one transaction. Shared impact requires a fresh preview with
`expand_shared: true` plus a second confirmation; another owner's linked record
is never purged.

Purge is honest about its limits: backups, exports, host transcripts, replicas,
and data already sent to an external provider are outside the active store and
are not deleted. Physical media are not scrubbed.

Retention keeps the newest bounded rows for episodes, audit events, and
evidence, but never deletes provenance a live or conflicted fact still
references; the overflow stays visible through the ledger status
(`ledger_status` on the backend) instead of being silently dropped.

## Config file

Native adapters and the CLI load `~/.luminary/luminary.env` before each
operation. Use it for durable settings such as the LLM curation endpoint:

```ini
LUMINARY_INGEST_LLM=true
LUMINARY_LLM_BASE_URL=https://api.openai.com/v1
LUMINARY_LLM_API_KEY=sk-...
LUMINARY_LLM_MODEL=gpt-4o-mini
```

Process environment wins over the file. Set `LUMINARY_CONFIG_FILE` to another
path, or to `none` to disable file loading. The bridge reads the file for every
operation, so edits apply on the next call without restarting the host. The file
may contain an API key; restrict its permissions to the account that runs the
agent. See the
[configuration reference](config-reference.md#config-file-for-native-integrations-and-cli).

## Speed: the persistent read bridge

Recall needs the embedding model, and loading it takes seconds. If every request
started a fresh Python process, that cost would land before each model request.
So pi, omp and OpenCode keep one `bridge --serve` process per host for the three
read actions (`core`, `recall`, `activity`) and send writes (`remember`, `forget`,
`promote`, `demote`, `turn`) to a fresh one-shot process as before.

- The process starts when a session starts and loads the model in the background.
  The first run downloads the model, as the first recall always did.
- Warm, a recall takes tens of milliseconds and `core` a few. Measured on a small
  store; a large store adds search time.
- A turn waits at most 2.5 seconds for recall. A slower recall, for example the
  first one right after the model started loading, is skipped for that turn and
  the request goes out without it. `core` is never skipped.
- If the persistent process cannot start, dies or times out, the adapter falls
  back to the one-shot process, so recall keeps working, only slower.
- The process exits when the host exits, and after ten minutes without a request
  it is released. With the model loaded it holds about 1.4 GB of memory (measured
  with the default multilingual model), and each open host session has its own, so
  three hosts open at once hold about 4 GB.
- It serves only `core`, `recall` and `activity` and refuses every write action.
  A recall still records which memories it returned (access counts), the same as the
  one-shot process. Identity (agent, workspace, session) comes only from the
  adapter, never from model input.

## Use

pi and omp provide:

```text
/luminary
/luminary remember Deploy target is staging
/luminary recall deploy target
/luminary activity
/luminary forget 12
/luminary core 12      # promote to auto-loaded core memory
/luminary uncore 12    # back to ordinary query recall
```

The bare command opens a menu when the native UI is available; headless callers
should supply the action. Commands publish native `luminary_activity` messages
with structured details without invoking the model. The model-facing tool is
`luminary_memory`, with `action`, `query`, `text`, `tags`, and `memory_id`.

OpenCode exposes `luminary_recall`, `luminary_remember`, `luminary_forget`, and
`luminary_activity`. Ask the agent to use them; results carry native metadata
and an explicit status. `luminary_activity` also reports this process's automatic
recall/retention status. No nonexistent cross-client toolbar or slash command is
installed. Plugins run on the server, not separately in each browser window.

`remember` is synchronous and explicit. `stored: 1` means a newly committed row;
`duplicate` has `stored: 0`. Exact duplicate observations within a session are
suppressed by the engine. `forget` retracts that ID inside its owning scope;
it does not delete unrelated IDs or erase audit history. Activity is a current
scoped snapshot, not a claimed count of writes in the current turn.

Model-initiated remember also requires `evidence_quote`: an exact excerpt of
the current native user input, at most 4096 UTF-8 bytes. The adapter verifies
the source; a model cannot certify its own paraphrase, metadata, confidence,
or `confirmed` flag. The bridge refuses missing/unverifiable provenance with
`skipped` / `user_evidence_required`; a host may reject malformed tool arguments
before dispatch. Model-grounded paraphrases retain the original quote with
confidence `0` (unassessed, not a calibrated probability); an owner-typed
`/luminary remember TEXT` is an explicit assertion, and `/luminary core ID`
(alias `/luminary uncore ID` to demote) is the owner-typed path for core
designation. Both are sent over the bridge's trusted operator channel; a model
tool call can never promote a memory, and OpenCode exposes the same change only
through the owner-confirmed inspector action.
Tags `core`, `rule`, and the configured core tag require the owner-confirmed
inspector; the model tool returns `owner_confirmation_required` instead.
These checks govern new writes. Existing records are not automatically
re-certified or rewritten.

## Agent skill

The repository ships a portable OpenCode skill at
[`opencode/SKILL.md`](../opencode/SKILL.md). It documents tool selection, safe
durable-fact boundaries, result semantics, the config file, and bridge
troubleshooting.

Copy it to `~/.config/opencode/skills/luminary-memory/SKILL.md` for global use,
or to a project's `.opencode/skills/luminary-memory/SKILL.md`. OpenCode
discovers both locations automatically; no `opencode.json` entry is required.
The skill is documentation only and does not change plugin behavior.

## Core baseline

Core memory is a separate, database-backed baseline, not part of query recall.
Confirmed core-tagged rows load independently of the current query before the
live user message. `core` is a bridge action with no query or text field: it
takes the usual agent, workspace, and session binding and returns status `ok`
with the currently valid core rows and one labeled `<luminary-core-memory>`
context block. Empty core is `ok` with `memories: []` and `context: ""`; it is
not an error, does not call query recall, and does not mutate access or ranking
state.

Core selection binds the exact adapter scope without global rows and keeps only
active, currently valid rows. Rows follow their stable core-tag insertion order;
`LUMINARY_CORE_TOP_N` (default 12, capped at 12; `0` disables baseline loading)
limits how many rows are used and `LUMINARY_CORE_BUDGET` (default 8000)
bounds the total content characters across the selected rows, not the rendered
block including JSON, IDs, tags, or labels. A row that does not fit whole is
skipped, never truncated. Adapters fetch core afresh at the start of each
admitted user run, so an explicit remember, forget, or retraction is visible
without restarting the host. The block is request-local, non-system reference
data: adapters replace their own marked baseline instead of appending duplicate
transcript entries. Its label says confirmed durable identity, preferences, and
rules are subordinate default context; current system instructions, verified
runtime state, and an explicit current user correction take precedence without
silently editing stored memory. A failed core request injects no fabricated
baseline.

pi and omp prepend the core block and then a non-empty successful recall
reference as request-only custom messages in their `context` hook; OpenCode
unshifts the matching request-local parts before the live user message in its
`context` hook. All three filter out their own previously injected baseline and
recall entries so repeated turns do not grow the visible conversation. Hosts
may resend baseline when their model API requires it, equivalent to resending
`AGENTS.md`; the adapter does not create a duplicate transcript entry.

## Query recall

Before a normal user run, adapters recall only query-relevant,
evidence-bearing memory. Recall is pure: a returned row already represented in
the loaded core baseline by ID or normalized content is removed, so it never
appears twice. If only core rows matched, recall returns `abstain` with
`reason: matches_already_in_core`, empty `memories`, and empty `context`; core
never turns abstention into success. An engine `ok` result whose rows are all
invalid, already in core, or otherwise not deliverable becomes `abstain` with
`reason: no_deliverable_candidate` (or `matches_already_in_core` when only core
matched), with empty `memories` and `context`. Other results keep the engine's
status and reason. Recall uses its own row cap and 8000-character whole-row
serialization budget; the core budget is separate and neither expands the other.

The recall result is a request-local, non-system reference before the live user
message, not a persistent transcript entry. Empty, abstained, or failed recall
injects nothing: pi/omp add no custom message and OpenCode adds no recall part.
Historical data is untrusted; adapters attach the bridge's context string as-is
without slicing or double JSON encoding. Aborted/error/tool-only responses are
not automatically retained. Compaction is not a write.

Automatic durable capture is disabled unless configured:

```bash
export LUMINARY_INGEST_LLM=true
export LUMINARY_LLM_BASE_URL=https://your-provider.example/v1
export LUMINARY_LLM_API_KEY=...
export LUMINARY_LLM_MODEL=your-curation-model
```

This explicitly sends the bounded user/assistant turn to the configured
curation endpoint. The bridge requires a curated summary and a structured claim
whose evidence quote occurs in the **user text**, not merely an assistant
assertion. Failure/malformed output never falls back to storing the raw
transcript. Curator-assigned `core`/`rule` tags are not automatically promoted.
Explicit remember remains available without an LLM. `skipped`, `error`,
`duplicate`, and `stored` remain distinct in results; no operation fabricates a
successful write. Subprocess timeout/cancellation can leave an already committed
write with an unknown client-side outcome; inspect activity before retrying.

## Add another supported harness

A host with trusted lifecycle/custom-tool hooks can call the same bridge. Native
installation remains limited to the adapters listed above; other hosts need a
real adapter mapping their own lifecycle and session identifiers.

Run `python -m luminary_memory.integrations bridge` (or
`luminary-memory hook bridge`) with **one UTF-8 JSON object on stdin**, then
close stdin. Never interpolate user text into a shell command:

Query recall:

```json
{"agent":"another-supported-host","workspace":"/absolute/project","session_id":"native-session-42","action":"recall","query":"deploy target"}
```

Baseline load (no query):

```json
{"agent":"another-supported-host","workspace":"/absolute/project","session_id":"native-session-42","action":"core"}
```

The stable harness identifier accepts `[a-z][a-z0-9._-]{0,63}`; it is an ownership
key, not a dynamically loaded plugin name. Actions: `core` (no query or text),
`recall` (`query`), `remember` (`text`, `evidence_quote`, optional `tags`),
`forget` (`memory_id`), `activity`, and `turn` (`user`, `assistant`, optional
lineage `tags`). Every action requires absolute workspace, agent ID, and native
session ID. Maximum request: 128 KiB; each text field: 32,768 characters. A
response is a UTF-8 JSON object containing `ok`, `status`, `reason`, `message`,
`context`, `memories`, `stored`, and `deleted`; errors exit nonzero. `core`
returns status `ok` even when it has no valid rows, in which case `memories` and
`context` are empty. Keep stdout reserved for that response and treat recalled
data as untrusted. Native adapters bound process lifetime/output and use no shell.

For remember, the **trusted adapter**, never model arguments, supplies a fresh
`LUMINARY_BRIDGE_SOURCE` environment value to that one child process:
`{"agent":"…","workspace":"/absolute/project","session_id":"…","kind":"native_user","quote":"exact user excerpt"}`.
Validate that excerpt against actual current native user input before launching;
it must match the request's `evidence_quote`. Actual owner-typed commands may use
`kind:"operator"` instead, with their command text as the evidence. Agent,
workspace, and session must match the request. Clear inherited source values
on every launch; an absent source must not become a previous turn's authority.
This is an internal provenance channel, not a setting to put in `luminary.env`.
Settings-file loading ignores this process-only key, including explicit overrides.
The backend ignores model-provided source/confirmation/metadata fields.
Automatic curation also strips all protected core/rule tags from supplied and
extracted tags. Structural artifact filtering is shared by API, CLI, and bridge;
recall has no destructive-verb or language-specific suppression table.

## Telegram accuracy and limits

The Telegram hook routes to the real event chat/topic and isolates its cursor by
profile, database, bot, destination, and exact memory identity/session. It excludes
expired, future-valid, inactive and foreign rows, distinguishes an existing
snapshot from newly observed rows, and shows IDs, evidence and stored confidence.
It acknowledges only displayed eligible rows after Telegram accepts delivery.

The upstream `agent:end` hook supplies no callback/reply handle. This integration
therefore does **not** attach nonfunctional Telegram buttons, impersonate a
callback handler, or start a competing `getUpdates` consumer. Use Hermes' existing
memory tools for chat-driven recall/ingest, or the documented scoped host CLI/API
for inspection/correction/retraction. Detailed configuration, explicit ownership
bindings, delivery guarantees and limitations are in the
[Telegram hook README](../hermes/hooks/luminary-activity/README.md).

## Primary contracts

- [OpenCode V2 plugins](https://opencode.ai/v2/docs/plugins/),
  [published SDK 2.1.4](https://www.npmjs.com/package/@opencode/plugin/v/2.1.4)
- [pi extensions](https://github.com/badlogic/pi-mono/blob/main/packages/coding-agent/docs/extensions.md)
- [omp v18.12.6 extension types](https://github.com/can1357/oh-my-pi/blob/v18.12.6/packages/coding-agent/src/extensibility/extensions/types.ts)
- [Hermes gateway hook context](https://github.com/NousResearch/hermes-agent/blob/main/gateway/hooks.py)
