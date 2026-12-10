// Shared by the pi and omp extensions: one bounded Python bridge call per operation.
import { spawn } from "node:child_process";
import { resolve } from "node:path";
import { bridgeEnvironment, type RememberSource } from "./bridge-source.js";
import { ensureBridgePython, resolveBridgePython } from "./bridge-launch.js";
import { warmCall, warmUp } from "./warm-bridge.js";

export type Agent = "pi" | "omp";
/** The slice of the host's ExtensionContext the bridge uses; pi and omp both satisfy it. */
export type BridgeContext = {
  cwd: string; hasUI: boolean;
  ui: { setStatus(key: string, text: string | undefined): void };
  sessionManager: { getSessionId(): string };
};
export type Action = "core" | "recall" | "remember" | "forget" | "activity" | "turn" | "promote" | "demote";
export type Arguments = { query?: string; text?: string; evidence_quote?: string; tags?: string[]; memory_id?: number; user?: string; assistant?: string };
export type Reply = {
  ok: boolean; status: string; reason: string; message: string; context: string;
  memories: unknown[]; stored: number; deleted: number;
};
const MAX_OUTPUT = 256 * 1024;
const TIMEOUT_MS = 60_000;
export function failure(message: string): Reply {
  return { ok: false, status: "error", reason: "adapter_error", message, context: "", memories: [], stored: 0, deleted: 0 };
}

/** How long a turn waits for recall before it goes out without it. Core is never waited on this way. */
export const RECALL_BUDGET_MS = 2500;
export function within(reply: Promise<Reply>, ms: number, action: Action): Promise<Reply> {
  let timer: ReturnType<typeof setTimeout>;
  const late = new Promise<Reply>((done) => {
    timer = setTimeout(() => done({ ...failure(`Luminary ${action} was still loading; this turn went without it.`), ok: true, status: "skipped", reason: "late" }), ms);
  });
  return Promise.race([reply, late]).finally(() => clearTimeout(timer));
}

const READS = new Set<Action>(["core", "recall", "activity"]);
const warmKey = (agent: Agent) => `${agent}:${resolveBridgePython(agent, "__LUMINARY_PYTHON__")}`;
/** Load the embedding model in the background so the first recall is not the one that pays for it. */
export function prewarm(agent: Agent, ctx: BridgeContext) {
  warmUp({ key: warmKey(agent), python: resolveBridgePython(agent, "__LUMINARY_PYTHON__"), cwd: ctx.cwd, timeoutMs: 120_000 });
}

function toReply(value: Record<string, unknown>): Reply {
  if (!value || typeof value.ok !== "boolean" || typeof value.status !== "string") throw new Error("invalid response shape");
  return {
    ok: value.ok, status: value.status, reason: typeof value.reason === "string" ? value.reason : "",
    message: typeof value.message === "string" ? value.message : "",
    context: typeof value.context === "string" ? value.context : "",
    memories: Array.isArray(value.memories) ? value.memories : [],
    stored: Number.isSafeInteger(value.stored) ? value.stored as number : 0,
    deleted: Number.isSafeInteger(value.deleted) ? value.deleted as number : 0,
  };
}

