import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import test from "node:test";
import { build } from "esbuild";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

const root = fileURLToPath(new URL("../../", import.meta.url));

async function load() {
  const directory = await mkdtemp(join(tmpdir(), "luminary-omp-text-"));
  const outfile = join(directory, "text.mjs");
  await build({ entryPoints: [join(root, "src/luminary_memory/integrations/assets/common/terminal-text.ts")], outfile, bundle: true, format: "esm", platform: "node", logLevel: "silent" });
  return { module: await import(pathToFileURL(outfile).href), cleanup: () => rm(directory, { recursive: true, force: true }) };
}

test("keys match plain and Kitty sequences, and ignore everything else", async () => {
  const { module, cleanup } = await load();
  try {
    const cases = { escape: ["\u001b", "\u001b[27u"], enter: ["\r", "\u001b[13u"], tab: ["\t"], "shift+tab": ["\u001b[Z"],
      up: ["\u001b[A", "\u001bOA"], down: ["\u001b[B"], left: ["\u001b[D"], right: ["\u001b[C"], pageUp: ["\u001b[5~"], pageDown: ["\u001b[6~"], "ctrl+c": ["\u0003"] };
    for (const [key, sequences] of Object.entries(cases)) for (const data of sequences) assert.equal(module.matchesKey(data, key), true, `${key} ${JSON.stringify(data)}`);
    assert.equal(module.matchesKey("x", "up"), false);
    assert.equal(module.matchesKey("\u001b[B", "up"), false);
    assert.equal(module.matchesKey("\u001b[13;1:3u", "enter"), false); // key release
  } finally { await cleanup(); }
});

test("truncation counts columns, keeps colour codes and ends with an ellipsis", async () => {
  const { module, cleanup } = await load();
  try {
    assert.equal(module.truncateToWidth("short", 10), "short");
    assert.equal(module.truncateToWidth("abcdefghij", 5), "abcd…");
    assert.equal(module.truncateToWidth("\u001b[31mabcdefghij\u001b[0m", 5), "\u001b[31mabcd…\u001b[0m");
    assert.equal(module.truncateToWidth("日本語のテキスト", 7), "日本語…"); // wide characters take two columns
    assert.equal(module.truncateToWidth("anything", 0), "");
  } finally { await cleanup(); }
});

test("visible width ignores colour codes and counts wide characters twice", async () => {
  const { module, cleanup } = await load();
  try {
    assert.equal(module.visibleWidth("\u001b[31mabc\u001b[0m"), 3);
    assert.equal(module.visibleWidth("日本"), 4);
  } finally { await cleanup(); }
});

for (const agent of ["omp", "pi", "opencode"]) {
  test(`the ${agent} bundle imports no TUI package from its host at runtime`, async () => {
    // omp 19.4.9 dropped matchesKey from its TUI package and its plugin stopped loading; a runtime
    // import of a host TUI package can do the same on the next release of any host.
    const bundle = await readFile(join(root, `src/luminary_memory/integrations/assets/compiled/${agent}/index.js`), "utf8");
    assert.deepEqual(bundle.match(/(?:from|import)\s*\(?\s*["'](?:@oh-my-pi|@earendil-works|@mariozechner)\/pi-tui[^"']*["']/g) ?? [], []);
  });
}

test("terminalRows survives hosts that drop terminal.rows", async () => {
  const { module, cleanup } = await load();
  try {
    assert.equal(module.terminalRows({ terminal: { rows: 40 } }), 40);
    assert.equal(module.terminalRows({ terminal: { size: () => ({ rows: 31 }) } }), 31);
    const fallback = module.terminalRows({});
    assert.ok(Number.isInteger(fallback) && fallback > 0);
    assert.equal(module.terminalRows(undefined), fallback);
  } finally { await cleanup(); }
});
