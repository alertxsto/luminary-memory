// Drives the real pi and omp inspector loops against a scripted host: the view the user sees is
// rebuilt after every refresh, search or action, so what the loop carries across those rebuilds
// is what these tests pin. Also pins the /luminary menu both hosts offer while typing the command.
import test from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';
import { pathToFileURL } from 'node:url';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const dir = await mkdtemp(join(tmpdir(), 'luminary-host-inspector-'));
process.on('exit', () => { void rm(dir, { recursive: true, force: true }); });
// The real transport spawns the Python bridge; the loop only needs something that answers.
const fakeTransport = { name: 'fake-transport', setup(b) {
  b.onResolve({ filter: /inspector-transport/ }, () => ({ path: 'fake-transport', namespace: 'fake' }));
  b.onLoad({ filter: /.*/, namespace: 'fake' }, () => ({ contents: 'export const createInspectorTransport = () => globalThis.__luminaryTransport;', loader: 'js' }));
} };
const bundle = async (entry, name) => {
  const outfile = join(dir, name);
  await build({ entryPoints: [`src/luminary_memory/integrations/assets/${entry}`], outfile, bundle: true, platform: 'node', format: 'esm', plugins: [fakeTransport], logLevel: 'silent' });
  return import(pathToFileURL(outfile).href);
};
const hosts = [
  { name: 'omp', register: (await bundle('omp/inspector.ts', 'omp-inspector.mjs')).registerOmpInspector, command: (await bundle('omp/luminary.ts', 'omp.mjs')).default },
  { name: 'pi', register: (await bundle('pi/inspector.ts', 'pi-inspector.mjs')).registerPiInspector, command: (await bundle('pi/luminary.ts', 'pi.mjs')).default },
];

const ESC = '\u001b';
const rows = Array.from({ length: 12 }, (_, i) => ({ id: i + 1, content: `memory number ${i + 1}`, status: 'active' }));
const requests = [];
globalThis.__luminaryTransport = {
  request: async request => {
    requests.push(request.arguments.view);
    return { status: 'ok', request_id: request.request_id, context_epoch: 'epoch', policy_revision: 1, as_of: 'now', error: null,
      data: request.arguments.view === 'activity' ? { items: [{ event_id: 1, kind: 'ingest' }] } : { items: rows } };
  },
};

/** A host whose `custom` hands each scripted step the live component, like pi and omp do. */
function host(steps) {
  const selects = []; let call = 0;
  const theme = { fg: (_role, text) => text };
  const ui = {
    setWidget() {},
    select: async (title, choices, options) => { selects.push({ title, choices, options }); return undefined; },
    input: async () => undefined, editor: async () => undefined, confirm: async () => false,
    custom: async factory => {
      let intent; const done = value => { intent = value; };
      const component = factory({ requestRender() {}, terminal: { rows: 30 } }, theme, { matches: () => false }, done);
      const step = steps[call++]; assert.ok(step, 'the loop opened more views than the script expects');
      await step(component);
      component.dispose?.();
      return intent ?? { type: 'close' };
    },
  };
  return { ctx: { mode: 'tui', hasUI: true, cwd: '/project', ui, sessionManager: { getSessionId: () => 'session-1' } }, selects };
}
const piHost = () => ({ on() {}, sendMessage() {} });
const tick = () => new Promise(resolve => setTimeout(resolve, 20));

for (const { name, register } of hosts) {
  test(`${name}: a refresh keeps the selected row instead of jumping back to the top`, async () => {
    const { ctx } = host([
      async component => { for (let i = 0; i < 5; i++) component.handleInput('j'); component.handleInput('r'); },
      async component => {
        const selected = component.render(100).find(line => /^(›| ❯)/.test(line)); // omp and pi mark the selected row differently
        assert.match(selected ?? '', /memory number 6/);
        component.handleInput(ESC);
      },
    ]);
    await register(piHost())(ctx, 'full');
  });

  test(`${name}: the tab picker opens on the tab being viewed`, async () => {
    const { ctx, selects } = host([
      async component => { component.handleInput('\t'); await tick(); component.handleInput('t'); },
      async component => component.handleInput(ESC),
    ]);
    await register(piHost())(ctx, 'full');
    assert.equal(selects[0].title, 'Inspector tabs');
    assert.equal(selects[0].options?.initialIndex, 1); // Activity
  });

  test(`${name}: full view after compact returns to the tab the user was on`, async () => {
    const inspect = register(piHost());
    const first = host([async component => { component.handleInput('\t'); await tick(); component.handleInput('\t'); await tick(); component.handleInput('c'); }]);
    await inspect(first.ctx, 'full');
    requests.length = 0;
    const second = host([async component => { await tick(); component.handleInput(ESC); }]);
    await inspect(second.ctx, 'full');
    assert.equal(requests.at(-1), 'evidence');
  });
}

// ---- the /luminary command's own autocomplete: the options and a hint for each ----
const anything = () => new Proxy(function () {}, { get: () => anything(), apply: () => anything() }); // stands in for the host's zod
const complete = {};
for (const { name, command } of hosts) {
  const commands = {};
  command({ on() {}, sendMessage() {}, registerTool() {}, zod: anything(), registerCommand: (id, definition) => { commands[id] = definition; } });
  complete[name] = prefix => commands.luminary.getArgumentCompletions(prefix);
}

for (const name of Object.keys(complete)) {
  test(`${name}: typing /luminary offers every subcommand, each with a hint`, () => {
    const options = complete[name]('');
    assert.deepEqual(options.map(option => option.label), ['full', 'compact', 'close', 'recall', 'remember', 'forget', 'core', 'uncore', 'activity']);
    for (const option of options) {
      assert.ok(option.value.startsWith(option.label), option.label);
      assert.match(option.description, /\S{4}/, `${option.label} needs a hint`);
    }
  });

  test(`${name}: subcommand options narrow as the user types and stop once an argument starts`, () => {
    assert.deepEqual(complete[name]('re').map(option => option.label), ['recall', 'remember']);
    assert.deepEqual(complete[name]('  CO').map(option => option.label), ['compact', 'core']);
    assert.equal(complete[name]('zzz'), null);
    assert.equal(complete[name]('recall deploy'), null);
    assert.equal(complete[name]('recall '), null); // right after a completion that wants an argument
  });

  test(`${name}: subcommands that need an argument are completed with a trailing space`, () => {
    const byLabel = Object.fromEntries(complete[name]('').map(option => [option.label, option.value]));
    for (const needsArgument of ['recall', 'remember', 'forget', 'core', 'uncore']) assert.equal(byLabel[needsArgument], `${needsArgument} `);
    for (const standalone of ['full', 'compact', 'close', 'activity']) assert.equal(byLabel[standalone], standalone);
  });
}
