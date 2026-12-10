# Luminary for Hermes Agent

Unlimited long-term memory for Hermes. This provider replaces the built-in
`MEMORY.md` / `USER.md` with a searchable store on your machine. Hermes recalls only what each turn needs instead of
loading one growing file into every prompt.

- **Auto-recall** before every turn, with zero LLM tokens spent on retrieval.
- **Auto-retain** of completed turns, curated so chit-chat is dropped.
- **Core memory**: pin the rules that must always apply; they load every session.
- **Tools** the model can call: `luminary_recall`, `luminary_ingest`,
  `luminary_list`, `luminary_core_add`, `luminary_core_remove`, `luminary_core_list`.
- **Dashboard** for settings and inspecting memories. Install it separately with
  `luminary-memory hook install-hermes-ui --home ~/.hermes`; see the
  [integration guide](../docs/hermes-integration.md#native-inspector-independent-backend-and-ui).
- **Transparency log** of what the provider did, without memory content.

## Install

```sh
hermes plugins install luminary --yes-deps --enable
hermes memory setup luminary
```

The first command installs the plugin and lets Hermes install the Python bridge
it depends on into Hermes's own environment. The second selects Luminary and
turns off Hermes's native memory, so one store stays authoritative. Both run
without prompts. Restart Hermes (or your gateway) afterwards.

Requires a Hermes that exposes the public `MemoryProvider` contract. Luminary
checks capabilities, never a Hermes version number, and stops with a clear error
if the contract is missing rather than running two memory systems.

Check it with `hermes memory status`. Disable it with `hermes memory off`; your
stored Luminary memories stay on disk.

### From a checkout (adds the Telegram hook and the skill)

```sh
git clone https://github.com/alertxsto/luminary-memory.git
cd luminary-memory
bash hermes/install.sh                 # provider + activity hook + skill
bash hermes/install.sh --no-hook --no-skill   # provider only
bash hermes/install.sh --hook          # hook only
bash hermes/install.sh --skill         # skill only
bash hermes/install.sh --llm           # also create an LLM-curation config
```

The script finds the interpreter Hermes actually runs (set `HERMES_PYTHON` if it
uses a dedicated one), installs the bridge into it, checks the provider
capabilities, backs up `config.yaml`, and activates Luminary.

## Where things live

| What | Where |
|---|---|
| Memory database | `~/.hermes/luminary/memory.db` (or your PostgreSQL DSN) |
| Settings | `~/.hermes/luminary/config.json`, and the dashboard |
| Transparency log | `~/.hermes/luminary/luminary.log` |
| Secrets | Hermes's secret scope: `LUMINARY_LLM_API_KEY`, `LUMINARY_PG_DSN` |

`HERMES_HOME` is respected, so each profile gets its own store.

## What reaches the prompt

Three separate surfaces, so they never compete:

1. **Core rows**, loaded every session (the database-backed `MEMORY.md`).
2. **Recall** for the current message: relevant, evidence-aware memories only.
   It can abstain instead of injecting a weak match.
3. **Session continuity**, a small untrusted block of recent turns from the
   exact active session, used only when durable recall finds nothing. It is
   never saved as durable memory and never searches other sessions.

Core and recall are de-duplicated against each other, so a fact stored both ways
appears once.

## Optional: LLM curation

By default, automatic turn transcripts are **not** promoted to durable memory;
explicit ingest and core writes always work. To also remember things
automatically, turn curation on:

```sh
hermes luminary-inspector configure --set ingest_llm=true
```

That is all. With no endpoint configured, curation runs on **your Hermes model**
through Hermes's own plugin LLM facade, so there is no base URL, model id or key
to enter and Luminary never sees your credentials.

> **Privacy and cost.** Turn text is sent to whichever provider your Hermes model
> uses, and each retained turn adds about two model calls against your quota.
> It is off until you enable it.

To use a different, cheaper model instead, set an OpenAI-compatible endpoint in
`~/.hermes/luminary/config.json` (a non-empty `llm_base_url` always wins):

```json
{
  "ingest_llm": true,
  "llm_base_url": "https://your-endpoint.example/v1",
  "llm_model": "your-model"
}
```

and put the key in Hermes's secrets as `LUMINARY_LLM_API_KEY`.

With it on, each retained turn gets one curation call and one bounded
reconciliation call (temperature 0, strict JSON):

- **Chit-chat is dropped**; kept turns are stored as short facts such as
  "Deploy target is the staging cluster", not raw transcripts.
- **Updates are evidence-gated.** The reviewer may capture, supersede or retract
  only by citing a candidate ID and an exact quote from the turn. Similarity
  alone never overwrites a claim.
- **Failure is safe.** If curation fails or yields nothing durable, the turn is
  dropped, not stored raw, and the writer never blocks the agent.

Add `"auto_maintain": true` to also review the store at each session end: keep
current facts, update changed ones, and delete stale, contradicted or duplicate
memories. Results are logged as `maintenance.completed` events.

Hermes runs Luminary in strict recall/evidence mode and disables destructive
replacement; conflicting claims stay visible until explicitly superseded.

## Activity hook (optional)

`luminary-activity` posts a one-line `🌙 Luminary — N memories stored` to Telegram
after committed writes. It needs `TELEGRAM_BOT_TOKEN` plus a chat in
`LUMINARY_HOOK_CHAT_ID` or `TELEGRAM_HOME_CHANNEL`, and it sends the new memory
text to Telegram. See [its README](hooks/luminary-activity/README.md).

## Troubleshooting

```sh
tail -f ~/.hermes/luminary/luminary.log | jq
```

Each event has a `trace_id`, operation, status or reason, counts, confidence and
latency. Prompt text, memory content and tokens are never logged.

If Luminary is not discovered, use Hermes's provider-availability diagnostic. Do
not re-enable native memory as a fallback, and do not copy Luminary into Hermes's
source tree.

After a Hermes upgrade, confirm `memory.provider: luminary` and the two native
switches are still set in `config.yaml`, then restart.

## Manual setup

```sh
pip install luminary-memory
```

```yaml
# config.yaml
memory:
  provider: luminary
  memory_enabled: false
  user_profile_enabled: false
```

Install into the same environment Hermes runs in. Hermes's native files stay on
disk but are disabled by those switches; they are not merged into Luminary.

## Repair an older store

If an older store holds imported authority snapshots or uncurated transcripts,
inspect before relying on automatic writes:

```sh
python scripts/repair_memory_authority.py --db-path ~/.hermes/luminary/memory.db
python scripts/repair_memory_authority.py --db-path ~/.hermes/luminary/memory.db --apply
```

The first command is a read-only dry run. `--apply` takes a SQLite backup,
archives the matching rows and appends audit events. It deletes nothing.

## More

[Hermes integration guide](../docs/hermes-integration.md) ·
[Configuration reference](../docs/config-reference.md) ·
[Main README](../README.md)
