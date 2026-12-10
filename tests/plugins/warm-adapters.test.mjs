import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { mkdtemp, rm, symlink } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import test from "node:test";
import { build } from "esbuild";
import { z } from "zod";

const root = fileURLToPath(new URL("../../", import.meta.url));
const ok = (context) => ({ ok: true, status: "ok", reason: "", message: "", context, memories: [], stored: 0, deleted: 0 });

function serveChild(answer) {
  const child = new EventEmitter();
  child.stdout = Object.assign(new EventEmitter(), { setEncoding() {}, unref() {} });
  child.stderr = Object.assign(new EventEmitter(), { unref() {} });
  child.stdin = Object.assign(new EventEmitter(), { unref() {}, write(frame, done) {
    const { id, request } = JSON.parse(frame);
    const [delay, response] = answer(request);
    setTimeout(() => child.stdout.emit("data", JSON.stringify({ id, response }) + "\n"), delay);
    done?.();
  } });
  child.kill = () => {}; child.unref = () => {};
  return child;
}
function oneShotChild(answer) {
  const child = new EventEmitter();
  child.stdout = new EventEmitter(); child.stderr = new EventEmitter(); child.stdin = new EventEmitter();
  child.stdin.end = (payload) => queueMicrotask(() => {
    child.stdout.emit("data", Buffer.from(JSON.stringify(answer(JSON.parse(payload))[1])));
    child.emit("close", 0);
  });
  child.kill = () => child.emit("close", 1);
  return child;
}

// Runs one turn against the real adapter bundle and returns what reached the model request.
async function turn(agent, spawn) {
  const directory = await mkdtemp(join(tmpdir(), "luminary-warm-adapter-"));
  const spawnKey = `luminary_warm_${agent}`;
  const handlers = new Map();
  const register = (event, handler) => handlers.set(event, [...(handlers.get(event) ?? []), handler]);
  const fire = async (event, payload, context) => { let out; for (const h of handlers.get(event) ?? []) out = await h(payload, context) ?? out; return out; };
  globalThis[spawnKey] = spawn;
  let cleanup;
  try {
    await symlink(join(root, "node_modules"), join(directory, "node_modules"), process.platform === "win32" ? "junction" : "dir");
    const entry = join(directory, "adapter.mjs");
    await build({
      entryPoints: [join(root, "src/luminary_memory/integrations/assets", agent, agent === "opencode" ? "luminary-memory.ts" : "luminary.ts")],
      outfile: entry, bundle: true, platform: "node", format: "esm", target: "node22", logLevel: "silent",
      external: ["@opencode/*", "effect", "effect/*"],
      plugins: [{ name: "boundaries", setup(builder) {
        builder.onResolve({ filter: /^node:child_process$/ }, () => ({ path: "process", namespace: "boundary" }));
        builder.onLoad({ filter: /.*/, namespace: "boundary" }, () => ({ contents: `export const spawn = globalThis[${JSON.stringify(spawnKey)}];` }));
      } }],
    });
    const { default: plugin } = await import(pathToFileURL(entry).href);
    const context = { mode: "rpc", hasUI: false, cwd: directory, sessionManager: { getSessionId: () => "s" } };
    if (agent === "opencode") {
      cleanup = await plugin.setup({ options: {}, location: { directory, project: { id: "p", directory, canonical: directory } },
        session: { async get({ sessionID }) { return { id: sessionID, location: { directory } }; },
          async context() { return [{ type: "user", id: "msg_1", text: "question" }]; },
          async hook(event, handler) { register(event, handler); return { async dispose() {} }; } },
        event: { async *subscribe() {} }, rpc: { async register() { return { async dispose() {} }; } },
        tool: { async transform(edit) { edit({ add() {} }); return { async dispose() {} }; } } });
    } else plugin({ zod: z, on: register, registerCommand() {}, registerTool() {}, sendMessage() {} });
    const user = { id: "u", role: "user", content: [{ type: "text", text: "question" }], timestamp: 1 };
    const started = Date.now();
    if (agent !== "opencode") await fire("session_start", {}, context), await fire("before_agent_start", { prompt: "question", systemPrompt: "s" }, context);
    const event = { type: "context", sessionID: "s", system: [], messages: [user] };
    const changed = await fire("context", event, context);
    return { text: JSON.stringify(changed?.messages ?? event.messages), ms: Date.now() - started };
  } finally {
    await cleanup?.(); delete globalThis[spawnKey];
    await rm(directory, { recursive: true, force: true });
  }
}

for (const agent of ["opencode", "pi", "omp"]) {
  test(`${agent}: a recall slower than the budget does not hold the request, and core still arrives`, async () => {
    const answer = (request) => request.action === "core" ? [0, ok("CORE-RULES")] : request.action === "recall" ? [4000, ok("LATE-RECALL")] : [0, ok("")];
    const { text, ms } = await turn(agent, (_command, args = []) => args.includes("--serve") ? serveChild(answer) : oneShotChild(answer));
    assert.match(text, /CORE-RULES/);
    assert.doesNotMatch(text, /LATE-RECALL/);
    assert.ok(ms < 3600, `request waited ${ms} ms`);
  });

  test(`${agent}: a persistent bridge that cannot start falls back to a one-shot process`, async () => {
    const answer = (request) => [0, ok(request.action === "core" ? "CORE-RULES" : "FALLBACK-RECALL")];
    const broken = () => { const child = new EventEmitter(); child.stdout = Object.assign(new EventEmitter(), { setEncoding() {}, unref() {} }); child.stderr = Object.assign(new EventEmitter(), { unref() {} });
      child.stdin = Object.assign(new EventEmitter(), { unref() {}, write() { queueMicrotask(() => child.emit("close", 1)); } }); child.kill = () => {}; child.unref = () => {}; return child; };
    const { text } = await turn(agent, (_command, args = []) => args.includes("--serve") ? broken() : oneShotChild(answer));
    assert.match(text, /CORE-RULES/);
    assert.match(text, /FALLBACK-RECALL/);
  });
}
