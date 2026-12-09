# Luminary Activity Hook

Posts a one-line status to Telegram whenever Luminary stores new memories, so you
can see what the memory layer accepted without opening anything.

```
🌙 Luminary — 3 memories stored
  • Deploy target is staging
```

This is optional and Telegram-only. It reports persisted writes, not recall hits.

## Install

The quickest way is the Hermes installer from a checkout:

```bash
bash hermes/install.sh --hook
```

Or by hand:

```bash
mkdir -p ~/.hermes/hooks/luminary-activity
cp hermes/hooks/luminary-activity/handler.py ~/.hermes/hooks/luminary-activity/
cp hermes/hooks/luminary-activity/HOOK.yaml ~/.hermes/hooks/luminary-activity/
```

Then set, in `~/.hermes/.env`:

| Variable | Purpose |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot that posts the message (usually already set) |
| `LUMINARY_HOOK_CHAT_ID` | Chat to post to; falls back to `TELEGRAM_HOME_CHANNEL` |
| `LUMINARY_HOOK_THREAD_ID` | Optional topic/thread; falls back to `TELEGRAM_HOME_CHANNEL_THREAD_ID` |

Restart your Hermes gateway to load it.

## Privacy

The message includes the text of the new memories, which is sent to Telegram.
Leave the hook uninstalled if that is not acceptable.

## How it behaves

- Runs on `agent:end`. If memories were stored since the last delivered
  notification, it posts one message.
- The cursor advances only after Telegram answers `{"ok": true}`. A network error,
  HTTP error or `ok:false` leaves the activity pending, and it is retried on the
  next `agent:end`.
- It is not a second memory authority. It reads active durable rows from the same
  store as the provider and ignores raw session episodes, recall hits, rejected
  curation and soft-deleted rows.
- Failures are logged to `~/.hermes/hooks/luminary-activity/hook.log` and swallowed;
  the hook never blocks the agent.

The same view is available locally:

```bash
luminary-memory activity --db-path ~/.hermes/luminary/memory.db
```
