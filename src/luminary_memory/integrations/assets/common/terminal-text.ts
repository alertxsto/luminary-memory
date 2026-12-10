// Key matching and width-aware truncation for the pi and omp inspectors.
//
// A plugin that imports a helper from the host's TUI package fails to load when a host
// release drops that export (omp 19.4.9 did). These helpers are small enough to own, so
// the plugins depend on no host package at runtime.

export type InspectorKeyName = 'escape' | 'ctrl+c' | 'tab' | 'right' | 'shift+tab' | 'left' | 'up' | 'down' | 'pageUp' | 'pageDown' | 'enter';

const ESC = '\u001b';
// Plain terminals send the first form; the Kitty keyboard protocol sends the CSI-u form.
const SEQUENCES: Record<InspectorKeyName, RegExp> = {
  escape: /^\u001b(\[27(;1)?u)?$/,
  'ctrl+c': /^(\u0003|\u001b\[99;5u)$/,
  tab: /^(\t|\u001b\[9(;1)?u)$/,
  'shift+tab': /^(\u001b\[Z|\u001b\[9;2u)$/,
  enter: /^(\r|\n|\u001b\[13(;1)?u)$/,
  up: /^\u001b(\[(1;1)?|O)A$/,
  down: /^\u001b(\[(1;1)?|O)B$/,
  right: /^\u001b(\[(1;1)?|O)C$/,
  left: /^\u001b(\[(1;1)?|O)D$/,
  pageUp: /^\u001b\[5(;1)?~$/,
  pageDown: /^\u001b\[6(;1)?~$/,
};

export function matchesKey(data: string, key: InspectorKeyName): boolean {
  return SEQUENCES[key].test(data);
}

const ANSI = /^\u001b(?:\[[0-?]*[ -/]*[@-~]|\][^\u0007\u001b]*(?:\u0007|\u001b\\))/;
const COMBINING = /^\p{M}$/u;

function codePointWidth(char: string): number {
  if (COMBINING.test(char)) return 0;
  const code = char.codePointAt(0)!;
  const wide = (code >= 0x1100 && code <= 0x115f) || (code >= 0x2e80 && code <= 0xa4cf) || (code >= 0xac00 && code <= 0xd7a3)
    || (code >= 0xf900 && code <= 0xfaff) || (code >= 0xfe30 && code <= 0xfe6f) || (code >= 0xff00 && code <= 0xff60)
    || (code >= 0xffe0 && code <= 0xffe6) || (code >= 0x1f300 && code <= 0x1faff) || (code >= 0x20000 && code <= 0x3fffd);
  return wide ? 2 : 1;
}

type Piece = { text: string; columns: number };

function pieces(text: string): Piece[] {
  const out: Piece[] = [];
  for (let i = 0; i < text.length;) {
    const ansi = text[i] === ESC ? ANSI.exec(text.slice(i)) : null;
    const piece = ansi ? { text: ansi[0], columns: 0 } : (() => { const char = String.fromCodePoint(text.codePointAt(i)!); return { text: char, columns: codePointWidth(char) }; })();
    out.push(piece); i += piece.text.length;
  }
  return out;
}

/** Visible columns of `text`: colour codes take none, wide characters take two. */
export function visibleWidth(text: string): number {
  return pieces(text).reduce((sum, piece) => sum + piece.columns, 0);
}

/** Cut `text` to `width` columns, keeping colour codes intact and ending with an ellipsis when cut. */
export function truncateToWidth(text: string, width: number): string {
  const limit = Math.max(0, width);
  const all = pieces(text);
  if (visibleWidth(text) <= limit) return text;
  if (limit === 0) return '';
  let used = 0; let out = '';
  for (const piece of all) {
    if (used + piece.columns > limit - 1) { if (piece.columns) break; }
    used += piece.columns; out += piece.text;
  }
  return out + '\u2026' + (all.some(piece => !piece.columns) ? `${ESC}[0m` : '');
}

/** Terminal height across host releases: `terminal.rows`, `terminal.size().rows`, then stdout, never a throw. */
export function terminalRows(tui: unknown): number {
  const t = (tui as { terminal?: { rows?: unknown; size?: () => { rows?: unknown } } } | undefined)?.terminal;
  let rows: unknown = t?.rows;
  if (typeof rows !== 'number') { try { rows = t?.size?.().rows; } catch { rows = undefined; } }
  if (typeof rows !== 'number') rows = process.stdout.rows;
  return typeof rows === 'number' && rows > 0 ? rows : 24;
}
