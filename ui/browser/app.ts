import { InspectorController } from '../../src/luminary_memory/integrations/assets/common/console-controller.js';
import { TABS, type ConsoleResult, type ConsoleTransport } from '../../src/luminary_memory/integrations/assets/common/console-contract.js';
import { inspectorActions, inspectorRows, inspectorContextLine, runInspectorAction, type NativeDialogs, type InspectorRow } from '../../src/luminary_memory/integrations/assets/common/console-actions.js';

const tabs = document.querySelector<HTMLElement>('#tabs')!;
const view = document.querySelector<HTMLElement>('#view')!;
const toolbar = document.querySelector<HTMLElement>('#toolbar')!;
const connection = document.querySelector<HTMLElement>('#connection')!;
const modal = document.querySelector<HTMLDialogElement>('#dialog')!;
let csrf = sessionStorage.getItem('luminary-inspector-csrf') || '';
let selected: InspectorRow | undefined;
let controller: InspectorController;
let permissionSnapshot: { rows: InspectorRow[]; epoch?: string; policy?: number; selection?: string } | undefined;
let overviewVersion = 0;

function element<K extends keyof HTMLElementTagNameMap>(tag: K, text?: string, className?: string) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function button(text: string, action: () => unknown, primary = false) {
  const node = element('button', text, primary ? 'primary' : '');
  node.type = 'button';
  node.addEventListener('click', () => { Promise.resolve(action()).catch(() => {
    connection.textContent = 'Operation unavailable. No successful change is claimed; inspect Activity before retrying.';
  }); });
  return node;
}
async function json<T = unknown>(path: string, body: unknown): Promise<T> {
  const response = await fetch(path, { method: 'POST', headers: {
    'Content-Type': 'application/json', 'X-Luminary-CSRF': csrf,
  }, body: JSON.stringify(body), credentials: 'same-origin' });
  if (!response.ok) throw new Error('Authenticated inspector request failed');
  return response.json();
}
function dialog<T>(title: string, content: HTMLElement, choices: { label: string; value: T; primary?: boolean }[], cancelled: T): Promise<T> {
  const { promise, resolve } = Promise.withResolvers<T>();
  document.querySelector('#dialog-title')!.textContent = title;
  document.querySelector('#dialog-body')!.replaceChildren(content);
  const actions = document.querySelector('#dialog-actions')!;
  const cancel = (event: Event) => { event.preventDefault(); finish(cancelled); };
  const finish = (value: T) => { modal.removeEventListener('cancel', cancel); modal.close(); resolve(value); };
  actions.replaceChildren(...choices.map(choice => button(choice.label, () => finish(choice.value), choice.primary)));
  modal.addEventListener('cancel', cancel);
  modal.showModal();
  return promise;
}
const dialogs: NativeDialogs = {
  async input(title, value) {
    const input = element('textarea'); input.value = value || ''; input.setAttribute('aria-label', title);
    const answer = await dialog(title, input, [{ label: 'Cancel', value: false }, { label: 'Continue', value: true, primary: true }], false);
    return answer ? input.value : undefined;
  },
  async select(title, choices) {
    const select = element('select'); select.setAttribute('aria-label', title);
    for (const choice of choices) { const option = element('option', choice); option.value = choice; select.append(option); }
    const answer = await dialog(title, select, [{ label: 'Cancel', value: false }, { label: 'Select', value: true, primary: true }], false);
    return answer ? select.value : undefined;
  },
  confirm: (title, message) => dialog(title, element('pre', message), [{ label: 'Cancel', value: false }, { label: 'Confirm', value: true, primary: true }], false),
  async show(title, message) { await dialog(title, element('pre', message), [{ label: 'Close', value: true }], true); },
};

