# Changelog

## [0.3.11] - 2026-12-13

### Fixed

- The pi, omp and OpenCode npm packages were not published for 0.3.10. The release run
  stopped after PyPI, before npm, because the changelog had two 0.3.10 headings and the
  release notes could not be written. 0.3.11 carries exactly the 0.3.10 changes, so it is
  the first npm release since 0.3.9: the `/luminary` menu and inspector fixes in pi, omp and
  OpenCode below reach npm users with it. PyPI already has 0.3.10 with the same Python code.
- The changelog now has a test that fails on duplicate version headings, so a release can no
  longer reach PyPI and then fail to write its notes.

## [0.3.10] - 2026-12-13

### Added

- pi and omp: typing `/luminary` now opens a menu of its subcommands (`full`, `compact`,
  `close`, `recall`, `remember`, `forget`, `core`, `uncore`, `activity`), each with a
  one-line hint. The menu narrows as you type and steps aside once you start the argument.
- OpenCode: `/luminary` and the new `/luminary-full` (the fullscreen inspector, which had
  no slash command) show what they open. OpenCode slash commands take no subcommand menu,
  and recall, remember and forget stay model tools there.

### Fixed

- pi and omp inspector: a refresh, a search or any action no longer sends the selection
  back to the top of the list; the place in the list is kept, and reset only when the list
  itself changes (another tab, a search, the next page, another project).
