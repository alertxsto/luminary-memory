(function () {
  "use strict";
  // Live repository facts from GitHub's public API (no token, nothing of yours is sent).
  // Cached for ten minutes so a visitor never burns the 60 requests per hour limit.
  var card = document.querySelector("[data-github]");
  if (!card) return;
  var repo = card.getAttribute("data-github");
  var KEY = "luminary-github";

  function set(name, value) {
    var node = card.querySelector('[data-gh="' + name + '"]');
    if (node && value !== undefined && value !== null && value !== "") node.textContent = value;
  }
  function ago(iso) {
    var seconds = (new Date(iso).getTime() - Date.now()) / 1000;
    var steps = [["year", 31536000], ["month", 2592000], ["day", 86400], ["hour", 3600], ["minute", 60]];
    var format = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
    for (var i = 0; i < steps.length; i++) {
      if (Math.abs(seconds) >= steps[i][1]) return format.format(Math.round(seconds / steps[i][1]), steps[i][0]);
    }
    return "just now";
  }
  var COLORS = ["var(--accent)", "var(--moon)", "#4f7bb3", "#b9c6d8", "#8f845a", "#6b8299", "#a3b4c9"];
  function render(data) {
    set("stars", data.stars);
    set("forks", data.forks);
    set("issues", data.issues);
    set("release", data.release);
    set("license", data.license);
    if (data.description) set("description", data.description);
    var langs = data.languages && Object.keys(data.languages);
    var wrap = card.querySelector(".gh-langs");
    if (wrap && langs && langs.length) {
      var total = langs.reduce(function (sum, name) { return sum + data.languages[name]; }, 0);
      var bar = card.querySelector("[data-gh-langbar]"), legend = card.querySelector("[data-gh-legend]");
      bar.textContent = ""; legend.textContent = "";
      langs.slice(0, 6).forEach(function (name, index) {
        var share = data.languages[name] / total * 100;
        var segment = document.createElement("span");
        segment.style.flex = String(share); segment.style.background = COLORS[index % COLORS.length]; segment.title = name;
        bar.appendChild(segment);
        var item = document.createElement("li");
        var dot = document.createElement("i"); dot.style.background = COLORS[index % COLORS.length];
        var share_text = document.createElement("b"); share_text.textContent = share.toFixed(1) + "%";
        item.append(dot, document.createTextNode(name + " "), share_text);
        legend.appendChild(item);
      });
      wrap.hidden = false;
    }
    var list = card.querySelector("[data-gh-commits]");
    if (list && data.commits && data.commits.length) {
      list.textContent = "";
      data.commits.forEach(function (commit) {
        var row = document.createElement("li");
        var sha = document.createElement("span"); sha.className = "sha"; sha.textContent = commit.sha;
        var msg = document.createElement("span"); msg.className = "msg"; msg.textContent = commit.message; msg.title = commit.message;
        var when = document.createElement("span"); when.className = "when"; when.textContent = ago(commit.date);
        row.append(sha, msg, when);
        list.appendChild(row);
      });
    }
  }
  function get(url, signal) {
    return fetch(url, { signal: signal, headers: { Accept: "application/vnd.github+json" } }).then(function (response) {
      if (!response.ok) throw new Error(String(response.status));
      return response.json();
    });
  }

  try {
    var cached = JSON.parse(window.sessionStorage.getItem(KEY) || "null");
    if (cached && Date.now() - cached.at < 600000) { render(cached.data); return; }
  } catch (_) { /* sessionStorage is optional */ }

  var controller = "AbortController" in window ? new AbortController() : null;
  var timer = window.setTimeout(function () { if (controller) controller.abort(); }, 6000);
  var signal = controller ? controller.signal : undefined;
  var base = "https://api.github.com/repos/" + repo;
  var optional = function (promise) { return promise.catch(function () { return null; }); };
  Promise.all([
    get(base, signal),
    optional(get(base + "/releases/latest", signal)),
    optional(get(base + "/languages", signal)),
    optional(get(base + "/commits?per_page=6", signal))
  ]).then(function (results) {
    var info = results[0], release = results[1], languages = results[2], commits = results[3];
    var data = {
      stars: info.stargazers_count, forks: info.forks_count, issues: info.open_issues_count,
      license: info.license && info.license.spdx_id, description: info.description,
      release: release && release.tag_name, languages: languages,
      commits: (commits || []).map(function (item) {
        return { sha: item.sha.slice(0, 7), message: item.commit.message.split("\n")[0], date: item.commit.author.date };
      })
    };
    render(data);
    try { window.sessionStorage.setItem(KEY, JSON.stringify({ at: Date.now(), data: data })); } catch (_) {}
  }).catch(function () {
    set("stars", "–");
  }).then(function () { window.clearTimeout(timer); });
}());
