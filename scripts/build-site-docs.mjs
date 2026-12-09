// Builds website/js/docs-guides.js from the repository's own markdown, so the website can never
// drift from docs/*.md. The page list lives in website/js/docs-content.js.
//   node scripts/build-site-docs.mjs          write the file
//   node scripts/build-site-docs.mjs --check  fail if the committed file is stale
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { dirname, posix, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = resolve(root, "website/js/docs-guides.js");
const REPO = "https://github.com/alertxsto/luminary-memory/blob/main/";

const sandbox = { window: {} };
vm.runInNewContext(readFileSync(resolve(root, "website/js/docs-content.js"), "utf8"), sandbox);
const docs = sandbox.window.LUMINARY_DOCS;
const idBySource = new Map(docs.map((doc) => [doc.source, doc.id]));

const esc = (text) => String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const slug = (text) => text.toLowerCase().replace(/<[^>]*>/g, "").replace(/[`*_]/g, "").replace(/[^\p{L}\p{N}\s-]/gu, "").trim().replace(/\s+/g, "-");

function href(target, from) {
  if (/^(https?:|mailto:)/i.test(target)) return { url: target, external: true };
  if (target.startsWith("#")) return { url: target, external: false };
  if (/^[a-z][a-z0-9+.-]*:/i.test(target)) return null; // javascript:, data:, ...
  const [path, hash] = target.split("#");
  const resolved = posix.normalize(posix.join(posix.dirname(from), path));
  const id = idBySource.get(resolved);
  if (id) return { url: `docs.html?doc=${id}${hash ? "#" + hash : ""}`, external: false };
  return { url: REPO + resolved + (hash ? "#" + hash : ""), external: true };
}

function inline(text, from) {
  const codes = [];
  let out = text.replace(/`([^`]+)`/g, (_, code) => { codes.push(`<code>${esc(code)}</code>`); return `\u0000${codes.length - 1}\u0000`; });
  out = esc(out);
  out = out.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, alt) => esc(alt)); // images are not rendered on the site
  out = out.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;[^&]*&quot;)?\)/g, (_, label, target) => {
    const link = href(target.replace(/&amp;/g, "&"), from);
    if (!link) return label;
    return `<a href="${esc(link.url)}"${link.external ? ' target="_blank" rel="noopener"' : ""}>${label}</a>`;
  });
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/(^|[\s(])\*([^*\s][^*]*)\*(?=[\s).,;:]|$)/g, "$1<em>$2</em>");
  return out.replace(/\u0000(\d+)\u0000/g, (_, i) => codes[Number(i)]);
}

const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));

/** Markdown -> list of {title, html}; `##` starts a section, anything before it is "Overview". */
function convert(markdown, from) {
  const lines = markdown.replace(/<!--[\s\S]*?-->/g, "").replace(/\r\n?/g, "\n").split("\n");
  const sections = [];
  let current = { title: "Overview", id: "overview", html: [] };
  const push = (html) => current.html.push(html);
  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    let m;
    if ((m = /^```\s*([\w+-]*)/.exec(line))) {
      const body = [];
      for (i++; i < lines.length && !/^```\s*$/.test(lines[i]); i++) body.push(lines[i]);
      i++;
      const code = body.join("\n");
      push(`<div class="reader-code"><div class="reader-code-head"><span class="reader-code-label">${esc(m[1] || "text")}</span><button class="reader-code-copy" type="button" aria-label="Copy code">Copy</button></div><pre tabindex="0"><code>${esc(code)}</code></pre></div>`);
    } else if ((m = /^(#{1,4})\s+(.*?)\s*#*\s*$/.exec(line))) {
      const level = m[1].length;
      i++;
      if (level === 1) continue; // the page title is rendered by the reader
      if (level === 2) {
        if (current.html.length) sections.push(current);
        current = { title: m[2].replace(/[`*]/g, ""), id: slug(m[2]), html: [] };
      } else push(`<h${level} id="${slug(m[2])}">${inline(m[2], from)}</h${level}>`);
    } else if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1] || "")) {
      const head = cells(line);
      const rows = [];
      for (i += 2; i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i]); i++) rows.push(cells(lines[i]));
      push(`<div class="reader-table-wrap" tabindex="0" role="region" aria-label="Table"><table class="reader-table"><thead><tr>${head.map((c) => `<th scope="col">${inline(c, from)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${head.map((_, k) => `<td>${inline(r[k] ?? "", from)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
    } else if (/^\s*([-*+]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const items = [];
      for (; i < lines.length && (/^\s*([-*+]|\d+\.)\s+/.test(lines[i]) || (/^\s+\S/.test(lines[i]) && items.length)); i++) {
        const item = /^(\s*)([-*+]|\d+\.)\s+(.*)$/.exec(lines[i]);
        if (item && item[1].length < 2) items.push(item[3]);
        else items[items.length - 1] += " " + lines[i].trim().replace(/^([-*+]|\d+\.)\s+/, "");
      }
      push(`<${ordered ? "ol" : "ul"}>${items.map((t) => `<li>${inline(t, from)}</li>`).join("")}</${ordered ? "ol" : "ul"}>`);
    } else if (/^>\s?/.test(line)) {
      const quote = [];
      for (; i < lines.length && /^>\s?/.test(lines[i]); i++) quote.push(lines[i].replace(/^>\s?/, ""));
      push(`<aside class="reader-callout reader-callout-note"><p>${inline(quote.join(" "), from)}</p></aside>`);
    } else if (/^\s*([-*_])\1{2,}\s*$/.test(line)) { i++; }
    else if (!line.trim()) { i++; }
    else {
      const para = [];
      for (; i < lines.length && lines[i].trim() && !/^(```|#{1,4}\s|>|\s*([-*+]|\d+\.)\s+)/.test(lines[i]) && !/^\s*\|.*\|\s*$/.test(lines[i]); i++) para.push(lines[i].trim());
      push(`<p>${inline(para.join(" "), from)}</p>`);
    }
  }
  if (current.html.length) sections.push(current);
  const seen = new Set();
  return sections.map((s) => {
    let id = s.id || "section", n = 2;
    while (seen.has(id)) id = `${s.id}-${n++}`;
    seen.add(id);
    return { title: s.title, id, html: s.html.join("") };
  });
}

const guides = {};
for (const doc of docs) {
  const file = resolve(root, doc.source);
  if (!doc.source.endsWith(".md") || !existsSync(file)) throw new Error(`${doc.id}: ${doc.source} is not a markdown file in the repository`);
  guides[doc.id] = { sections: convert(readFileSync(file, "utf8"), doc.source) };
}

const output = `// Generated by scripts/build-site-docs.mjs from the repository's markdown. Do not edit.
window.LUMINARY_GUIDES = ${JSON.stringify(guides)};
`;
if (process.argv.includes("--check")) {
  if (!existsSync(OUT) || readFileSync(OUT, "utf8") !== output) {
    console.error("website/js/docs-guides.js is stale: run `node scripts/build-site-docs.mjs`");
    process.exit(1);
  }
} else {
  writeFileSync(OUT, output);
  console.log(`Wrote ${Object.keys(guides).length} guides to website/js/docs-guides.js`);
}