- pi and omp inspector: the tab picker (`t`) opens on the tab you are viewing instead of
  the first one (OpenCode's picker too).
- pi, omp and OpenCode inspector: `/` no longer opens a dead-end "search" dialog on tabs
  that cannot search (the footer already hid it there).
- pi and omp inspector: `c` (compact) then `/luminary full` returns to the tab you left
  instead of staying on Activity.
- Hermes: choosing shared scope in one profile no longer changes any other profile. The
  provider used to write `LUMINARY_SCOPE_MODE` into the process environment, and one
  gateway process can serve several profiles, so every profile left on the default
  switched to the shared `~/.luminary/memory.db` and the OS user id, and kept it. The mode
  now belongs to each provider instance and its own settings (`Settings.scope_mode`).
- **Behaviour change:** in Hermes an empty `scope_mode` now means isolated. It used to
  follow `LUMINARY_SCOPE_MODE` and `luminary.env`; set `scope_mode` to `user` in the
  profile's own Hermes config to share. pi, omp, OpenCode and the CLI still follow
  `LUMINARY_SCOPE_MODE`.

## [0.3.9] - 2026-12-10

### Changed

- Opening a large store no longer costs more as it grows. Each request opens a fresh
  connection and the schema repair read the whole table twice (180 ms at 50,000
  memories). It now skips both scans when the database is already clean: duplicates
  cannot exist once the unique index is there, and an index makes the lookup for rows
  without a hash free. A database that still needs repair is repaired exactly as before.
- Query expansion and `core` ordering use a new index that starts with the scope
  columns, so SQLite stops at the limit instead of sorting every memory in the scope
  (113 ms to 1 ms at 50,000 memories, same results).
- Vector search computes its norms without a full-size temporary array (about 35 ms
  faster at 50,000 memories, same scores to 1e-6).
- Measured on a synthetic 50,000-memory store built like real data, same machine, back
  to back: warm recall 1.2 s to 0.6 s and `core` 0.25 s to 0.08 s. The two new indexes
  are built once on the first open after upgrading (about 250 ms at 50,000 memories).
  Results do not change: tests pin the order and scores of every path touched.
- Luminary is now described as unlimited long-term memory (it remembers everything and
  shows the model only what each turn needs) in the PyPI, npm and Hermes descriptions,
  the CLI help, the skills, the website and the product brief. It still runs on your
  machine and works offline after the first model download.

- **Default change:** `max_memories` is now `0`, meaning no cap, instead of `1000`. Before,
  a lifecycle pass trimmed a store above 1,000 memories, oldest and least important first,
  which contradicted the unlimited-memory description. Set `LUMINARY_MAX_MEMORIES` (or
  the Hermes `max_memories` setting) to a positive number to get a cap again. Expiry,
  merging near-duplicates and pruning of memories below the minimum importance still
  run as before. Recall slows as a store grows (about 0.6 s warm at 50,000 memories),
  and the docs now say so. The inspector settings form accepts 0 for this value.

### Removed

- The "Released baseline 0.3.5" note on the docs landing page, a version pin in docs.
  Release facts are in this changelog and the GitHub releases.
- Three `bump-version.sh` edits whose target text no longer existed.

### Known limits

- `core` still reads the scope to find the memories tagged `core` (about 80 ms at 50,000
  memories), because SQLite does not use an index for `tags LIKE`.
- Vector search still reads every embedding on each call; warm recall is about 0.6 s at
  50,000 memories and grows with the store.


## [0.3.8] - 2026-12-10

### Fixed

- Core rules could be deleted by the lifecycle job. A rule counted as protected only
  while its importance score was at least `rule_importance`, so raising that setting
  after a rule was saved let the job re-score it and prune it. The `core` tag now
  protects a memory in re-scoring, prune and consolidate.
- omp and pi: `/luminary` could open a view that drew nothing and ignored every key,
  so the terminal had to be closed. Current omp no longer exposes `tui.terminal.rows`;
  the inspector now reads the terminal height through a helper that falls back to
  `terminal.size()`, then stdout, then 24 rows, and cannot throw.
- Keyword search read every row when a query contained a hyphenated or dotted word
  such as "long-term" or "e.g." (1.5 s at 20,000 memories). The extra exact-match
  search is now bounded by the result limit (60 ms for the same query).
- A recall that found nothing on a large store took 5 to 8 seconds (20,000 memories,
  768-dimension embeddings), which the new 2.5 second budget then dropped on every turn.
  The second search pass that runs when a page fills with ineligible rows now reads at
  most 2,000 rows instead of every row, and the scope setting is no longer re-resolved
  for each candidate row. The same query now takes about 1 second. Vector search also
  decodes embeddings in one pass instead of one by one (about 12% faster at 100,000 memories).
- The persistent bridge keeps working when the embedding model cannot be loaded
  (offline, bad cache): the warm-up reports the error and the process stays up.

### Changed

- Faster first token on pi, omp and OpenCode. Every request used to start a fresh
  Python process (about 1.1 s) and load the embedding model again (about 3.4 s)
  before the model request could leave. Reads (`core`, `recall`, `activity`) now go to
  one long-lived `bridge --serve` process per host that serves only reads and keeps the model
  loaded: a warm recall measured 26 to 50 ms and `core` a few milliseconds on a small
  store. Writes still use a fresh process. If the persistent process cannot start,
  dies or times out, the adapter falls back to the one-shot process.
- A turn waits at most 2.5 seconds for recall. A slower recall (the first one, while
  the model is still loading) is skipped for that turn; `core` is never skipped.
- The persistent process starts with the session, exits with the host, and is released
  after ten idle minutes. With the default model loaded it holds about 1.4 GB, per open
  host session. The first run downloads the embedding model, as the first recall always did.
- The embedding runtime is imported only when a vector is needed. A one-shot `core`
  call dropped from 1.1 s to 0.5 s.
- `luminary.env` edits still apply on the next call: the persistent process resets
  its `LUMINARY_*` environment for every request.

### Removed

- `scan_embeddings` and `scan_embeddings_matrix` on the SQLite backend. Nothing called
  them, and their docstrings described a fast path that the code did not use.


## [0.3.7] - 2026-12-10


### Fixed

- omp: the plugin failed to install on omp 19.4.9 and newer ("Export named
  'matchesKey' not found in module '@oh-my-pi/pi-tui'"). omp replaced that TUI
  package and the inspector imported two helpers from it. Key matching and
  width-aware truncation now live in the plugin (`common/terminal-text.ts`), so the
  omp bundle imports no host package at runtime. 0.3.6 of `luminary-memory-omp`
  cannot load on current omp.
- pi had the same exposure (`@earendil-works/pi-tui`) and now uses the same helpers.
  A test fails if any host bundle imports a host TUI package again.
- A host that cannot use its own model (pi, omp, OpenCode) no longer lets
  `ingest_llm` be switched on without an endpoint, which saved nothing and said
  nothing. The settings form and the inspector now refuse it with a reason.

### Changed

- CI loads the built omp plugin in the latest real omp, and the publish workflow
  does the same before anything is uploaded. It also refuses a tag whose commit has
  no passing CI run.
- The release body is written from the CHANGELOG section of the tagged version, and
  the workflow fails if that section is missing, empty or still the bump placeholder.
- `npm run test:plugins` now runs the pi UI tests, which existed but were not wired
  into CI. The pi bootstrap tests stay local-only: they need a prepared interpreter and
  network to build a venv.

## [0.3.6] - 2026-12-10

### Added

- Memory scope can be shared per user instead of isolated per workspace and
  agent: `LUMINARY_SCOPE_MODE=user` (or `scope_mode` in the Hermes config and in
  every native inspector). Different users stay separate. Default is unchanged.
- pi, omp and OpenCode inspectors now expose editable settings (scope mode,
  LLM curation, token budget) backed by the shared `~/.luminary/luminary.env`.
  Secrets are never editable there, and turning on LLM curation shows a privacy
  warning that turn text goes to the configured provider.
- Hermes: LLM curation uses the active Hermes model when `llm_base_url` is
  empty, so no endpoint or model id is needed. **Behaviour change:** installs
  that already had `ingest_llm: true` with an empty base URL now curate through
  the Hermes model instead of doing nothing.
- Hermes: with `scope_mode=user`, memory now lives in the store the other
  harnesses open (`~/.luminary/memory.db`, or `LUMINARY_DB_PATH`) and uses
  `LUMINARY_USER_ID` or the OS user on the CLI, so core and memories written in
  one harness are really visible in the others. Before, each Hermes profile
  kept its own database and "shared" only held inside it.
- Hermes: a recalled memory enters a session's context once; it becomes
  eligible again after compression or a session switch.

### Fixed

- Hermes: core memory was injected into the system prompt and again into every
  turn, and Hermes replays injected context, so the same rules piled up in the
  history. Core now enters the system prompt once and is re-sent only when it
  changes or a new session has no copy, like `MEMORY.md`.

### Changed

- The `pgvector` Python package was never imported and is dropped. `psycopg` is
  now an optional extra: `pip install 'luminary-memory[postgres]'` for
  `backend=pgvector`. SQLite installs get smaller and faster to install.
  **Upgrade step for PostgreSQL users:** run
  `pip install -U 'luminary-memory[postgres]'` (for Hermes, in the Hermes
  environment), or the backend stops with an install hint.
- pi and omp share one bridge implementation. omp now also repairs its managed
  bridge on a stdin write failure, as pi already did.
- Documentation no longer pins release numbers; `scripts/check_versions.py`
  fails the build if one reappears.

- Recall documentation now reports the measured default-model behaviour
  instead of a floor claim that the fixtures do not support. On the micro
  fixture the multilingual default answers recall@10 `0.85` with
  `wrong_hit_rate` `0.00`; the extended fixture, with its documented
  known-limitation case excluded, returns recall@10 `0.91` with
  `wrong_hit_rate` `0.09`, and two of its three no-answer cases return a row.
  The answer-bearing and no-answer cosine bands overlap for this model
  (`0.3697`–`0.8810` against `0.2178`–`0.4467`), so the `0.39` floor is not a
  universal no-answer guard. `scripts/measure-embedding-floor.py` reproduces
  the measurement.

- Added consumer-visible regression tests for the two paraphrases this release
  was about: "Current deployment destination" keeps the current deploy fact,
  and "What display theme does the user prefer?" returns the dark-mode
  preference, both at the cosines the real default model produces.

### Known limitation

- `release_paraphrase` in the extended fixture ("Where does a deploy go after
  review?") is marked `known_limitation: true`: the case keeps its labels, is
  still executed, and is reported with that flag, but it no longer moves the
  strict quality aggregates. Measured on the default model it ranks three
  release-process rows above the deploy fact (`0.4701`/`0.4747`/`0.6389`
  against `0.3697`/`0.3584`). Four pinned cross-encoder rerankers keep the
  same order; larger multilingual models (`multilingual-e5-large`,
  `Qwen3-Embedding-0.6B`, `embeddinggemma-300m`) and a curated per-claim
  index were measured and none makes the deploy fact the top answer.
  Re-measure before removing the flag.

## [0.3.5] - 2026-11-15

Coordinated Python and native-plugin release from one source revision.

- Owner-confirmed purge and retention inventory are reachable from the
  inspector: a purge preview lists affected records and shared-episode impact
  before a single-use confirmation removes the active-store copies, and ledger
  status reports protected overflow instead of hiding it.

### Changed

- The Python client now defaults to `strict_recall` and `evidence_required`.
  An unsupported question abstains instead of returning a topically adjacent
  row, and a fact without stored evidence is not returned. Permissive recall is
  still available through the same settings, now opt-in. Legacy rows without a
  usable evidence quote disappear from results until repaired; see the
  ownership and evidence migration notes.

- Recall no longer lets ineligible rows consume a strategy cutoff: candidates
  are over-fetched and, when a page is saturated, re-read before answering.
  A candidate found only by keyword or graph is scored against the question
  itself, an unsupported lexical hit can no longer suppress a supported
  paraphrase, and confidence gates eligibility while the configured fusion
  weights and importance boost keep deciding order. When every strategy fails,
  recall reports `unavailable` instead of an abstention, and the CLI exits
  non-zero with an error instead of "no relevant memories found".

### Added

- `luminary-memory core <id> [--off]` promotes a memory into auto-loaded core
  context or demotes it again. The rule lives once in `MemoryClient.set_core`
  and the owner-confirmed inspector action delegates to it, so the CLI and the
  panel cannot drift. Only active memories change designation, and a scoped
  client can only change its own records.

- Core designation is now reachable from every supported surface with one
  rule (`MemoryClient.set_core`): the CLI command above, the pi/omp
  `/luminary core ID` and `/luminary uncore ID` commands over the bridge's
  trusted operator channel, the Hermes `luminary_core_add`/`luminary_core_remove`
  tools, and the owner-confirmed inspector action shared by Pi, omp, OpenCode,
  Hermes Desktop/dashboard and the browser companion. A model tool call cannot
  promote a memory, and a scoped client can only change its own records.

- Calibration-independent holdout baseline: `benchmarks/baselines/gold-holdout-real-v1.json`
  records the real-model run over `gold_holdout.jsonl` with separate fake and
  real latency arms (10 warmups, 100 samples) and an explicit cost block. It
  reports the honest current state — abstention `0.33`, wrong-hit `0.25` — with
  USD cost unknown and wall time per correct answer recorded instead.

- `pi install npm:luminary-memory-pi` now provisions its own Python bridge: the
  package postinstall creates the version-matched managed venv under
  `~/.luminary/venvs/<version>` and records it in `~/.luminary/bridge.json`.
  Hosts that skip lifecycle scripts provision on the first session instead and
  report an actionable warning instead of a silent failure. An explicit
  `LUMINARY_PYTHON` is never overridden. The pi inspector renders a Zentui-style
  dense ledger (numbered sections, single accent rail, hairline dividers,
  width-aware key line) over the same authorized controller and confirmation
  flow. The overlay decodes raw terminal sequences, so navigation, section
  jumps and record actions keep working even when the host does not forward
  normalized key names.

- Scoped reads now fail closed on incomplete identities; unscoped local reads
  are limited to fully unowned rows, and cross-scope global reads default off.
  Native bridge requests require matching launcher-provided context. Existing
  partial ownership is not assigned automatically: trusted owners can inventory
  and preview assignment, and native transfer requires an explicit assignment
  opt-in for missing owner fields. Direct import rejects records outside its
  target ownership. See [migration guidance](docs/api.md#ownership-and-legacy-migration).

- One-command managed native setup for OpenCode, pi, and omp through the
  existing POSIX/PowerShell installers. Mutating setup provisions an isolated
  uv-managed Python 3.12 bridge and version-matched native registrations,
  user-wide by default; native npm packages alone do not provision Python.
  Managed tooling stays under `~/.luminary/bin`, bridges under
  `~/.luminary/venvs/<version>`, and existing model-cache settings are preserved.
  Persistent PATH, shell profiles, API keys, saving settings, and memory ownership
  are not changed.
- `luminary-memory setup` exposes selected-agent setup, explicit upgrade,
  read-only check/dry-run/list, per-agent removal, and separate pruning.
  Schema-1 `~/.luminary/bridge.json` retains per-agent `python`, `version`,
  and `mode`. The bridge's database-free `action:"version"` supports health
  checks without opening a workspace, session, or memory store.
- Updated tracked installation/integration guides, native package READMEs, and
  website together, separating unreleased source behavior from published 0.3.4
  and marking manual/copied installation as advanced alternatives.
- Submitted the Hermes provider to the official plugin catalog
  (`plugin-catalog/luminary.yaml`, pinned at `8c8aec9`): the adapter directory
  is now loadable as a standalone plugin, declares a truthful
  `requires_hermes` floor and SPDX license, and ships its own disclosure README.

### Fixed

- A short question no longer abstains when a memory literally answers it. When
  dense similarity sits below the model's measured floor, content-word coverage
  (function words excluded) decides eligibility, so "What is the deploy target?"
  reaches "… deploy target is a private cluster" while an off-topic row that
  shares none of the question's content words still abstains.

- Recall can answer a question asked in the language the memory was written in.
  The default embedding model was English-only (`BAAI/bge-small-en-v1.5`), so an
  Indonesian question about an Indonesian memory scored below the semantic floor
  and abstained while the same question phrased with the stored word answered.
  The default is now the multilingual
  `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` with its own
  measured floor (`0.39`) and abstention gate (`0.27`). The English-only model
  keeps its `0.635` floor, so pinning it restores the previous behaviour.

- A memory saved through the agent tool is no longer stored with confidence
  `0.0`. Confidence is part of the recall score, so a verified memory written by
  the tool could never clear the abstention gate: it was stored, listed, and
  unreachable. Confidence now follows the evidence origin (`operator` `1.0`,
  `user` `0.9`, `curated_user` `0.8`), and a model-proposed memory still cannot
  claim full confidence.

- Changing the embedding model no longer silently de-indexes the store. Recall
  skips rows whose vector width does not match the query vector, so a model
  change left every existing memory permanently unmatchable with no signal. The
  new `luminary-memory reindex` command re-embeds the store, repairs rows whose
  grounding confidence was stored as `0.0`, and recall logs a one-time warning
  when it detects vectors from a previous model.

- The embedding cache no longer defaults to a temporary directory. fastembed's
  default cache lives under `/tmp`, so the model was re-downloaded after every
  reboot and could fill a tmpfs. The default is now `~/.luminary/models`.

- Source setup validates actual bridge version/capabilities instead of treating
  executable existence as health. Repeat mutating setup repairs/reuses the
  selected release; check reports missing, broken, or drifted installations.
- Native memory and inspector launch share local interpreter discovery:
  explicit `LUMINARY_PYTHON`, selected agent's bridge record, embedded interpreter,
  then PATH. Invalid explicit overrides fail visibly without silent fallback.
- Explicit upgrade from 0.3.4 migrates matching native registration, not just the
  bridge record. Owned copied adapters are cut over without duplicate loading;
  modified/unrecognized copies are preserved with a conflict. Native install
  failure does not silently select the copied alternative.
- Check, dry-run, and detection-only list do not bootstrap tooling, runtimes,
  packages, or models, or change config, records, or stores. Selected-agent
  uninstall preserves other hosts and memories; pruning separately removes only
  unreferenced managed environments.
- `MemoryClient` forwards an explicitly supplied model-cache directory to its
  embedding engine instead of silently using the default cache. Hermes installer
  regression fixtures now use real platform venv layouts, including Windows.
- The existing version procedure has a read-only `--check` gate. CI exercises
  installed wheel and extracted npm artifacts across the supported OS matrix;
  publication consumes the exact tested wheel. Source bumps no longer rewrite
  historical released-baseline documentation.

### Compatibility

- Published 0.3.4 predates the managed `setup` command. Migration requires the
  new installer with explicit upgrade to an available supported release; older
  bridges lacking setup are rejected rather than silently copy-installed.
- Native project registration supports pi `--local` and OpenCode project config.
  omp's advertised `--scope` is ignored by its user-scoped npm/git/link CLI;
  native omp project setup is refused before changes. Explicit copied-adapter
  project installation remains available.
- Healthy cached runtime operation does not require setup downloads, but offline
  semantic operations still require the configured model in cache.
- Hermes stays on its separate provider/catalog path, not the Node bridge venv.
  Its catalog submission is not a claim of an upstream merge or deployment.

### Changed

- Rebuilt the public website around blue three-tone lunar artwork, a
  streamlined product introduction, usable code examples, and a full-width
  illustrated wordmark footer.
- Reworked documentation into a responsive navigation/article/contents layout
  while preserving the existing guide URLs, search, code copying, and history.
- Added a shared persistent light/dark theme and keyboard-accessible navigation;
  documentation source links open the tracked files on GitHub.

## [0.3.4] - 2026-11-14

Coordinated Python and native-plugin release from one source revision.
This replaces the mismatched npm `0.3.3` builds without overwriting them.

### Fixed

- The one-command installer now works with a published bridge that predates
  `setup`. It probes for the command, falls back to the bridge's stable
  copy-adapter install, and verifies with the `core` action instead of failing
  on a missing `version` handshake. `~/.luminary/bridge.json` is written
  without a BOM, and the adapter resolver tolerates one.
- Isolate the inspector's default-store test from the operator's home on
  Windows by setting `USERPROFILE` as well as `HOME`.
- Native core memory is now a separate, query-independent DB-backed baseline
  loaded through the bridge's new `core` action, which takes no query. Query
  recall stays pure evidence: it removes rows already present in the loaded
  baseline and returns `abstain` with `matches_already_in_core` when only core
  rows matched, instead of reporting them as a successful query result. The
  OpenCode, pi, and omp adapters refresh their own marked request-local baseline
  each admitted user run, so explicit remember/forget/retraction becomes visible
  without a session restart and repeated turns do not append duplicate
  transcript entries. Core and recall keep separate row and character budgets,
  rows are serialized once without adapters slicing or double-encoding them, and
  empty or failed recall injects no model-bound context or status payload.
  Baseline loading remains disabled by `LUMINARY_CORE_TOP_N=0`.
- Long-lived stores now bound their append-only ledgers. `run_lifecycle()`
  keeps the newest scoped rows for episodes (`LUMINARY_EPISODE_MAX_ROWS`,
  default 10,000), audit events (`LUMINARY_EVENT_MAX_ROWS`, default 50,000),
  and evidence (`LUMINARY_EVIDENCE_MAX_ROWS`, default 50,000); `0` disables a
  ledger's pruning. Current-session continuity and recent audit remain intact.

## [0.3.3] - 2026-11-10

Interactive memory inspection, explicit owner controls and safer native recall.
This version includes only the verified native surfaces and the opt-in loopback
companion; the interactive UI roadmap is incomplete.

### Compatibility

- Native OpenCode Web GUI discovery remains unsupported. Server tools remain
  separate from a client-native inspector; the companion is not a Web plugin.
- Hermes CLI/TUI inspector rendering remains blocked on authenticated native
  context and scope lifecycle. Existing provider and command integrations remain
  separate from that unfinished visual target.

### Added

- Published the Python bridge and all three native npm packages at `0.3.3`.
  The npm packages were published later from `develop`, not the `v0.3.3`
  tag, and their built entry points differ from the downloadable release
  tarballs. Matching version numbers do not establish compatibility or
  identical provenance. Use the tagged GitHub tarballs with Python `0.3.3`
  until a coordinated replacement release is available.
- Optional operator config file (`~/.luminary/luminary.env`) shared by native
  integrations and the CLI. Env-style `LUMINARY_*` settings load before
  `Settings` is constructed; process environment wins, `LUMINARY_CONFIG_FILE`
  overrides the path or disables loading with `none`/`off`, and edits apply on
  the next bridge call without restarting the host.
- Portable OpenCode agent skill (`opencode/SKILL.md`) covering scoped recall,
  user-approved durable writes, ID-scoped retraction, result semantics,
  configuration, and bridge troubleshooting. Install it under
  `~/.config/opencode/skills/luminary-memory/` or a project's `.opencode/skills/`.
- Authorized memory inspector service with bounded browse/detail/history,
  explicit project bindings and independent sharing capabilities. Confirmed
  corrections preserve ownership and create successor versions; stale revisions
  and revoked proposals fail closed instead of overwriting newer content.
- Explicit optional loopback inspector with nine views, deterministic Summary,
  separate owner confirmations, one-use sign-in, session cookies and same-origin
  CSRF protection. Installing or opening a UI does not enable saving or call AI.
- Complete compiled native-package installation instead of copying an orphaned
  TypeScript entry. Unapproved local changes are preserved, and owned legacy
  hooks require an explicit cutover to prevent duplicate loading.
- Keyboard-accessible entity neighborhoods and supporting-memory inspection.
  Recall Activity records actual retrieval rank/score separately from returned
  context order; unrelated core rows cannot turn native recall abstention into success.
- Summary includes authorized lifecycle counts and stored created/updated
  timestamp bounds in UTC, including offset-aware ordering and microseconds.
  Missing or invalid timestamp coverage is explicit; refresh remains offline.

### Fixed

- Inspector dispatch resolves storage and other settings from the same supplied
  launcher environment and config as the authorized context, without mutating
  the process environment. Config files cannot provide trusted inspector channels.
  A conflicting launcher home or unavailable selected config fails closed, and
  `~` SQLite paths resolve before the store is opened.
- The companion treats non-object JSON from the inspector process as a bounded,
  redacted failure, distinguishing read failures from unknown mutation outcomes.
- The release workflow installs the YAML dependency required to import the
  official Hermes SDK in a clean environment.
- OpenCode's compact inspector shows bounded, server-reported record permissions;
  native session, policy and explicit-project changes discard stale snapshots.
  Read-only shared projects no longer display the previous project's edit rights.
  Native sharing cards identify the granting agent, recipient and capabilities.
- The opt-in browser companion includes scoped record permissions in compact
  mode, limits activity rendering to five events and clears the overview when
  its project selection changes.
- Hermes UI installation ignores generated Python bytecode without replacing
  profile-owned caches or activating a provider. Wheels include only required
  native/UI resources, so incidental `__pycache__` files cannot break installation.
- Hermes panels inherit native text colors and use documented host border
  tokens; dashboard themes can no longer turn the whole inspector transparent.
- Hermes tab navigation and refresh select the requested backend projection.
  Sharing displays grants instead of memory rows; memory filters stay limited
  to the views that actually support them.
- Hermes session admission loads the selected view immediately, including the
  native plugin settings page, rather than presenting browse rows as settings.
- Hermes REST inspectors preserve their bound scope through socket reconnects;
  only native session, profile and gateway activation changes invalidate it.
- Hermes compact views now show read-only context, server-reported record
  permissions, up to five activity events, and a full-inspector entry instead
  of squeezing all tabs and mutation forms into a sidebar.
- The dashboard overview uses the rendered native `pre-main` slot, behind an
  explicit open/close control, rather than the unmounted `sidebar` slot.
- omp headless RPC returns the scoped inspector state instead of silently
  discarding it through unavailable dialogs. UI-enabled RPC keeps its native
  dialogs; neither mode constructs terminal components. Acceptance was
  re-verified on the currently installed omp **18.18.5** with a copy-installed
  extension: `/luminary full` JSON state over a seeded store, headless RPC state
  delivery, and UI-enabled RPC opening all nine native dialogs.
- Native OpenCode Summary keeps authorized lifecycle totals and UTC time bounds
  visible even when recent changes are present. Activity and Relations now use
  the same operational and supporting-memory labels as the pi/omp inspector.
- Sharing now lists the native actor's incoming/outgoing grants rather than
  unrelated memory rows. Project, user and actor filtering happens before SQL
  pagination; capability lists remain independent and browsing grants no access.
- Inspector headers expose secret-safe native agent/profile/store/host labels,
  not frontend-selected identity or the native bearer. Long pi/omp terminal
  proposals use a scrollable review and a separate Cancel-first confirmation;
  narrow terminals no longer hide the decision below a long proposal.
- Terminal memory rows identify lifecycle state and revision, including deleted
  and superseded records explicitly requested through status filters. Memory
  search controls appear only on supported views; shared-resource selection
  does not offer native-own-project policy mutations.
- Concurrent store startup now keeps inspector schema inspection and migration
  under the existing cross-process writer transaction. Independent SQLite
  workers no longer race to add the same audit-ownership column.
- Native recall preserves the engine's abstention and returns only relevant,
  current rows, including core-tagged rows only when retrieval selects them.
  Reference data stays outside system instructions, is request-local, and is
  serialized once as complete records. Empty recall adds no model message or
  transcript entry in OpenCode, pi, or omp.
- Native model writes require a bounded quote verified against current user
  input by the adapter, not self-evidence or a model-supplied confirmation flag.
  Per-call launcher provenance cannot be restored from an operator config file.
  User-grounded paraphrases retain their original quote without invented full
  confidence; owner-typed commands remain explicit assertions. Core/rule
  promotion uses the owner-confirmed inspector. Existing records are not
  retroactively re-certified or rewritten.
- Structural transcript-noise filtering now runs in shared API/CLI/bridge
  retrieval as well as Hermes. Short legitimate facts remain eligible.
  Destructive-verb suppression is not reinstated; no language keyword list
  decides whether a live user request may recall.
- Precompiled OpenCode TUI binds Solid/OpenTUI imports to the host's shared
  runtime instead of creating an independent reactive owner and a blank panel.
  Native review dialogs keep the decision visible while complete proposals
  scroll; cancellation is the default.
- OpenCode copy installation now explicitly tells the operator to install its
  declared Node dependencies before restart. It does not silently run npm or
  download memory models.

- Denied inspector responses now refresh their reference time and context
  metadata while clearing inaccessible content, rather than retaining the
  preceding successful read's timestamp.
- Direct npm packaging keeps compiler diagnostics on stderr, preserving valid
  machine-readable `npm pack --json` output without hiding build warnings.
- Native Hermes settings include backend/model configuration and separate
  readiness information without exposing profile credentials. Profile-local
  changes survive restart; unrelated settings do not implicitly enable saving
  or modify sibling profiles.
- Optional explanation requires a nonblank model selection before disclosure;
  a configured URL alone is not reported as a configured explanation.

- Inspector graph reads stay in the selected PostgreSQL schema. A missing graph
  table now reports unavailable instead of silently reading a fallback table.
- Hermes pagination preserves the original operation, project and filters.
  Context/project changes discard the cursor rather than replaying an old page.

- Hermes provider Activity now separates durable saves, duplicate suppression,
  skipped curation, session episodes and recall. Duplicate writes no longer
  claim a new save; replaying an episode does not claim another insertion.
  Queued retention keeps its original session. Prepared context is not reported
  as confirmed model delivery, and operational events do not inflate Summary
  changes or copy raw prompts into Activity.

- PostgreSQL entity expansion now groups unique authorized neighbor names and
  ranks their strongest edges. The previous `DISTINCT`/`ORDER BY` combination
  was rejected by PostgreSQL and silently left the query unexpanded; duplicate
  edges no longer make ranking ambiguous.
- Native bridge recalls now append scoped start/result/error/cancellation events
  without storing raw queries or exception text. Activity replay preserves the
  same source/session/reference metadata; recall never claims a saved memory or
  confirmed injection, and Summary excludes recall events before pagination.
- Activity checkpoints bind replay to the native session, project and current
  access policy. Missing witnessed history raises a visible gap instead of a
  healthy empty result. “Check new activity” loads only unseen events; Refresh
  resets to a recent snapshot without replaying writes.
- Memory-record exports retain source IDs, and imports remap predecessor links
  instead of treating source IDs as destination IDs. Invalid/cyclic lineage is
  rejected; lineage imports roll back on incompatible duplicates or audit
  failure. Independent owners and sessions are no longer collapsed by import
  deduplication, and inspector receipts separate actual saves from duplicates.
  Re-importing an unchanged version chain reuses its original ancestors;
  historical source IDs and creation timestamps prevent merging distinct
  observations.
- Export/native-settings failures after external persistence starts now report
  an unknown outcome, including lost commit acknowledgements. SQL rollback is
  not presented as proof that a selected file or profile stayed unchanged.
- SQLite keyword indexes now update only when content or tags change. This
  prevents nested content-revision updates from deleting FTS entries twice;
  existing update triggers and derived indexes migrate on the next store open.
- Confirmed inspector creation preserves the verified native session in both
  the record and durable audit, and distinguishes saved records from duplicates.
  Corrections attribute the new observation to the verified current session
  and a distinct inspector source ID without changing the original ownership.
  Explicit cross-session versioning updates the predecessor and keeps stale
  editor protection; session-bound clients still cannot cross that boundary.
- Optional AI explanations consume disclosure consent before sending, reject
  redirects, and release database locks during provider calls. Revocation or
  changed facts discard stale responses; model text has no tool/write authority.
- Telegram activity no longer treats global new memory IDs as this turn's
  writes. Routing, profile-local secrets, exact ownership/session cursors,
  expiry/validity filtering, evidence/ID visibility, and acknowledgement of
  displayed rows prevent cross-chat disclosure and silent backlog loss.
- Telegram cursor locking now works on Windows and POSIX, fails closed, and
  never yields a contextmanager body twice after a delivery/state failure.
- **Query expansion no longer decides what answers a question.** Expanded text
  appends entity names harvested from the graph neighbourhood of a shared
  entity, and those names usually belong to the neighbour memory itself, so
  scoring against them let a memory supply its own evidence: one shared entity
  lifted an unrelated memory from `0.5436` to `0.8024` and made "what is the
  cluster fingerprint?" return a memory about load tests. Expansion now only
  selects candidates; every candidate is scored against the question as asked.
  The reported documentation-URL answer for "where will Luminary go live now?"
  is gone, and `tests/test_query_expansion.py` pins it through public
  `MemoryClient.recall`.
- **Dense similarity decides support, not the loudest signal.** Keyword and
  graph scores saturate (an FTS `bm25` of 2.6 and a graph weight of 8.0 both
  normalise to 1.0), so `max(...)` let one shared word outrank the question.
  They now stand in only for rows without a usable embedding. Combined with the
  scoring change this takes micro recall@10 from `0.70` to `0.85` at
  `wrong_hit_rate` `0.00`, and lifts extended-fixture abstention from `0.33` to
  `1.00`.
- **The support floor is re-measured, not re-tuned.** `0.74` was chosen while
  expansion could raise a score; on the raw-query scale the highest confident
  wrong answer is `0.5991` and the lowest correct answer `0.6439`, so the floor
  is their midpoint, `0.635`. Nothing outside that gap could be correct.
- **Tokenisation no longer swallows sentence-final punctuation.** `_token_set`
  keeps `.` `:` `/` inside a token so identifiers such as `gpt-4o` and URLs
  survive, but the same pattern absorbed the last word of every memory
  (`production.`, `cluster.`), which could never match a query token
  (`production`, `cluster`). Matching bug only; no benchmark metric moves.
- **A weakly-grounded row no longer pads a well-grounded answer.** When a
  candidate covers at least half the question's tokens, rows that cover almost
  none are dropped instead of being returned alongside it.

## [0.3.2] - 2026-10-25

### Added

- Harness-neutral UTF-8 JSON memory bridge with exact user/workspace/agent
  ownership, strict recall, synchronous explicit writes, ID-scoped retraction,
  current activity snapshots, and opt-in user-evidenced automatic curation.
- Packaged native OpenCode V2 2.1.4, pi and omp adapters, installed with
  `luminary-memory hook install`. Native tools plus pi/omp `/luminary` commands
  support terminal interaction and serializable results for compatible clients.
  Existing config and unrelated dependencies are preserved.
- Supported-harness capability/setup guide, generic subprocess contract and
  explicit desktop/web/Telegram interaction limits.
- Luminary-maintained native npm package sources for pi, OpenCode and omp, built
  from the canonical adapters with a locked Node/esbuild workspace. Installable
  tarballs contain compiled ESM and native discovery metadata without bundling
  host frameworks or embedding a maintainer's Python path.
- Plugin build/consumer checks, version-synchronized release artifacts and
  explicitly opt-in npm trusted publishing after the Python release gates.
- Published initial `0.3.1` npm packages for pi, OpenCode and omp with verified
  registry checksums and native installation/loading. Python bridge setup uses
  a pinned public source commit until the next coordinated Python release.
- Submitted OpenCode Ecosystem PR #58823 and pi's release-gated `pi-package`
  discovery metadata. Catalog indexing and upstream approval remain separate
  from successful npm publication.
- Migrated the OpenCode `0.3.2` adapter to the actual V2 CLI/SDK namespace,
  `@opencode/cli` and `@opencode/plugin` 2.1.4: default `Plugin.define`,
  Promise domain APIs, plural `plugins`, native tools/progress/context hooks,
  and successful-execution retention with per-session workspace ownership.
  Real V2 sessions and SQLite verified memory operations, cross-workspace
  isolation, automatic recall, user-grounded curation, rejection of
  assistant-only claims, and removal cleanup. The old V1-only listing patch
  was removed; the legacy Ecosystem PR is not a verified V2 listing.

## [0.3.1] - 2026-10-25

Measurement and recall-calibration release. No public API breaks; the default
embedding model answers more paraphrases without loosening the abstention guard,
and releases are now gated on real-model recall instead of a green unit suite
alone.

### Added

- **Release gate on public strict recall** — `.github/workflows/publish.yml` had
  no real-model job, so a release could ship while strict recall returned a
  confident wrong answer. `scripts/smoke-real-model.py` drives
  `MemoryClient.recall` end to end with the real default model on an isolated
  store and asserts which facts come back, including abstention, scope isolation
  and expiry. `pypi` requires it and fails closed.
- **`--engine real|fake` for gold evaluation** — accuracy runs can use the real
  embedding model while the latency smoke keeps its deterministic engine.
  Reports record engine, model, Python/NumPy/Fastembed versions, the evaluation
  clock, and per-case returned/excluded ids.
- **Recorded baseline** — `benchmarks/baselines/gold-real-v1.json`.
- **Extended gold fixture** — `benchmarks/gold_extended.jsonl` (28 memories, 15
  cases) plus `build_gold_extended.py`. Kept out of CI while it is red; it is the
  instrument for the remaining retrieval defects.
- **Long-run soak harness** — `scripts/soak-test.py` drives ingest, recall and
  lifecycle through hundreds of cycles on one store and fails on a lost control
  fact, a no-answer query that starts answering, or recall p50 growing more than
  3x across the run. A bounded version runs in the normal suite.
- **Validity-window regression tests** — past-`valid_to` and future-`valid_from`
  rows were already excluded in both strict and permissive mode, but nothing
  pinned it. Four tests now do, verified to fail when the comparison is removed.

### Changed

- **Semantic-evidence floor is model-scoped and re-measured** — a single global
  `0.78` cosine constant threw away correct paraphrases whose lexical coverage
  was also low. `config.semantic_support_floor()` now returns a floor measured
  per embedding model, `0.74` for `BAAI/bge-small-en-v1.5`, and keeps the
  conservative `0.78` for any unmeasured model so an unmeasured model can only
  abstain more.

  The value comes from a sweep over two fixtures plus the release gate. It is
  deliberately the lowest floor that stops a grounded but off-topic row from
  being returned: that row's cosine is `0.7098`, which a `0.70` floor admitted.
  On the controlled micro fixture the result is recall@10 `0.70` with
  **`wrong_hit_rate` 0.00** and abstention 1.00; the extended fixture improves
  from 0.25 to 0.08 wrong-hit. Some recall is given up on purpose — for a memory
  layer a wrong answer is worse than an abstention.

### Fixed

- **Gold evaluation is date-invariant** — fixture timestamps are rebased so the
  newest `observed_at` equals run time, preserving relative ages and validity
  windows. The same commit now scores the same on any date.
- **Grounding is no longer reported as relevance** — `evidence_support_precision`
  counted a fully sourced but off-topic row as supported. It is replaced by
  `wrong_hit_rate` / `wrong_hit_rows` / per-case `wrong_hit_ids` for relevance
  and `source_grounded_rate` for stored-source grounding.

### Documented

- **Consolidation converges, it is not idempotent** — clustering is greedy and
  single-pass, so a row similar to several others can be claimed by one cluster
  and never compared against the rest. On a 25-memory store the observed shape is
  `25 → 14 → 13 → 13`; schedule more than one pass after a bulk import.
- **Unbounded ledger growth** — `episodes`, `memory_events` and
  `memory_evidence` are append-only and untouched by `run_lifecycle()`. A direct
  `ingest()` stores a verbatim episode copy of content already in `memories`, so
  a long-lived store holds two copies of every fact with no retention bound.
- **Query expansion can worsen ranking** — keeping the original query tokens does
  not bound the result. Measured on the default model: the correct deploy fact
  ranks `0.6495` against an unrelated docs URL at `0.6255`, but after expansion
  the docs URL rises to `0.8084` and the deploy fact to `0.7074`. Documented as
  an open defect with the measured values.


## [0.3.0] - 2026-08-24

### Summary

Major release. Memory is now scoped, evidenced, and auditable end to end:
strict tenant isolation across every recall path, structured claims with
grounded evidence quotes, a per-turn episode ledger for session continuity,
and an incremental post-turn reconciliation pass. Persistent-context config
keys were removed in favor of core memory and the episode ledger. The Hermes
enricher also switched from urllib to requests so curation calls survive
Cloudflare-protected gateways.

### Fixed

- **Active-task session continuity** — every accepted Hermes turn now enters a
  strictly scoped, non-durable episode ledger before LLM curation. When durable
  recall abstains, recent current-session turns are injected as untrusted
  reference context, and ambiguous follow-ups stay within the active task
  unless the user requests a history-wide operation. No Hermes source patch or
  language-specific classifier is used.
- **Autonomous post-turn reconciliation** — Hermes now runs a serialized,
  provider-owned evidence review after curated automatic retains. It can save a
  grounded new fact or explicitly supersede/retract a scoped claim without
  language-specific heuristics, a second memory authority, or a Hermes source
  patch. Malformed/failed reviews fail closed and leave the writer alive.
- **Language-neutral graph entities** — graph extraction no longer uses an
  English stopword list or ASCII-only tokenization; Unicode tokens are retained
  through a structural filter so retrieval does not privilege one language.
- **Atomic cross-process exact deduplication** — SQLite and pgvector now
  enforce a scoped unique active-memory invariant, repair legacy duplicates
  during schema initialization, and return the winning row without creating
  duplicate episode/evidence/graph lineage.
- **Rule-replacement source lineage** — every in-place replacement now records
  a distinct raw episode and claim version, retiring the old structured claims
  as `superseded` instead of leaving the source ledger stale.
- **Evidence fail-closed in every recall mode** — `evidence_required` now
  filters permissive recall and importance/temporal fallbacks too; fabricated
  quotes and source labels cannot become answer support.
- **Scoped JSONL transparency events** — Hermes logs per-home `trace_id`,
  operation, scope, status/reason, result counts, confidence, and latency while
  omitting prompt/memory content and credentials.
- **PostgreSQL import/transaction polish** — missing export timestamps receive
  UTC defaults, inactive history does not block an active restore, scoped
  imports do not dedup against global compatibility rows, and unique-conflict
  recovery closes the lookup transaction for long-lived writers.
- **Deep long-term correctness audit** — scoped clients no longer mutate
  compatibility-visible global rows during recall, lifecycle, or LLM
  maintenance; malformed update state is normalized and content hashes are
  repaired before future deduplication.
- **Atomic claim ledger writes** — a failed `claim_evidence` insert rolls back
  its parent claim, while independent claims continue to be recorded when one
  malformed/external claim fails.
- **Truthful Telegram activity delivery** — the hook requires Telegram's
  `{"ok": true}` envelope, retries malformed/API/network failures, excludes
  soft-deleted rows from counts and content, and acknowledges inactive-only
  backlog rows without emitting a misleading message; HTTP error logging does
  not stringify token-bearing request URLs.
- **CI coverage of the actual integration surface** — `develop` pushes now
  trigger CI and Ruff checks include the Telegram hook.
- **Hermes activation boundary** — the installer and standalone activation
  helper update only the documented top-level `memory` block, preserve
  unrelated YAML and existing profiles, use the selected Hermes interpreter,
  and fail visibly when the public provider capability is unavailable.
- **Authority repair utility** — added a dry-run-first SQLite migration helper
  that identifies imported authority snapshots and structurally uncurated
  Hermes rows, creates a consistent backup before `--apply`, archives instead
  of deleting, and records an audit event.
- **Documentation contract sync** — tracked guides and the static website now
  describe the three context surfaces, exact tool schemas, stable core ordering,
  provider/runtime boundary, hook cursor resolution, and the current `505`
  regression baseline.

### Removed

- **Destructive-imperative recall suppression** was removed in `f303511`.
  The old Hermes query-word heuristic introduced in 0.2.18 did not remain
  active in 0.3.0. This entry corrects the missing removal history; it does
  not claim an unrecorded rationale or restore that heuristic.

### Tests & documentation

- Added scope, lifecycle, hash-repair, claim-rollback, inactive-hook, and
  malformed-Telegram-response invariants to the long-term regression suite.
- Current verification: `505 passed, 3 skipped`, `83%` full-source coverage
  (`4,866` statements, `837` missed), and clean Ruff. The controlled gold
  fixture remains a regression signal, not a matched Mem0/Hindsight accuracy
  claim.

## [0.2.18] - 2026-08-20

### Changed

- **Importance is now retrieval-only.** The importance-based persistent-context
  family (`context_top_n`, `context_budget`, `context_min_importance`) was
  **removed**. Importance now scores query relevance and drives pruning only; it
  no longer pins memory into the system prompt as rules that could override a
  live user instruction.
- **Core = DB-backed `MEMORY.md`.** Rules tagged `core` remain auto-loaded every
  session (the durable-rules channel the user chooses), injected with an
  explicit subordinate label so a live instruction always wins.
- **Docs & skill** synced to the new importance model; skill version bumped to
  `2.1.0`.
- **Accuracy-first provider path** — Hermes and the CLI now force strict
  recall, evidence-required results, and non-destructive rule handling. Scope,
  validity, status, confidence, content hashes, evidence quotes, claim
  history, and append-only audit events are preserved through ingest/recall.

### Added

- **Hermes recall noise filter** — shell/terminal artifacts (`&&`, `===`,
  `echo `, etc.) and near-empty content were dropped by the provider formatter.
  This was not yet filtering on the shared API/CLI retrieval path.
- **Destructive-imperative suppression (historical)** — Hermes suppressed
  recall for destructive instructions (`hapus`, `delete`, `remove`, `stop`,
  `disable`, ...). This query-word heuristic was removed in 0.3.0; see Removed
  above. It is not the current recall policy.
- **Scoped claim/evidence schema** — ownership fields, episodes, claims,
  claim evidence, memory evidence, conflict/supersession status, and
  `needs_reindex` repair state are migrated idempotently for existing SQLite
  stores and represented in pgvector.
- **Independent gold regression arm** — the benchmark now reports abstention,
  unsupported-answer, evidence-support, and cross-scope metrics from a fixed
  fixture instead of presenting circular synthetic labels as accuracy proof.

### Removed

- `context_top_n`, `context_budget`, `context_min_importance` from provider
  `_DEFAULTS`, dashboard schema, and `Settings`. Recalled context is capped by
  `token_budget` (`2048`) / `recall_limit` (`10`); core by `core_top_n` (`12`) /
  `core_budget` (`8000`).

## [0.2.17] - 2026-08-19

### Fixed

- **OpenAI-compatible gateway envelope unwrapping** — gateways and reverse
  proxies (such as the Cline Pass Gateway `api.cline.bot` or certain API
  aggregators) wrap standard ChatCompletion response bodies inside a top-level
  `{"data": {"choices": [...]}}` envelope. `_call_llm()` now automatically
  unwraps the `data` dictionary if present, preventing empty strings from
  causing silent memory curation drops (`retain skipped (LLM: no curated summary)`).
  Fully backward-compatible with standard OpenAI endpoints.

### Enhanced

- **Telegram activity hook robustness (`luminary-activity`)**:
  - **Special character escaping** — memory content with unescaped Markdown
    special characters (`_`, `*`, `` ` ``, `[`, `]`) is now automatically escaped,
    preventing HTTP 400 Bad Request parsing rejections from Telegram Bot API.
  - **Visual pin indicator** — durable rules (`importance >= 0.85` or tagged
    `core`/`rule`) are now rendered with a `📌` icon for immediate visual clarity,
    distinguishing rules from regular factual notes (`•`).
  - **Batch overflow counter** — turns with $> 3$ memories display the top 3 items
    and a summary counter `... (+N more)`, tracking all processed IDs cleanly.
  - **Self-recovery `.env` fallback & topic thread routing** — parses `~/.hermes/.env`
    automatically if subprocess environment variables are missing, and routes to
    `TELEGRAM_HOME_CHANNEL_THREAD_ID` forum topics.
- **LLM enricher transient error retry** — 1x defensive retry on transient network
  glitches with exponential backoff. When provider curation is enabled but no
  durable summary is produced, Hermes drops the turn instead of storing a raw
  transcript as a false fact.

### Tests

- Added regression tests `test_unwrap_data_envelope` and `test_unwrap_data_envelope_plain_shape`.
- Added retry resilience test `test_call_llm_retries_on_transient_error`.
- Added hook test cases for Markdown character escaping, visual pin icons, and batch overflow.


## [0.2.16] - 2026-08-19

### Added

- **Complete dashboard config coverage** — 7 provider-config keys that were
  active at runtime but invisible in the dashboard (`context_top_n`,
  `context_budget`, `context_min_importance`, `core_tag`, `core_top_n`,
  `core_budget`, `extract_on_session_end`) are now exposed in `CONFIG_SCHEMA`
  and editable via `Settings → Memory` in the Hermes dashboard.
- **`importance_recall_boost` in provider config** — previously env-var-only
  (`LUMINARY_IMPORTANCE_RECALL_BOOST`), now also available as a `config.json`
  key and dashboard field. Dashboard value overrides the env-var default.
  Controls the ranking multiplier for high-importance (≥ 0.8) memories in recall.

### Docs

- **`docs/config-reference.md`** (new) — single authoritative reference for
  every config input: all 37 `Settings` env vars (library-level) + all
  `_DEFAULTS` provider keys, with defaults, allowed values, and meaning.
- `docs/index.md` — link to config-reference.
- `docs/hermes-integration.md` — link to config-reference; `importance_recall_boost`
  now correctly documented as both a provider config key and env var.

## [0.2.15] - 2026-08-18

### Added

- **Adaptive importance on recall** — memories that keep getting recalled are
  re-estimated immediately after the access bump (same `estimate_importance`
  as the lifecycle), so frequently-used memories climb toward the top of the
  next turn's persistent-context block. Pinned rules (≥ 0.9) are never
  downgraded. Enabled via the existing `LUMINARY_IMPORTANCE_AUTO`.
- **Rule-aware query expansion** — when the knowledge graph yields no entity
  to expand a short query, up to two keywords from a durable rule whose topic
  overlaps the query are appended before embedding. The original query tokens
  stay, so recall quality can never regress.

### Fixed

- **Content-level anti-duplication** — a memory whose text is already in the
  core block was still re-injected by persistent context or recall when it had
  a different id (e.g. the same rule stored both as `core` and as a plain
  high-importance memory). Dedup now tracks content hashes alongside ids, so
  identical text appears **exactly once** per turn across core/persistent/
  recall.

### Tests

- Core memory integrity: core sourced only from the DB `core` tag (never from
  recall/injected ids), high-importance non-core memory never leaks into the
  core block, content independent of `_injected_ids`.
- Anti-dup 3-way (core/persistent/recall) appears-once invariant.
- Adaptive importance: recalled memory outranks idle memory; pinned rule never
  drops below 0.9.
- Query expansion: rule keyword appended on topic overlap; unrelated query
  unchanged.

### Docs

- `docs/hermes-integration.md` — core memory sourcing + content-level dedup.
- `docs/recall.md` — rule-aware query expansion.
- `docs/lifecycle.md` — adaptive importance on recall.

## [0.2.14] - 2026-08-18

### Fixed

- **FTS5 index rebuild on schema upgrade** — a database created before the
  FTS5 virtual table existed left every pre-existing memory keyword-invisible
  (keyword recall returned zero hits even though the store was full). `init_schema`
  now detects the upgrade and runs a one-time FTS `rebuild`.

### Changed

- `by_tags` uses the top-level `json` import instead of a redundant local one.

### Removed

- Dead `_FTS5_SPECIAL` constant (unused; `_sanitize_fts_query` relies on a regex).

### Tests

- Extended backend coverage (real `SQLiteBackend`, no stubs): FTS injection
  sanitization, FTS sync through update/delete, keyword OR-join multi-term,
  `vector_search` ordering/limits/degenerate-query, `by_tags` multi/corrupt,
  `temporal_scan`, `scan_embeddings` vs matrix consistency, `recent`
  pagination edges, embedding float32 round-trip, and a 4-thread
  concurrent recall+ingest test.
- Schema: FTS rebuild on upgrade + idempotent reopen tests.

### Docs

- `docs/backends.md` — SQLite section now documents FTS5 external-content
  triggers + rebuild migration, thread-local connections, lean scans, and the
  WAL status.

## [0.2.13] - 2026-08-18

### Added

- **Core memory (DB-backed)** — memories tagged `core` are auto-loaded into the system prompt every session, before persistent context and recall. The luminary equivalent of Hermes' native `MEMORY.md`, stored in the database: durable rules are present from the very first prompt with no query match needed.
  - Configurable via `LUMINARY_CORE_TAG` (default `core`), `LUMINARY_CORE_TOP_N` (12), `LUMINARY_CORE_BUDGET` (8000 chars).
  - New tools: `luminary_core_add` (pin a rule, importance ≥ 0.9), `luminary_core_remove` (unpin, keeps the memory), `luminary_core_list`.
  - Deduplicated against persistent context and recall (a core memory never appears twice).
- **English default rule keywords** — `LUMINARY_RULE_KEYWORDS` now defaults to English instruction words (`NEVER,ALWAYS,MUST,REQUIRED,MANDATORY,FORBIDDEN,DO NOT,...`) instead of Indonesian, since this is a global open-source repo. Fully configurable per deployment language.

### Fixed

- **`prefetch()` now includes the core-memory block** — previously core rules only reached the system prompt; mid-session turns got core rules only via system prompt. Now merged into every prefetch like persistent context.
- **Anti-duplication across core / persistent / recall** — persistent context no longer overwrites injected ids and now skips memories already in the core block.
- **Keyword recall OR join** — multi-term queries ("use tables in reports") returned 0 hits with FTS5 default AND; terms now join with OR and bm25 ranking lifts the best matches.

## [0.2.12] - 2026-08-18

### Added

- **`max_memories` store cap now actually enforced** — `run_lifecycle()` passes
  the cap to prune; previously the documented cap was never wired into the
  lifecycle, so oversized stores never shrank. Configurable via
  `LUMINARY_MAX_MEMORIES` / `Settings.max_memories` / provider config.
- **`context_*` persistent-context knobs as real env vars** —
  `LUMINARY_CONTEXT_TOP_N`, `LUMINARY_CONTEXT_BUDGET`,
  `LUMINARY_CONTEXT_MIN_IMPORTANCE` now exist on `Settings` (previously only
  provider config.json, which contradicted docs claiming env vars).
- **Vectorized rule auto-replace** — the anti-contradiction scan now uses a single numpy matmul over stored embeddings (`scan_embeddings_matrix`), ~40× faster than the per-memory Python cosine loop on a 5k store, with identical results.
- **Lean persistent-context scan** — the per-turn top-N-by-importance build (`top_by_importance`) reads only `id/content/importance/access_count` columns, never embedding blobs: ~100 ms → ~5 ms on a 5k store.
- **Batched access bookkeeping** — recalled memories are marked accessed in one `UPDATE ... WHERE id IN (...)` (`touch_memories`) instead of one write per result row.
- **Batched lifecycle passes** — prune uses `delete_many`, importance re-estimation uses `update_importances`; one statement per pass instead of one write per memory.
- **Batched temporal fetch** — temporal recall fetches top ids with one `SELECT ... WHERE id IN (...)` (`get_many`) instead of N per-id queries: ~30-67 ms → ~16-19 ms on 5k.

### Fixed

- **`max_memories` was documented but never enforced** by the lifecycle — now wired end-to-end (Settings → `run_lifecycle` → `prune(max_count)`).
- **Docs env-var drift** — `LUMINARY_CONTEXT_*` and `LUMINARY_MAX_MEMORIES` are now real env vars; docs and benchmark numbers (77 ms @ 5k, 9 ms @ 1k) match measured results.

## [0.2.11] - 2026-08-18

### Added

- **Persistent context injection** — the system prompt injects top-N memories by importance (configurable `context_top_n` / `context_budget` / `context_min_importance`), so durable rules are always visible regardless of query.
- **Rule pinning** — memories at importance ≥ 0.9 are pinned: they survive lifecycle prune and consolidation (never deleted as duplicates or pruned by the max-count cap).
- **Rule auto-replace (anti-contradiction)** — ingesting a rule semantically similar to an existing one (cosine ≥ `rule_auto_replace_threshold`, default 0.85) replaces it in place instead of stacking conflicting rows.
- **Per-turn persistent context** — the persistent-context build runs on every prefetch (not just session-start system prompt), so memories ingested mid-session reach the model; merged with query recall under anti-duplication.
- **Recall hook notification** — Telegram hook (`luminary-activity`) surfaces stored/recalled memories to the chat.

### Fixed

- **Prefetch recall cross-thread crash** — SQLite thread-local connections; background recall no longer crashes with `ProgrammingError`, so recall actually triggers.
- **`max_tokens` sent in enricher LLM call** — Command Code returned empty content without it (issue #8); configurable via `LUMINARY_LLM_MAX_TOKENS`.
- **Raw transcripts pinned as rules** — rule keywords are now checked only against the LLM-curated summary, never the raw turn text; a transcript that merely mentions a keyword is no longer flagged importance 0.9.
- **Raw-transcript store pollution** — with `ingest_llm` on, turns whose curation yields no summary are dropped instead of stored verbatim.
- **Dashboard config save** — `save_config` accepts the `hermes_home` argument (dashboard contract).

## [0.2.10] - 2026-08-18

### Added

- **Smarter recall** — weighted RRF fusion (semantic 0.4, keyword 0.3, graph 0.2, temporal 0.1) so high-signal strategies dominate; query expansion appends co-occurring graph entities to short queries before embedding.
- **`max_memories` store cap** — hard limit on store size (default 1000); oldest/lowest-importance memories pruned when exceeded. Configurable via dashboard (21 settings).

### Fixed

- **Memory store overflow** — the LLM curation prompt is now selective (no duplicates, one fact per entry, skip meta-talk), so work-log turns no longer bloat the store (139 → 46 memories after cleanup).
- **`import_memories` dedup guard** — bulk imports (e.g. MEMORY.md/USER.md merges) skip content that already exists, reporting `skipped_duplicates`.
- **SQLite cross-thread close crash** — `close()` no longer raises when the connection is owned by another thread (provider writer-thread shutdown).

### Website

- Redesigned benchmarks (line table in panel), architecture (turn-loop flow), use cases (narrative list) — moonlit editorial preserved, contrast fixed (text-faint 3.9:1 → 7:1), zero em-dashes.

## [0.2.9] - 2026-08-18

### Added

- **pgvector integration tests in CI** — real Postgres service (HNSW index, JSONB round-trips, update, by_tags, delete) — contribution from @qtjg (PR #2).
- **`add_many` rollback fix** — pgvector batch insert now rolls back and re-raises on failure (mirrors the SQLite backend). Contribution from @qtjg (PR #2).
- **Three new CI workflows:**
  - **Triage** — auto-labels issues/PRs, welcomes first-time contributors.
  - **Stale** — auto-closes inactive issues/PRs (exempts `help wanted` / `good first issue`).
  - **Contributor check** — soft account + language triage hint for maintainers on every PR.
- **Branch protection on `main`** — required status checks + PR review; `develop` is the integration branch.
- **`CONTRIBUTING.md`** — AI assistance notice, branch model, automated checks section, updated pgvector instructions.

## [0.2.8] - 2026-08-18

### Fixed

- **Dashboard save bug** — `consolidate_semantic` and `importance_auto` were missing from `_DEFAULTS`, so the Hermes dashboard rendered them but silently dropped the values on save. Now persisted correctly.

### Docs

- `docs/hermes-integration.md` — config table now covers all **20 provider settings** (added `retain_user_prefix`, `retain_assistant_prefix`, `consolidate_semantic`, `importance_auto`).

### Website

- New use-case card **"A Graph You Can See"** (showcases `luminary-memory graph`).
- New FAQ: **"Can I see how my memories connect?"**.

## [0.2.7] - 2026-08-18

### Added

- **`MemoryClient.graph()`** — returns the knowledge graph as `{entities: [{name, degree, memories}], relations: [{source, target, weight}]}`. Empty-store and non-SQLite safe.
- **`luminary-memory graph` CLI** — top entities as a table (degree + memory count), `--relations` for edges, `--json` for raw output, `--limit`.
- **`luminary-memory version`** — prints installed version + Python runtime.

### Changed

- Roadmap v0.3.0: graph visualization (CLI phase) ticked.

All notable changes to this project are documented in this file. The format follows [Keep a Changelog](https://keepachangelog.com/), and the project adheres to [Semantic Versioning](https://semver.org/).

## [0.2.6] - 2026-08-18

### Polish & hardening

- **Lifecycle logging** — `cleanup`, `consolidate` (mode + merged count), `prune`, and `run_lifecycle` (result + duration) now log their activity; `estimate_importance` logs via the runner.
- **SQLite batch errors logged** — `add_many` failures log the exception before rollback/re-raise (was silent).
- **CLI recall JSON richer** — each memory now includes `source`, `created_at`, and `importance`.
- **Env var warnings** — invalid `LUMINARY_*` int/float values warn instead of silently falling back.
- **Dashboard schema 20 fields** — `consolidate_semantic` (Semantic consolidation) and `importance_auto` (Auto importance estimation) added to the Hermes provider config.
- **`recall(limit=0)` truly unlimited** — passes `None` to backends instead of a 10k magic cap.
- **Dedup capped window** — `dedup_jaccard(max_pairs=500)` keeps recall O(n·k) instead of O(n²) on large result sets.
- **`import_memories` error logging** — failures log the path before re-raise.
- **pgvector JSON columns safe** — `metadata`/`tags` parse via a `_json_load` helper (corrupt data falls back instead of crashing); HNSW index failure now logged.
- **Prefetch thread join** — `queue_prefetch` joins any in-flight worker before spawning a new one (no thread leak / stale-cache overwrite).
- **Degenerate embedding guard** — semantic consolidation falls back to Jaccard when embeddings are all-equal (no false merges of unrelated memories).
- **`CONTRIBUTING.md`** — new Testing section (Postgres/pgvector setup, coverage ≥ 90%) pointing at [issue #1](https://github.com/alertxsto/luminary-memory/issues/1) (add Postgres to CI).

## [0.2.5] - 2026-08-18

### Added

- **Semantic consolidation** — `consolidate(semantic=True)` merges memories by embedding-cosine similarity (default `LUMINARY_CONSOLIDATE_SEMANTIC=true`), catching paraphrases that token-overlap misses; falls back to Jaccard when embeddings are missing. CLI: `luminary-memory lifecycle --semantic/--no-semantic`.
- **Auto importance estimation** — `lifecycle/importance.py:estimate_importance()` scores each memory from access (`log1p`), recency (24h decay), and graph centrality; applied on ingest and re-estimated before every prune (`LUMINARY_IMPORTANCE_AUTO=true`). Pruning and the health score's importance dimension now use live values.

### Changed

- `run_lifecycle()` now also re-estimates importances (returns `reestimated` count).

## [0.2.4] - 2026-08-18

### Added

- **`MemoryClient.health_score()`** — store health report (0-100) across five dimensions: duplicate rate, staleness, importance, graph density, and size — plus actionable recommendations. Empty store scores 100.
- **`luminary-memory health` CLI** — human-readable bar + `--json` output.
- **Test coverage raised 82% → 90%** (roadmap DoD): config_schema standalone shim, enricher `_call_llm`/`review_memories` paths, maintenance CRUD edges, provider lifecycle/maintenance/shutdown, CLI whitelist/limit errors, recall strategy failure fallbacks.

### Fixed

- **`run_maintenance` bad-response detection** — `data.get("actions") or []` masked non-list responses as "no actions"; now correctly reports `{"error": "bad LLM response"}`.

## [0.2.3] - 2026-08-18

### Added

- **Hermes dashboard config schema** — exposes 18 luminary settings (mode, backend, recall limit, token budget, auto-recall/retain, **LLM memory curation**, **auto-maintain**, LLM endpoint, indicators) in the Hermes dashboard Provider panel. `auto_maintain` added; `ingest_llm` label corrected to "LLM memory curation".

### Changed

- **Balanced LLM curation** — the enricher now rejects work/task logs and meta-talk about the memory system itself, while still keeping durable facts (not over-strict). Verified: work logs → `worth_saving: false`; facts → stored.

## [0.2.2] - 2026-08-18

### Added

- **LLM memory curation** — with `ingest_llm: true`, the provider's enricher evaluates every retained turn:
  - `worth_saving` — chit-chat, greetings, and trivial turns are **dropped** instead of polluting the store.
  - `summary` — kept turns are stored as concise factual summaries (e.g. `"Deploy target is the staging cluster."`) instead of raw `User: ... / Assistant: ...` transcripts.
  - `entities` / `tags` — attached for richer recall.
- **LLM store maintenance** — `MemoryClient.run_maintenance()` + provider `auto_maintain` (session-end): the LLM reviews the store and **deletes obsolete/contradicted/duplicate facts**, **updates changed ones**, and **keeps** current ones (verified: stale deploy target auto-removed).
- **Transparency log** — provider writes `$HERMES_HOME/luminary/luminary.log` recording initialize/recall/retain/maintenance/errors.
- **`OpenAICompatibleEnricher` User-Agent header** — required by some OpenAI-compatible gateways (e.g. Command Code 403s without it).

### Fixed

- **Shutdown SQLite thread-affinity crash** — the writer thread now closes its own client (closing from the main thread raised `sqlite3.ProgrammingError`).
- **Hermes installer** — `hermes/install.sh` gains `--llm` (enables memory curation), handles a missing `config.yaml`, and no longer warns about the missing `[hermes]` extra (now declared).

## [0.2.1] - 2026-08-18

### Added

- **Hermes Memory Provider** — `LuminaryMemoryProvider` plugging into Hermes via the `hermes_agent.memory_providers` entry-point group; registered as a standalone package.
  - **Auto-recall every turn** — warm background prefetch (`queue_prefetch` → cached `prefetch`) or synchronous recall (`recall_sync`), formatted as a deterministic context block.
  - **Auto-save every session** — buffered `sync_turn` on a single writer thread, batched by `retain_every_n_turns`, with session/parent/platform/agent lineage tags.
  - **Session-boundary handling** — `on_session_end` flush + `on_session_switch` rebind with reset guard.
  - **Explicit tools** — `luminary_recall`, `luminary_ingest`, `luminary_list` (OpenAI-format schemas, JSON dispatch, local error helper).
  - **Deterministic indicator** — `RecallStatus("Luminary", count, 🌙)` surfaced via `recall_status()`.
  - **Config layer** — `$HERMES_HOME/luminary/config.json` (0600, atomic write), `get_config_schema()`, dashboard `config_schema.py` (pure data).
  - **Lifecycle hooks** — `is_available`, `initialize`, `shutdown`, `system_prompt_block`, `on_memory_write`, `on_delegation`, `on_pre_compress`, `backup_paths`.
  - **Packaging** — entry point + `plugin.yaml` directory-install fallback.
  - **Test harness** — `tests/hermes_stubs/agent/memory_provider.py` ABC stub injected via `tests/conftest.py` so tests run without a hermes-agent install.
- **`MemoryClient.ingest(metadata=...)`** — optional metadata dict merged into stored memory metadata (backward compatible).

### Performance (identical results, no approximation)

- **Vectorized cosine similarity** — per-row numpy loop → single matmul; recall @ 5k memories **3,400 ms → 832 ms (4.1×)**.
- **SQL graph aggregation** — 210k relation rows → `SUM/COUNT ... GROUP BY` in the database.
- **`temporal_scan()`** — temporal recall fetches only `(id, created_at, access_count)`; **486 ms → 62 ms (7.8×)**.
- **Relation cap (8/memory) + indexes** — dense graph (280k rows) → sparse (80k); store 3.5× smaller; ingest 1.6× faster.

### Fixed

- `config_schema.py` import fallback — module now imports standalone (no hermes runtime) so CI is green on 3.11/3.12.
- Publish workflow — skill zip moved out of `dist/` (invalid distribution); dropped `generate_release_notes` (permission).

## [0.2.0] - 2026-08-18

### Added

- **Query planner** — skips graph/temporal strategies when not needed (conservative v1; semantic + keyword never skipped).
- **Batch ingest** — `ingest_batch()` with single `embed_batch` call and per-item whitelist/enrichment.
- **Export / import** — versioned JSON backup/restore (`export`, `import_memories`, `--include-embeddings`).
- **LLM enricher (provider-agnostic)** — `OpenAICompatibleEnricher` over any OpenAI-compatible endpoint; stdlib-only, passthrough on failure.
- **Result snippets** — matched-fragment highlights attached to recall results.
- **Tag-scoped recall** — `recall(query, tags=[...])`.
- **HNSW index** for pgvector (`pg_hnsw_*` settings, idempotent `build_index()`).
- **Benchmark suite** — `benchmarks/` (latency p50/p95 per strategy + recall@k/MRR, deterministic).
- **CLI JSON output** for `search` and `list` (parity with `recall --json`).
- **`--limit 0` semantics** — unlimited; negative values raise.
- **`updated_at` auto-bump** in `update()`.
- **API docs** generated from docstrings (pdoc → `docs/api/`).
- **GitHub Pages workflow** (`pages.yml` → `/website`).
- **PyPI auto-publish workflow** (`publish.yml`, trusted publishing/OIDC, tag `v*`) + Hermes skill zip release asset.

### Fixed

- Ruff lint: unused-variable in HNSW tests, missing `noqa` on intentional defensive excepts (CI now green).

## [0.1.1] - 2026-08-17

### Fixed

- `MemoryClient.ingest` crashed when `ingest_llm=True` (enricher could be `None`). Now always falls back to a no-op enricher.
- `_parse_dt` crashed on corrupt/non-ISO timestamps in lifecycle and temporal recall. Now falls back safely.
- FTS5 keyword search accepted raw query syntax (`*`, `NEAR`, `OR`, quotes) which could alter query semantics or raise. Queries are now sanitized to plain terms.
- `list()` loaded and sorted all memories in memory; now uses SQL-level pagination (`recent()`).
- CLI commands could print raw tracebacks on backend errors; now caught with a clean error message. `--limit` values are clamped to `>= 1`.
- `WhitelistFilter` crashed on an invalid regex pattern; invalid patterns are now skipped.
- pgvector integration smoke test was a no-op; now a real add/get/search/delete round-trip.

### Added

- Test coverage for pgvector backend raised from 51% to 82% (get/update/delete/count/row parsing).

## [0.1.0] - 2026-08-17

### Added

- SQLite backend with FTS5 keyword search and in-process vector search.
- Optional pgvector backend (HNSW-ready).
- Four-strategy recall: semantic, keyword, temporal, graph.
- Reciprocal Rank Fusion (RRF) + Jaccard dedup + token budget.
- Ingest pipeline with whitelist filter and optional LLM enrichment.
- Lifecycle: TTL cleanup, near-duplicate consolidation, low-value pruning.
- Python API (`MemoryClient`) and CLI (`luminary-memory`).
- Environment-variable configuration (`LUMINARY_*`).