async function transfer(direction: 'import' | 'export') {
  const epoch = controller.contextVersion;
  let assignLegacy = false;
  if (direction === 'import') {
    const choice = await dialogs.select('Import partial-owner records?', ['Do not assign legacy owners', 'Assign missing ownership to this native owner']);
    if (!choice || !controller.activeContext || controller.contextVersion !== epoch) return;
    assignLegacy = choice === 'Assign missing ownership to this native owner';
  }
  let body: Blob | string = '';
  if (direction === 'import') {
    const input = element('input'); input.type = 'file'; input.accept = '.json,application/json';
    input.setAttribute('aria-label', 'Memory-record export file');
    if (!await dialog('Select a memory-record file', input, [{ label: 'Cancel', value: false }, { label: 'Preview import', value: true, primary: true }], false)) return;
    const file = input.files?.[0]; if (!file) return;
    if (file.size > 4 * 1024 * 1024) { await dialogs.show('File too large', 'Transfer accepts at most 4 MiB; no file was uploaded.'); return; }
    body = file;
  }
  if (!controller.activeContext || controller.contextVersion !== epoch) return;
  const response = await fetch('/api/file?mode=' + (direction === 'import' ? 'read' : 'write'), {
    method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/octet-stream', 'X-Luminary-CSRF': csrf }, body,
  });
  if (!response.ok) throw new Error('File selection failed');
  const registered = await response.json() as ConsoleResult;
  const handle = registered.data?.file_handle;
  if (!controller.activeContext || controller.contextVersion !== epoch) return;
  if (registered.status !== 'ok' || typeof handle !== 'string') { await dialogs.show('File unavailable', registered.error?.message || registered.status); return; }
  await controller.preview('transfer_preview', { direction, file_handle: handle, ...(assignLegacy ? { assign_legacy: true } : {}) }, 'transfer_commit');
  const result = await controller.commit(preview => dialogs.confirm('Confirm data transfer', JSON.stringify(preview, null, 2)));
  if (direction === 'export' && result?.status === 'ok') {
    const downloaded = await fetch('/api/download/' + encodeURIComponent(handle), { headers: { 'X-Luminary-CSRF': csrf }, credentials: 'same-origin' });
    if (!downloaded.ok) throw new Error('Export was not downloadable');
    const url = URL.createObjectURL(await downloaded.blob());
    const anchor = element('a'); anchor.href = url; anchor.download = 'luminary-memories.json'; anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
async function loadCompact() {
  const version = ++overviewVersion, selection = controller.selectionHandle;
  permissionSnapshot = undefined;
  const result = await controller.execute('browse', { view: 'memories', limit: 5 });
  if (!result || !controller.activeContext || version !== overviewVersion ||
      !document.body.classList.contains('compact') || selection !== controller.selectionHandle ||
      (result.status !== 'ok' && result.status !== 'empty')) return;
  const items = result.data?.items;
  if (Array.isArray(items)) permissionSnapshot = { rows: items as InspectorRow[], epoch: result.context_epoch, policy: result.policy_revision, selection };
  await controller.selectTab('activity');
}
async function action(name: string, row?: InspectorRow) {
  if (name === 'Refresh' && document.body.classList.contains('compact')) await loadCompact();
  else if (name === 'Import records' || name === 'Export records') await transfer(name === 'Import records' ? 'import' : 'export');
  else {
    await runInspectorAction(controller, dialogs, name, row);
    if (name === 'Select project' && document.body.classList.contains('compact')) await loadCompact();
  }
}
function fields(values: Record<string, unknown>) {
  const list = element('dl', undefined, 'fields');
  for (const [name, value] of Object.entries(values)) {
    list.append(element('dt', name.replaceAll('_', ' ')), element('dd', typeof value === 'string' ? value : JSON.stringify(value)));
  }
  return list;
}

const SETTING_LABELS: Record<string, string> = {
  scope_mode: 'Memory scope', ingest_llm: 'Model curation', llm_base_url: 'Endpoint', llm_model: 'Model',
  token_budget: 'Token budget', max_memories: 'Memory limit',
};
const FORM_KEYS = Object.keys(SETTING_LABELS);
const shown = (value: unknown) => value === '' || value === undefined || value === null ? 'unset' : String(value);
function control<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: Record<string, string>) {
  const node = element(tag); for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value); return node;
}
function group(title: string, hint: string, ...body: HTMLElement[]) {
  const section = element('section', undefined, 'setting-group');
  const head = element('div', undefined, 'setting-head'); head.append(element('h2', title), element('p', hint, 'hint'));
  const controls = element('div', undefined, 'setting-controls'); controls.append(...body);
  section.append(head, controls); return section;
}
function renderSettingsForm(data: Record<string, unknown>) {
  const values = (data.values ?? {}) as Record<string, unknown>;
  const editable = new Set(Array.isArray(data.editable) ? data.editable.filter((key): key is string => typeof key === 'string') : []);
  const readiness = (data.readiness ?? {}) as Record<string, unknown>;
  const secrets = (data.secret_presence ?? {}) as Record<string, boolean>;
  const overridden = new Set(Array.isArray(readiness.overridden_by_environment) ? readiness.overridden_by_environment as string[] : []);
  const pending: Record<string, unknown> = {};
  const form = element('div', undefined, 'settings');
  const status = element('span', 'No unsaved changes', 'save-status');
  const saveButton = button('Review and save', () => save(), true); saveButton.disabled = true;
  const discard = button('Discard', () => render()); discard.hidden = true;
  const update = () => {
    const count = Object.keys(pending).length;
    status.textContent = count ? `${count} unsaved ${count === 1 ? 'change' : 'changes'}` : 'No unsaved changes';
    saveButton.disabled = !count; discard.hidden = !count; bar.classList.toggle('dirty', count > 0);
  };
  const set = (key: string, value: unknown) => { if (value === values[key] || (value === '' && !values[key])) delete pending[key]; else pending[key] = value; update(); };
  const note = (key: string): HTMLElement[] => overridden.has(key) ? [element('p', 'The process environment sets this and overrides the saved value.', 'notice warning')] : [];

  if (editable.has('scope_mode')) {
    const current = String(values.scope_mode ?? 'isolated');
    const options = [
      ['isolated', 'Isolated', 'Each workspace and agent keeps its own memory. Nothing leaks between projects.'],
      ['user', 'Shared across my agents', 'One memory per user. Every agent and workspace you use sees the same facts. Other users stay separate.'],
    ];
    const choices = element('div', undefined, 'choice-cards'); choices.setAttribute('role', 'radiogroup'); choices.setAttribute('aria-label', 'Memory scope');
    for (const [value, title, text] of options) {
      const card = element('label', undefined, 'choice');
      const radio = control('input', { type: 'radio', name: 'scope_mode', value }) as HTMLInputElement; radio.checked = value === current;
      radio.addEventListener('change', () => set('scope_mode', value));
      const body = element('span', undefined, 'choice-body'); body.append(element('strong', title), element('span', text));
      card.append(radio, body); choices.append(card);
    }
    form.append(group('Where memory is shared', 'Decide whether each project is its own island or all your agents read one memory. Memories already written stay stored if you switch back.', choices, ...note('scope_mode')));
  }

  if (editable.has('ingest_llm')) {
    const toggle = element('label', undefined, 'switch');
    const box = control('input', { type: 'checkbox', role: 'switch' }) as HTMLInputElement; box.checked = values.ingest_llm === true;
    const privacy = element('p', undefined, 'notice privacy');
    privacy.append(element('strong', 'Privacy. '), document.createTextNode('With this on, the text of your conversation turns is sent to the model\'s provider, which may be a third party, and counts against its quota. Turning it off keeps curation fully local.'));
    privacy.hidden = !box.checked;
    box.addEventListener('change', () => { privacy.hidden = !box.checked; set('ingest_llm', box.checked); });
    toggle.append(box, element('span', undefined, 'track'), element('span', 'Let a model decide what is worth remembering', 'switch-text'));
    const parts: HTMLElement[] = [toggle, privacy];
    for (const [key, label, hint, type] of [
      ['llm_base_url', 'Endpoint', 'An OpenAI-compatible base URL. Leave empty to use your agent\'s own model where it supports that (Hermes does).', 'url'],
      ['llm_model', 'Model', 'Only needed together with an endpoint.', 'text'],
    ] as const) {
      if (!editable.has(key)) continue;
      const input = control('input', { type, spellcheck: 'false', autocomplete: 'off', placeholder: key === 'llm_base_url' ? 'https://…' : 'model id' }) as HTMLInputElement;
      input.value = String(values[key] ?? ''); input.addEventListener('input', () => set(key, input.value.trim()));
      const wrap = element('label', undefined, 'field'); wrap.append(element('span', label, 'field-label'), input, element('span', hint, 'field-hint'));
      parts.push(wrap, ...note(key));
    }
    const key = element('p', undefined, 'key-line');
    key.append(element('span', secrets.llm_api_key ? 'API key set' : 'No API key', secrets.llm_api_key ? 'pill ok' : 'pill'), document.createTextNode(' The key is never shown or edited here. Set LUMINARY_LLM_API_KEY in your environment.'));
    parts.push(key);
    form.append(group('Memory curation', 'A model can turn raw turns into clean, durable facts. It is off by default.', ...parts));
  }

  const limits = (['token_budget', 'max_memories'] as const).filter(key => editable.has(key));
  if (limits.length) {
    const rows: HTMLElement[] = [];
    for (const key of limits) {
      const input = control('input', { type: 'number', min: '1', inputmode: 'numeric' }) as HTMLInputElement; input.value = String(values[key] ?? '');
      input.addEventListener('input', () => set(key, input.value === '' ? values[key] : Number(input.value)));
      const wrap = element('label', undefined, 'field narrow');
      wrap.append(element('span', SETTING_LABELS[key], 'field-label'), input, element('span', key === 'token_budget' ? 'The most tokens recalled memory may add to one prompt.' : 'Oldest, least important memories are pruned past this count.', 'field-hint'));
      rows.push(wrap);
    }
    form.append(group('Recall limits', 'Keep the prompt small and the store bounded.', ...rows));
  }

  const bar = element('div', undefined, 'save-bar'); bar.append(status, discard, saveButton);
  async function save() {
    const changes = { ...pending };
    const review = element('div', undefined, 'review');
    const list = element('ul'); for (const [key, value] of Object.entries(changes)) list.append(element('li', `${SETTING_LABELS[key] ?? key}: ${shown(values[key])} → ${shown(value)}`));
    review.append(list);
    if (changes.ingest_llm === true || (values.ingest_llm === true && changes.llm_base_url)) review.append(element('p', 'Conversation text will be sent to the configured model provider.', 'notice privacy'));
    if (!await dialog('Save these settings?', review, [{ label: 'Cancel', value: false }, { label: 'Save settings', value: true, primary: true }], false)) return;
    await controller.preview('preview_change', { kind: 'set_settings', changes, expected_revision: data.revision }, 'set_settings');
    if (!controller.state.preview) return;
    const result = await controller.commit(async () => true);
    if (result?.status === 'ok') await controller.load();
  }
  form.append(bar);
  return { form };
}
function render() {
  const state = controller.state;
  const compact = document.body.classList.contains('compact');
  connection.textContent = `${state.busy ? 'Loading' : state.status} · ${controller.selectionHandle ? 'Explicit shared project' : 'Own native project'} · policy ${state.policy_revision ?? '—'} · ${state.as_of || ''}${state.error ? ' · ' + state.error : ''}`;
  for (const node of tabs.querySelectorAll<HTMLButtonElement>('button')) {
    const active = node.dataset.tab === state.tab;
    node.setAttribute('aria-selected', String(active)); node.tabIndex = active ? 0 : -1;
  }
  const covered = state.tab === 'settings' && Array.isArray(state.data.editable) && state.data.editable.length > 0 && state.data.editable.every((key: unknown) => typeof key === 'string' && FORM_KEYS.includes(key));
  toolbar.replaceChildren(...inspectorActions(controller, selected).filter(name => name !== 'View projection' && !(covered && name === 'Change setting')).map(name => button(name, () => action(name, selected))));
  view.replaceChildren();
  if (state.error) view.append(element('p', state.error, 'notice warning'));
  const data = state.data;
  if (data.native_context) view.append(element('p', inspectorContextLine(controller), 'muted'));
  if (compact && permissionSnapshot && permissionSnapshot.epoch === state.context_epoch &&
      permissionSnapshot.policy === state.policy_revision && permissionSnapshot.selection === controller.selectionHandle) {
    const permissions = element('section', undefined, 'record');
    permissions.setAttribute('aria-label', 'Permissions on visible records');
    permissions.append(element('h2', 'Permissions on visible records'));
    for (const row of permissionSnapshot.rows) permissions.append(element('p', `#${row.id}: read ${row.permissions?.read ? '✓' : '—'} · contribute ${row.permissions?.contribute ? '✓' : '—'} · edit ${row.permissions?.edit ? '✓' : '—'} · retract ${row.permissions?.retract ? '✓' : '—'}`));
    view.append(permissions);
  }
  if (data.gap === true) view.append(element('p', 'Activity history is incomplete. Refresh to load a new snapshot.', 'notice warning'));
  else if (data.replayed === true) view.append(element('p', `${Array.isArray(data.items) && data.items.length ? 'Showing new activity only.' : 'No new activity since the checkpoint.'} Refresh loads recent history.`, 'notice'));
  if (state.tab === 'summary' && data.totals && typeof data.totals === 'object') {
    const metrics = element('div', undefined, 'metrics');
    for (const [name, value] of Object.entries(data.totals)) { const card = element('div', undefined, 'metric'); card.append(element('strong', String(value)), element('span', name)); metrics.append(card); }
    view.append(metrics, element('p', String(data.count_basis || ''), 'muted'));
    if (data.time_range && typeof data.time_range === 'object') {
      const panel = element('section', undefined, 'record');
      panel.append(element('h2', 'Stored timestamp bounds (UTC)'), fields(data.time_range as Record<string, unknown>));
      view.append(panel);
    }
  }
  if (state.tab === 'settings') {
    const settings = renderSettingsForm(data);
    if (settings.form.querySelector('.setting-group')) view.append(settings.form);
    for (const key of ['values', 'secret_presence', 'readiness']) if (data[key] && typeof data[key] === 'object') {
      const panel = element('details', undefined, 'record status'); panel.open = key !== 'values' || !settings.form.querySelector('.setting-group');
      panel.append(element('summary', key === 'values' ? 'Current configuration' : key === 'secret_presence' ? 'Secrets' : 'Readiness and diagnostics'), fields(data[key] as Record<string, unknown>)); view.append(panel);
    }
  }
  if (state.tab === 'relations' && data.label) view.append(element('p', String(data.label), 'notice'));
  if (state.tab === 'sharing') view.append(element('p', 'Select a project explicitly. Read, contribute, edit and retract are separate rights; matching paths do not establish sharing.', 'notice'));
  if (state.tab === 'transfer') view.append(element('p', 'Memory-record transfer is not a full backup of evidence, episodes, audit, settings or grants. Every transfer shows a preview before confirmation.', 'notice'));
  const rows = inspectorRows(controller);
  for (let index = 0, count = compact ? Math.min(rows.length, 5) : rows.length; index < count; index++) {
    const row = rows[index];
    const card = element('article', undefined, 'record');
    card.append(element('h3', row.kind === 'native_recall' ? 'Recall activity' : row.kind === 'hermes_operation' ? 'Hermes activity' : row.id !== undefined ? `Memory #${row.id} · ${row.status ?? ''} · revision ${row.revision ?? '—'}` : String(row.kind ?? row.label ?? row.event_id ?? 'Record')));
    if (row.operation && typeof row.operation === 'object') {
      const operation = row.operation as Record<string, unknown>;
      card.append(element('p', String(operation.summary)),
        element('small', `Source ${row.source ?? 'unknown'} · session ${operation.session_id ?? 'unknown'} · operation ${operation.id} · ${row.created_at ?? ''}`));
    }
    if (row.content) card.append(element('p', String(row.content)));
    else if (row.source && row.target) card.append(element('p', `${row.source} → ${row.target} · ${row.kind || 'co-occurrence'}`));
    else if (!row.operation) card.append(fields(row));
    if (row.permissions) card.append(element('small', 'Allowed: ' + Object.keys(row.permissions).filter(key => row.permissions?.[key]).join(', ')));
    const actions = element('div', undefined, 'record-actions');
    actions.append(button('Actions', async () => {
      selected = row;
      const choice = await dialogs.select('Record actions', inspectorActions(controller, row));
      if (choice) await action(choice, row);
    }));
    if (row.id !== undefined) actions.append(button('Inspect', () => controller.detail(row.id!)));
    card.append(actions); view.append(card);
  }
  for (const key of ['evidence', 'claims', 'lineage', 'episodes', 'issues']) {
    const value = data[key];
    if (Array.isArray(value) && value.length) { const section = element('details', undefined, 'record'); section.append(element('summary', key), element('pre', JSON.stringify(value, null, 2))); view.append(section); }
  }
  if (data.audit === 'committed') {
    const receipt = element('article', undefined, 'record');
    receipt.setAttribute('aria-label', 'Operation receipt');
    receipt.append(element('h2', 'Confirmed operation committed'));
    if (typeof data.stored === 'number') receipt.append(element('p', `${data.stored} saved · ${data.duplicates ?? 0} duplicates skipped.`));
    if (typeof data.memory_id === 'number') receipt.append(element('p', `Memory #${data.memory_id} · revision ${data.revision ?? '—'}`), button('Inspect memory', () => controller.detail(data.memory_id as number)));
    if (data.coverage) receipt.append(element('p', String(data.coverage)));
    view.append(receipt);
  }
  if (typeof data.text === 'string') { const answer = element('article', undefined, 'record'); answer.append(element('h2', 'AI explanation · untrusted interpretation'), element('p', data.text), fields({ references: data.references, model: data.model, usage: data.usage, cost: data.cost })); view.append(answer); }
  if (!view.children.length) view.append(element('p', state.busy ? 'Loading authorized data…' : 'No records in this authorized view.', 'notice'));
}

