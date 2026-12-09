(function () {
  "use strict";

  // The page list. Page bodies are generated from each `source` file by
  // scripts/build-site-docs.mjs, so the site cannot drift from the repository docs.
  var root = "docs.html?doc=";
  var groups = {
    start: "Start",
    concepts: "How it works",
    reference: "Reference",
    integrate: "Agents",
    project: "Project"
  };
  var docs = [
    { id: "quickstart", category: "start", title: "Quickstart", source: "docs/quickstart.md",
      blurb: "Install Luminary, store a first fact, and recall it. Five minutes, nothing to host." },
    { id: "install", category: "start", title: "Install on your agent", source: "docs/install.md",
      blurb: "One command per harness: Hermes, OpenCode, pi and omp. Covers upgrades, checks and removal." },
    { id: "architecture", category: "concepts", title: "Architecture", source: "docs/architecture.md",
      blurb: "How a turn flows: core memory, on-demand recall, evidence checks, and what stays out of your context window." },
    { id: "recall", category: "concepts", title: "Recall", source: "docs/recall.md",
      blurb: "Four retrieval strategies, abstention, deduplication and token budgets, and why a recalled memory enters context once." },
    { id: "lifecycle", category: "concepts", title: "Lifecycle", source: "docs/lifecycle.md",
      blurb: "Cleanup, consolidation, importance and pruning, so a store that grows for years stays useful." },
    { id: "api", category: "reference", title: "Python API", source: "docs/api.md",
      blurb: "MemoryClient methods, evidence fields, recall results, scope and export." },
    { id: "cli", category: "reference", title: "CLI", source: "docs/cli.md",
      blurb: "Every luminary-memory command, with the flags that matter." },
    { id: "config", category: "reference", title: "Configuration", source: "docs/config-reference.md",
      blurb: "Every setting, its environment variable and its default, including memory scope and LLM curation." },
    { id: "backends", category: "reference", title: "Backends", source: "docs/backends.md",
      blurb: "SQLite by default; Postgres with pgvector when you need a shared server." },
    { id: "agent-tools", category: "reference", title: "Agent tools", source: "docs/agent-tools.md",
      blurb: "The recall, remember and forget tools your agent calls, and what each is allowed to do." },
    { id: "agent-integrations", category: "integrate", title: "OpenCode, pi and omp", source: "docs/agent-integrations.md",
      blurb: "The native extensions: install, the inspector UI, hooks, settings and upgrade behavior." },
    { id: "hermes", category: "integrate", title: "Hermes provider", source: "docs/hermes-integration.md",
      blurb: "Use Luminary as Hermes's memory provider instead of MEMORY.md, with its dashboard and curation." },
    { id: "hermes-kit", category: "integrate", title: "Hermes install kit", source: "hermes/README.md",
      blurb: "The two-command Hermes install, the optional activity hook, and runtime selection." },
    { id: "debugging", category: "project", title: "Debugging", source: "docs/debugging-v0.2.17.md",
      blurb: "Trace missing recall, scope leaks and provider startup problems." },
    { id: "benchmarks", category: "project", title: "Benchmarks", source: "benchmarks/README.md",
      blurb: "How recall quality and latency are measured, and what the numbers do and do not claim." },
    { id: "security", category: "project", title: "Security", source: "SECURITY.md",
      blurb: "Where your data lives, what can touch the network, and how to report a problem." },
    { id: "project", category: "project", title: "Contributing", source: "CONTRIBUTING.md",
      blurb: "How to build, test and propose a change." }
  ];

  window.LUMINARY_DOC_GROUPS = groups;
  window.LUMINARY_DOCS = docs.map(function (doc) {
    doc.href = root + encodeURIComponent(doc.id);
    return doc;
  });
}());
