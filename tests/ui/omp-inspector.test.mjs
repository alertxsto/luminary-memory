// Drives the real omp inspector loop against a scripted host: the view the user sees is rebuilt
// after every refresh, search or action, so what the loop carries across those rebuilds is
// what these tests pin.
import test from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';
import { pathToFileURL } from 'node:url';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const dir = await mkdtemp(join(tmpdir(), 'luminary-omp-inspector-'));
process.on('exit', () => { void rm(dir, { recursive: true, force: true }); });
// The real transport spawns the Python bridge; the loop only needs something that answers.
const fakeTransport = { name: 'fake-transport', setup(b) {
  b.onResolve({ filter: /inspector-transport/ }, () => ({ path: 'fake-transport', namespace: 'fake' }));
  b.onLoad({ filter: /.*/, namespace: 'fake' }, () => ({ contents: 'export const createInspectorTransport = () => globalThis.__luminaryTransport;', loader: 'js' }));
} };
await build({ entryPoints: ['src/luminary_memory/integrations/assets/omp/inspector.ts'], outfile: join(dir, 'inspector.mjs'), bundle: true, platform: 'node', format: 'esm', plugins: [fakeTransport], logLevel: 'silent' });
const { registerOmpInspector } = await import(pathToFileURL(join(dir, 'inspector.mjs')).href);

const ESC = '\u001b';
const rows = Array.from({ length: 12 }, (_, i) => ({ id: i + 1, content: `memory number ${i + 1}`, status: 'active' }));
globalThis.__luminaryTransport = {
  request: async request => ({
    status: 'ok', request_id: request.request_id, context_epoch: 'epoch', policy_revision: 1, as_of: 'now', error: null,
    data: request.arguments.view === 'activity' ? { items: [{ event_id: 1, kind: 'ingest' }] } : { items: rows },
  }),
};

/** A host whose `custom` hands each scripted step the live component, like omp does. */
function host(steps) {
  const frames = []; const selects = []; let call = 0;
  const theme = { fg: (_role, text) => text };
  const ui = {
    setWidget() {},
    select: async (title, choices, options) => { selects.push({ title, choices, options }); return undefined; },
    input: async () => undefined, editor: async () => undefined, confirm: async () => false,
    custom: async factory => {
      let intent; const done = value => { intent = value; };
      const component = factory({ requestRender() {}, terminal: { rows: 30 } }, theme, undefined, done);
      const step = steps[call++]; assert.ok(step, 'the loop opened more views than the script expects');
      await step(component, frames);
      component.dispose?.();
      return intent ?? { type: 'close' };
    },
  };
  const ctx = { mode: 'tui', hasUI: true, cwd: '/project', ui, sessionManager: { getSessionId: () => 'session-1' } };
  return { ctx, frames, selects, opened: () => call };
}
const open = () => registerOmpInspector({ on() {}, sendMessage() {} });
const tick = () => new Promise(resolve => setTimeout(resolve, 20));
const marked = lines => lines.findIndex(line => line.startsWith('›'));

test('a refresh keeps the selected row instead of jumping back to the top', async () => {
  const { ctx, frames } = host([
    async component => { for (let i = 0; i < 5; i++) component.handleInput('j'); component.handleInput('r'); },
    async (component, seen) => { seen.push(component.render(100)); component.handleInput(ESC); },
  ]);
  await open()(ctx, 'full');
  const memoryRows = frames[0].filter(line => /memory number/.test(line));
  assert.match(memoryRows[marked(memoryRows)], /memory number 6/);
});

test('the tab picker opens on the tab being viewed', async () => {
  const { ctx, selects } = host([
    async component => { component.handleInput('\t'); await tick(); component.handleInput('t'); },
    async component => component.handleInput(ESC),
  ]);
  await open()(ctx, 'full');
  assert.equal(selects[0].title, 'Inspector tabs');
  assert.equal(selects[0].options?.initialIndex, 1); // Activity
});

test('full view after compact returns to the tab the user was on', async () => {
  const inspect = open();
  const first = host([async component => { component.handleInput('\t'); await tick(); component.handleInput('\t'); await tick(); component.handleInput('c'); }]);
  await inspect(first.ctx, 'full');
  const second = host([async (component, seen) => { seen.push(component.render(100)); component.handleInput(ESC); }]);
  await inspect(second.ctx, 'full');
  assert.match(second.frames[0][0], /Evidence & History/);
});

// ---- the /luminary command's own autocomplete: the options and a hint for each ----
await build({ entryPoints: ['src/luminary_memory/integrations/assets/omp/luminary.ts'], outfile: join(dir, 'luminary.mjs'), bundle: true, platform: 'node', format: 'esm', plugins: [fakeTransport], logLevel: 'silent' });
const { default: luminary } = await import(pathToFileURL(join(dir, 'luminary.mjs')).href);
const commands = {};
const anything = () => new Proxy(function () {}, { get: () => anything(), apply: () => anything() }); // stands in for the host's zod
luminary({ on() {}, sendMessage() {}, registerTool() {}, zod: anything(), registerCommand: (name, command) => { commands[name] = command; } });
const complete = prefix => commands.luminary.getArgumentCompletions(prefix);

test('typing /luminary offers every subcommand, each with a hint', () => {
  const options = complete('');
  assert.deepEqual(options.map(option => option.label), ['full', 'compact', 'close', 'recall', 'remember', 'forget', 'core', 'uncore', 'activity']);
  for (const option of options) {
    assert.ok(option.value.startsWith(option.label), option.label);
    assert.match(option.description, /\S{4}/, `${option.label} needs a hint`);
  }
});

test('subcommand options narrow as the user types and stop once an argument starts', () => {
  assert.deepEqual(complete('re').map(option => option.label), ['recall', 'remember']);
  assert.deepEqual(complete('  CO').map(option => option.label), ['compact', 'core']);
  assert.equal(complete('zzz'), null);
  assert.equal(complete('recall deploy'), null);
  assert.equal(complete('recall '), null); // right after a completion that wants an argument
});

test('subcommands that need an argument are completed with a trailing space', () => {
  const byLabel = Object.fromEntries(complete('').map(option => [option.label, option.value]));
  for (const needsArgument of ['recall', 'remember', 'forget', 'core', 'uncore']) assert.equal(byLabel[needsArgument], `${needsArgument} `);
  for (const standalone of ['full', 'compact', 'close', 'activity']) assert.equal(byLabel[standalone], standalone);
});