async function start() {
  const params = new URLSearchParams(location.hash.slice(1));
  const token = params.get('token'); history.replaceState(null, '', location.pathname);
  if (token) { const response = await json<{ csrf_token: string }>('/api/bootstrap', { token }); csrf = response.csrf_token; sessionStorage.setItem('luminary-inspector-csrf', csrf); }
  if (!csrf) throw new Error('Launch the companion again for a one-use owner sign-in link.');
  const transport: ConsoleTransport = {
    async request(request, signal) {
      const response = await fetch('/api/request', { method: 'POST', credentials: 'same-origin', signal,
        headers: { 'Content-Type': 'application/json', 'X-Luminary-CSRF': csrf }, body: JSON.stringify(request) });
      if (!response.ok) throw new Error('Inspector session unavailable');
      return response.json();
    },
    confirm: preview_id => json<ConsoleResult>('/api/confirm', { preview_id }),
  };
  controller = new InspectorController(transport);
  for (const tab of TABS) { const node = button(tab.label, async () => { selected = undefined; await controller.selectTab(tab.id); }); node.dataset.tab = tab.id; node.setAttribute('role', 'tab'); tabs.append(node); }
  tabs.addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault(); const current = TABS.findIndex(tab => tab.id === controller.state.tab);
    const index = event.key === 'Home' ? 0 : event.key === 'End' ? TABS.length - 1 : (current + (event.key === 'ArrowRight' ? 1 : -1) + TABS.length) % TABS.length;
    const tab = tabs.querySelector<HTMLButtonElement>(`[data-tab="${TABS[index].id}"]`)!; tab.click(); tab.focus();
  });
  controller.subscribe(render);
  document.querySelector('#compact')!.addEventListener('click', () => {
    const compact = document.body.classList.toggle('compact');
    document.querySelector('#compact')!.textContent = compact ? 'Full inspector' : 'Compact view';
    if (compact) void loadCompact();
    else { overviewVersion++; permissionSnapshot = undefined; void controller.selectTab('memories'); }
  });
  document.querySelector('#signout')!.addEventListener('click', async () => {
    await json('/api/sign-out', {}); sessionStorage.removeItem('luminary-inspector-csrf'); controller.dispose();
    view.replaceChildren(element('p', 'Signed out. Launch the companion again to inspect memory.', 'notice')); tabs.replaceChildren(); toolbar.replaceChildren();
  });
  window.addEventListener('pagehide', () => controller.dispose(), { once: true });
  await controller.load();
}
start().catch(error => { connection.textContent = error instanceof Error ? error.message : 'Inspector unavailable'; });