/** No shell, bounded input/output, and no transcript writes in this extension. */
export async function bridge(agent: Agent, ctx: BridgeContext, action: Action, args: Arguments, signal?: AbortSignal, source?: RememberSource, healed = false): Promise<Reply> {
  if (signal?.aborted) return failure("Luminary request cancelled");
  if (READS.has(action) && !source && !healed) {
    // Reads go to the warm child when it is usable; anything else falls through to a one-shot process.
    const workspace = resolve(ctx.cwd), session_id = ctx.sessionManager.getSessionId();
    const reply = await warmCall({
      key: warmKey(agent), python: resolveBridgePython(agent, "__LUMINARY_PYTHON__"), cwd: ctx.cwd,
      request: { ...args, action, agent, workspace, session_id }, context: { agent, workspace, session_id },
      timeoutMs: action === "recall" ? 30_000 : 15_000, signal, onlyIfIdle: action !== "recall",
    });
    if (reply) { try { return toReply(reply); } catch { /* fall back to a one-shot process */ } }
  }
  const request = JSON.stringify({ ...args, action, agent, workspace: resolve(ctx.cwd), session_id: ctx.sessionManager.getSessionId() });
  if (Buffer.byteLength(request, "utf8") > MAX_OUTPUT) return failure("Luminary request exceeds 256 KiB");
  const { promise, resolve: resolveReply } = Promise.withResolvers<Reply>();
  let settled = false;
  let bytes = 0;
  const stdout: Buffer[] = [];
  const python = resolveBridgePython(agent, "__LUMINARY_PYTHON__");
  const child = spawn(python, ["-m", "luminary_memory.integrations", "bridge"], {
    cwd: ctx.cwd, env: bridgeEnvironment(agent, resolve(ctx.cwd), ctx.sessionManager.getSessionId(), source), shell: false, windowsHide: true, stdio: ["pipe", "pipe", "pipe"],
  });
  const finish = (reply: Reply) => {
    if (settled) return;
    settled = true;
    clearTimeout(timer);
    signal?.removeEventListener("abort", cancel);
    resolveReply(reply);
  };
  const stop = (message: string) => { child.kill(); finish(failure(message)); };
  const cancel = () => stop("Luminary request cancelled");
  const timer = setTimeout(() => stop("Luminary bridge timed out after 60 seconds"), TIMEOUT_MS);
  signal?.addEventListener("abort", cancel, { once: true });
  if (signal?.aborted) cancel();
  // An interpreter that cannot import the bridge exits non-zero with no stdout,
  // and a missing one fails at spawn. Repair the managed bridge once, then retry
  // this request rather than making the user restart pi after an install that
  // skipped lifecycle scripts. Provisioning can take minutes, so the request
  // timer must not fire while it runs.
  let healing = false;
  const heal = (code: number | null) => {
    clearTimeout(timer);
    void ensureBridgePython(agent, "__LUMINARY_PYTHON__", (message) => {
      if (ctx.hasUI) ctx.ui.setStatus("luminary", message);
    }).then((bridgeReady) => {
      if (settled) return;
      if (!bridgeReady.ready) {
        finish(failure(`Luminary bridge is unavailable: ${bridgeReady.detail ?? `exit ${code} from ${python}`}`));
        return;
      }
      void bridge(agent, ctx, action, args, signal, source, true).then(finish);
    }, (error: unknown) => finish(failure(`Luminary bridge is unavailable: ${String(error).slice(0, 300)}`)));
  };
  const fail = (message: string, code: number | null) => {
    if (settled || healing) return;
    if (!healed) { healing = true; heal(code); return; }
    finish(failure(message));
  };
  child.on("error", (error) => fail(`Cannot start Luminary bridge: ${error.message}`, null));
  child.stdin.on("error", (error) => fail(`Cannot write Luminary request: ${error.message}`, null));
  child.stdout.on("data", (chunk: Buffer) => {
    bytes += chunk.length;
    if (bytes > MAX_OUTPUT) return stop("Luminary bridge output exceeds 256 KiB");
    if (!settled) stdout.push(chunk);
  });
  child.stderr.on("data", (chunk: Buffer) => {
    bytes += chunk.length;
    if (bytes > MAX_OUTPUT) stop("Luminary bridge output exceeds 256 KiB");
  });
  child.on("close", (code) => {
    if (settled) return;
    const raw = Buffer.concat(stdout).toString("utf8");
    if (!raw.trim()) {
      fail(`Luminary bridge produced no response (exit ${code}) from ${python}. Run \`luminary-memory setup --agents ${agent}\` or set LUMINARY_PYTHON, then restart ${agent}.`, code);
      return;
    }
    try {
      const value = JSON.parse(raw);
      const reply = toReply(value);
      if (code !== 0 && reply.ok) throw new Error(`bridge exited with code ${code}`);
      finish(reply);
    } catch (error) {
      finish(failure(`Invalid Luminary bridge response (exit ${code}): ${String(error).slice(0, 300)}`));
    }
  });
  child.stdin.end(request + "\n");
  return promise;
}

export function validate(action: Action, args: Arguments): string | undefined {
  if (action === "recall" && !args.query?.trim()) return "Recall requires a query.";
  if (action === "remember" && !args.text?.trim()) return "Remember requires explicit memory text.";
  if ((action === "forget" || action === "promote" || action === "demote") &&
    (!Number.isSafeInteger(args.memory_id) || args.memory_id! <= 0)) {
    return `${action} requires a positive integer memory ID.`;
  }
}

