// A long-lived `bridge --serve` child per agent, so the embedding model is loaded once
// instead of on every request. Read-only by construction: the Python side refuses writes,
// and callers fall back to their one-shot bridge whenever this returns undefined.
import { spawn, type ChildProcess } from "node:child_process";

export type WarmReply = Record<string, unknown>;
export type WarmCallOptions = {
  /** Identifies the child: one per agent and interpreter. */
  key: string; python: string; cwd: string;
  request: Record<string, unknown>;
  /** Identity bound to this request by the host adapter; never taken from model input. */
  context?: { agent: string; workspace: string; session_id: string };
  timeoutMs: number; signal?: AbortSignal;
  /** Step aside (undefined) rather than queue behind a slow request such as the first model load. */
  onlyIfIdle?: boolean;
  idleMs?: number;
};

type Slot = { answered?: boolean; child: ChildProcess; waiting: Map<number, (reply: WarmReply | undefined) => void>; buffer: string; next: number; idle?: NodeJS.Timeout };
const slots = new Map<string, Slot>();
// An interpreter that exits without ever answering (module missing, bad python) is left alone for a while.
const failedAt = new Map<string, number>();
const COOLDOWN_MS = 60_000;
let exitHooked = false;
const IDLE_MS = 10 * 60_000;
const MAX_BUFFER = 1024 * 1024;
const refusal = (status: string, reason: string, message: string): WarmReply =>
  ({ ok: false, status, reason, message, context: "", memories: [], stored: 0, deleted: 0 });

function drop(key: string, slot: Slot) {
  if (slots.get(key) === slot) slots.delete(key);
  clearTimeout(slot.idle);
  slot.child.kill();
  for (const settle of [...slot.waiting.values()]) settle(undefined);
  slot.waiting.clear();
}

function open(key: string, python: string, cwd: string): Slot {
  const env = Object.fromEntries(Object.entries(process.env).filter(([name]) =>
    !["LUMINARY_BRIDGE_SOURCE", "LUMINARY_BRIDGE_CONTEXT"].includes(name.toUpperCase())));
  const child = spawn(python, ["-m", "luminary_memory.integrations", "bridge", "--serve"], {
    cwd, env: { ...env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" }, shell: false, windowsHide: true, stdio: ["pipe", "pipe", "pipe"],
  });
  const slot: Slot = { child, waiting: new Map(), buffer: "", next: 0 };
  // A child busy with a model load or download never reads its stdin, so closing the pipe is not enough.
  if (!exitHooked) { exitHooked = true; process.once("exit", closeAll); }
  slots.set(key, slot);
  child.stdout.setEncoding("utf8");
  child.stdout.on("data", (chunk: string) => {
    slot.buffer += chunk;
    if (slot.buffer.length > MAX_BUFFER) return drop(key, slot);
    let at: number;
    while ((at = slot.buffer.indexOf("\n")) >= 0) {
      const line = slot.buffer.slice(0, at);
      slot.buffer = slot.buffer.slice(at + 1);
      try {
        const frame = JSON.parse(line);
        slot.answered = true;
        slot.waiting.get(frame?.id)?.(frame?.response && typeof frame.response === "object" ? frame.response : undefined);
      } catch { /* not a frame; Python never prints here, so ignore noise */ }
    }
  });
  // Diagnostics may carry private text: drain them so the pipe never fills, and keep none.
  child.stderr.on("data", () => {});
  child.stdin.on("error", () => drop(key, slot));
  const died = () => { if (!slot.answered) failedAt.set(key, Date.now()); drop(key, slot); };
  child.on("error", died);
  child.on("close", died);
  // The host must be able to exit even while the child idles.
  child.unref();
  for (const stream of [child.stdin, child.stdout, child.stderr]) (stream as { unref?: () => void }).unref?.();
  return slot;
}

export function warmCall(options: WarmCallOptions): Promise<WarmReply | undefined> {
  if (options.signal?.aborted) return Promise.resolve(refusal("skipped", "cancelled", "Luminary request cancelled"));
  if (Date.now() - (failedAt.get(options.key) ?? 0) < COOLDOWN_MS) return Promise.resolve(undefined);
  let slot = slots.get(options.key);
  if (slot && options.onlyIfIdle && slot.waiting.size > 0) return Promise.resolve(undefined);
  slot ??= open(options.key, options.python, options.cwd);
  const live = slot;
  const id = ++live.next;
  clearTimeout(live.idle);
  return new Promise((resolve) => {
    let done = false;
    const settle = (reply: WarmReply | undefined) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      options.signal?.removeEventListener("abort", cancel);
      live.waiting.delete(id);
      if (live.waiting.size === 0 && slots.get(options.key) === live) {
        live.idle = setTimeout(() => drop(options.key, live), options.idleMs ?? IDLE_MS);
        live.idle.unref();
      }
      resolve(reply);
    };
    const cancel = () => settle(refusal("skipped", "cancelled", "Luminary request cancelled"));
    // A child wedged on this request must not poison later ones, so it is replaced. One that is merely
    // busy with an earlier request (the first model load or download) is left to finish it.
    const timer = setTimeout(() => {
      const wedged = id === Math.min(...live.waiting.keys());
      settle(refusal("error", "timeout", "Luminary bridge timed out"));
      if (wedged) drop(options.key, live);
    }, options.timeoutMs);
    options.signal?.addEventListener("abort", cancel, { once: true });
    live.waiting.set(id, settle);
    live.child.stdin?.write(JSON.stringify({ id, request: options.request, context: options.context }) + "\n", (error) => { if (error) settle(undefined); });
  });
}

/** Load the embedding model ahead of the first real request. Fire and forget. */
export function warmUp(options: Omit<WarmCallOptions, "request" | "context" | "onlyIfIdle">): void {
  void warmCall({ ...options, request: { action: "warm" } });
}

export function closeAll() {
  for (const [key, slot] of [...slots]) drop(key, slot);
}
