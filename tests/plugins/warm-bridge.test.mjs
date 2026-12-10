import assert from "node:assert/strict";
import { chmod, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import test from "node:test";
import { build } from "esbuild";

const root = fileURLToPath(new URL("../../", import.meta.url));
const posix = process.platform !== "win32";

// A stand-in for `python -m luminary_memory.integrations bridge --serve`.
const FAKE = `#!/usr/bin/env node
const mode = process.env.FAKE_MODE || "echo";
if (process.env.FAKE_PID_FILE) require("node:fs").writeFileSync(process.env.FAKE_PID_FILE, String(process.pid));
if (mode === "busy") setInterval(() => {}, 1000); // like a model load: alive, and not reading stdin
let buffer = "";
let queue = Promise.resolve();
process.stdin.on("data", (chunk) => {
  buffer += chunk;
  let at;
  while ((at = buffer.indexOf("\\n")) >= 0) {
    const frame = JSON.parse(buffer.slice(0, at)); buffer = buffer.slice(at + 1);
    if (mode === "die") process.exit(3);
    if (mode === "silent" || mode === "busy") continue;
    const delay = frame.request.action === "recall" ? 150 : frame.request.action === "warm" && process.env.FAKE_SLOW_WARM ? 700 : 0;
    // One at a time, like the real Python loop.
    queue = queue.then(() => new Promise((done) => setTimeout(() => {
      process.stdout.write(JSON.stringify({ id: frame.id, response: { ok: true, status: "ok", pid: process.pid, saw: frame.context } }) + "\\n"); done();
    }, delay)));
  }
});
`;

async function load() {
  const dir = await mkdtemp(join(tmpdir(), "luminary-warm-"));
  const outfile = join(dir, "warm.mjs");
  await build({ entryPoints: [join(root, "src/luminary_memory/integrations/assets/common/warm-bridge.ts")], outfile, bundle: true, format: "esm", platform: "node", logLevel: "silent" });
  const fake = join(dir, "fake-python");
  await writeFile(fake, FAKE); await chmod(fake, 0o755);
  return { warm: await import(pathToFileURL(outfile).href), fake, dir, cleanup: () => rm(dir, { recursive: true, force: true }) };
}
const ctx = (fake, extra = {}) => ({ key: `t-${Math.random()}`, python: fake, cwd: tmpdir(), context: { agent: "omp", workspace: tmpdir(), session_id: "s" }, timeoutMs: 2000, ...extra });

test("one child serves successive requests and each reply carries the caller's context", { skip: !posix }, async () => {
  const { warm, fake, cleanup } = await load();
  try {
    const base = ctx(fake);
    const a = await warm.warmCall({ ...base, request: { action: "core" } });
    const b = await warm.warmCall({ ...base, request: { action: "recall", query: "q" } });
    assert.equal(a.pid, b.pid);
    assert.equal(b.saw.session_id, "s");
    warm.closeAll();
  } finally { await cleanup(); }
});

test("an idle-only request steps aside while the child is busy", { skip: !posix }, async () => {
  const { warm, fake, cleanup } = await load();
  try {
    const base = ctx(fake);
    const slow = warm.warmCall({ ...base, request: { action: "recall", query: "q" } });
    const skipped = await warm.warmCall({ ...base, request: { action: "core" }, onlyIfIdle: true });
    assert.equal(skipped, undefined);
    assert.equal((await slow).ok, true);
    warm.closeAll();
  } finally { await cleanup(); }
});

test("a child that dies mid-request yields undefined so the caller can fall back", { skip: !posix }, async () => {
  const { warm, fake, cleanup } = await load();
  try {
    process.env.FAKE_MODE = "die";
    assert.equal(await warm.warmCall({ ...ctx(fake), request: { action: "core" } }), undefined);
  } finally { delete process.env.FAKE_MODE; await cleanup(); }
});

test("a missing interpreter yields undefined", async () => {
  const { warm, cleanup } = await load();
  try { assert.equal(await warm.warmCall({ ...ctx("/nonexistent/python"), request: { action: "core" } }), undefined); }
  finally { await cleanup(); }
});

test("a wedged child times out, is replaced, and the next request works", { skip: !posix }, async () => {
  const { warm, fake, cleanup } = await load();
  try {
    const base = ctx(fake, { timeoutMs: 200 });
    process.env.FAKE_MODE = "silent";
    const late = await warm.warmCall({ ...base, request: { action: "recall", query: "q" } });
    assert.equal(late.ok, false);
    assert.equal(late.reason, "timeout");
    delete process.env.FAKE_MODE;
    const next = await warm.warmCall({ ...base, request: { action: "core" } });
    assert.equal(next.ok, true);
    warm.closeAll();
  } finally { delete process.env.FAKE_MODE; await cleanup(); }
});

test("an aborted request answers at once without killing the child", { skip: !posix }, async () => {
  const { warm, fake, cleanup } = await load();
  try {
    const controller = new AbortController();
    const base = ctx(fake);
    const pending = warm.warmCall({ ...base, request: { action: "recall", query: "q" }, signal: controller.signal });
    controller.abort();
    assert.equal((await pending).reason, "cancelled");
    assert.equal((await warm.warmCall({ ...base, request: { action: "core" } })).ok, true);
    warm.closeAll();
  } finally { await cleanup(); }
});

test("the child does not outlive the host, even while it is busy", { skip: !posix }, async () => {
  const { dir, fake, cleanup } = await load();
  try {
    const { spawnSync } = await import("node:child_process");
    const { readFileSync, writeFileSync } = await import("node:fs");
    const pidFile = join(dir, "child.pid");
    const script = join(dir, "host.mjs");
    writeFileSync(script, `import { warmUp } from ${JSON.stringify(pathToFileURL(join(dir, "warm.mjs")).href)};
      warmUp({ key: "exit", python: ${JSON.stringify(fake)}, cwd: ${JSON.stringify(dir)}, timeoutMs: 60000 });
      setTimeout(() => process.exit(0), 400);`);
    spawnSync(process.execPath, [script], { env: { ...process.env, FAKE_MODE: "busy", FAKE_PID_FILE: pidFile }, timeout: 10000 });
    const pid = Number(readFileSync(pidFile, "utf8"));
    const gone = async () => { for (let i = 0; i < 40; i++) { try { process.kill(pid, 0); } catch { return true; } await new Promise((r) => setTimeout(r, 50)); } return false; };
    assert.equal(await gone(), true, "the persistent child kept running after the host exited");
  } finally { await cleanup(); }
});

test("a recall that times out behind a slow model load does not kill the load", { skip: !posix }, async () => {
  const { warm, fake, dir, cleanup } = await load();
  try {
    const { readFileSync } = await import("node:fs");
    const pidFile = join(dir, "child.pid");
    process.env.FAKE_PID_FILE = pidFile; process.env.FAKE_SLOW_WARM = "1";
    const base = ctx(fake, { timeoutMs: 200 });
    warm.warmUp({ key: base.key, python: fake, cwd: dir, timeoutMs: 5000 });
    await new Promise((r) => setTimeout(r, 150));
    const started = Number(readFileSync(pidFile, "utf8"));
    const late = await warm.warmCall({ ...base, request: { action: "recall", query: "q" } });
    assert.equal(late.reason, "timeout");
    const after = await warm.warmCall({ ...base, timeoutMs: 3000, request: { action: "core" } });
    assert.equal(after.pid, started, "the model load was killed and restarted");
    warm.closeAll();
  } finally { delete process.env.FAKE_PID_FILE; delete process.env.FAKE_SLOW_WARM; await cleanup(); }
});

test("an interpreter that cannot serve is not re-spawned for every read", { skip: !posix }, async () => {
  const { warm, fake, dir, cleanup } = await load();
  try {
    const { existsSync, rmSync } = await import("node:fs");
    const pidFile = join(dir, "child.pid");
    process.env.FAKE_PID_FILE = pidFile; process.env.FAKE_MODE = "die";
    const base = ctx(fake);
    assert.equal(await warm.warmCall({ ...base, request: { action: "core" } }), undefined);
    rmSync(pidFile);
    assert.equal(await warm.warmCall({ ...base, request: { action: "core" } }), undefined);
    assert.equal(existsSync(pidFile), false, "spawned another doomed child straight away");
  } finally { delete process.env.FAKE_PID_FILE; delete process.env.FAKE_MODE; await cleanup(); }
});
