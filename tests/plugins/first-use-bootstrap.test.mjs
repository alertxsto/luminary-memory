import assert from "node:assert/strict";
import { copyFile, mkdir, mkdtemp, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import test from "node:test";
import { build } from "esbuild";
import { z } from "zod";

const root = fileURLToPath(new URL("../../", import.meta.url));

// The published package must repair its own Python bridge on first use, not
// only after `luminary-memory setup`: npm 12 skips lifecycle scripts.
async function prepare(agent) {
  const directory = await mkdtemp(join(tmpdir(), `luminary-${agent}-first-use-`));
  const dist = join(directory, "dist");
  await mkdir(dist, { recursive: true });
  await writeFile(join(directory, "package.json"), JSON.stringify({ name: `luminary-memory-${agent}`, version: "0.3.5" }));
  await symlink(join(root, "node_modules"), join(directory, "node_modules"), process.platform === "win32" ? "junction" : "dir");
  await copyFile(join(root, "plugins", agent, "dist", "bootstrap.js"), join(dist, "bootstrap.js"));
  let entry = join(root, "plugins", agent, "dist", "index.js");
  if (agent !== "opencode") {
    // Mirrors the published consumer: only the host's native drawing module is replaced.
    entry = join(dist, "index.js");
    await build({
      entryPoints: [join(root, "plugins", agent, "dist", "index.js")],
      outfile: entry, bundle: true, platform: "node", format: "esm", target: "node22",
      plugins: [{
        name: "native-drawing",
        setup(builder) {
          builder.onResolve({ filter: /^@(earendil-works|oh-my-pi)\/pi-tui$/ }, () => ({ path: "drawing", namespace: "boundary" }));
          builder.onLoad({ filter: /.*/, namespace: "boundary" }, () => ({
            contents: "export function matchesKey(){return false} export function truncateToWidth(t,w){return String(t).slice(0,w)} export function visibleWidth(t){return String(t).length}",
          }));
        },
      }],
    });
  } else {
    await copyFile(entry, join(dist, "index.js"));
    entry = join(dist, "index.js");
  }
  return { directory, entry };
}

async function offline(agent) {
  const { directory, entry } = await prepare(agent);
  const previous = {
    home: process.env.HOME, path: process.env.PATH,
    explicit: process.env.LUMINARY_PYTHON, download: process.env.LUMINARY_NO_DOWNLOAD,
  };
  try {
    const { default: plugin } = await import(pathToFileURL(entry).href);
    process.env.HOME = directory;
    process.env.PATH = "";
    delete process.env.LUMINARY_PYTHON;
    process.env.LUMINARY_NO_DOWNLOAD = "1";

    if (agent === "opencode") {
      const tools = new Map();
      const dispose = { async dispose() {} };
      await plugin.setup({
        options: {},
        location: { directory, project: { id: "bootstrap-project", directory, canonical: directory } },
        session: {
          async get({ sessionID }) { return { id: sessionID, location: { directory } }; },
          async context() { return []; },
          async hook() { return dispose; },
        },
        event: { async *subscribe() {} },
        rpc: { async register() { return dispose; } },
        tool: {
          async transform(edit) {
            edit({ add(definition) { tools.set(definition.name, definition); } });
            return dispose;
          },
        },
      });
      const output = await tools.get("luminary_recall").execute(
        { query: "anything" },
        {
          sessionID: "bootstrap-consumer", agent: "build", messageID: "bootstrap-message", id: "bootstrap-call",
          signal: new AbortController().signal, async progress() {},
        },
      );
      const visible = JSON.parse(output.content);
      assert.equal(visible.ok, false);
      assert.match(visible.message, /LUMINARY_NO_DOWNLOAD=1 forbids fetching one/);
      return;
    }

    let tool;
    plugin({
      zod: z,
      on() {}, registerCommand() {}, sendMessage() {},
      registerTool(definition) { tool = definition; },
    });
    const statuses = [];
    const result = await tool.execute("call", { action: "recall", query: "anything" }, undefined, undefined, {
      mode: "rpc", hasUI: true, cwd: directory,
      ui: { setStatus: (_key, value) => statuses.push(value), notify() {}, setWidget() {} },
      sessionManager: { getSessionId: () => "bootstrap-consumer" },
    });
    assert.equal(result.isError, true);
    assert.match(result.content[0].text, /LUMINARY_NO_DOWNLOAD=1 forbids fetching one/);
    assert.ok(statuses.some((value) => /preparing the Python bridge/.test(value)));
  } finally {
    if (previous.home === undefined) delete process.env.HOME; else process.env.HOME = previous.home;
    if (previous.path === undefined) delete process.env.PATH; else process.env.PATH = previous.path;
    if (previous.explicit === undefined) delete process.env.LUMINARY_PYTHON; else process.env.LUMINARY_PYTHON = previous.explicit;
    if (previous.download === undefined) delete process.env.LUMINARY_NO_DOWNLOAD; else process.env.LUMINARY_NO_DOWNLOAD = previous.download;
    await rm(directory, { recursive: true, force: true });
  }
}

for (const agent of ["omp", "opencode"]) {
  test(`${agent} package ships bootstrap.js and repairs a missing interpreter on first use`, () => offline(agent));
}
