/* Demake Everything — dependency-free client-side wiki search.
 * Exposes window.dmkSearchWiki(index, query) and wires every
 * [data-wiki-search] container found on the page.  The emulator never depends
 * on this script: a failed index fetch only updates the live status element.
 */
"use strict";

(function () {
  function searchWiki(index, query) {
    const raw = typeof query === "string" ? query.trim().toLowerCase() : "";
    if (!raw || !Array.isArray(index)) return [];
    const tokens = [];
    for (const token of raw.split(/\s+/)) {
      if (token && !tokens.includes(token)) tokens.push(token);
    }
    if (!tokens.length) return [];

    const scored = [];
    for (const entry of index) {
      if (!entry || typeof entry !== "object") continue;
      const title = String(entry.title || "").toLowerCase();
      const keywords = Array.isArray(entry.keywords)
        ? entry.keywords.map((word) => String(word)).join(" ").toLowerCase()
        : "";
      const text = String(entry.text || "").toLowerCase();
      let score = 0;
      let matchesAll = true;
      for (const token of tokens) {
        if (!title.includes(token) && !keywords.includes(token) && !text.includes(token)) {
          matchesAll = false;
          break;
        }
        if (title.includes(token)) score += 10;
        if (keywords.includes(token)) score += 5;
        if (text.includes(token)) score += 1;
      }
      if (matchesAll) scored.push({ entry, score });
    }
    scored.sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      const left = String(a.entry.title || "");
      const right = String(b.entry.title || "");
      if (left < right) return -1;
      if (left > right) return 1;
      const aId = String(a.entry.id || "");
      const bId = String(b.entry.id || "");
      return aId < bId ? -1 : aId > bId ? 1 : 0;
    });
    return scored.slice(0, 20).map((item) => item.entry);
  }

  window.dmkSearchWiki = searchWiki;

  function wireContainer(container) {
    const indexUrl = container.getAttribute("data-index-url") || "search-index.json";
    const input = container.querySelector("input[type=search]");
    const status = container.querySelector("[role=status]");
    const results = container.querySelector("ul");
    if (!input || !status || !results) return;
    let index = null;
    let failed = false;
    status.textContent = "Loading…";
    // One fetch per container, started on init. Never throw into the page:
    // search is an optional enhancement, not part of emulator boot.
    fetch(indexUrl, { cache: "no-store" })
      .then((response) => {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then((data) => {
        if (!Array.isArray(data)) throw new Error("index is not an array");
        index = data;
        status.textContent = "";
        render();
      })
      .catch(() => {
        failed = true;
        index = null;
        status.textContent = "Search unavailable";
        results.replaceChildren();
      });

    function render() {
      results.replaceChildren();
      if (!index) return;
      const query = input.value;
      if (!query.trim() || !index.length) {
        // Clearing the box (or an empty index) must reset a stale status: a
        // previous "N results"/"No results" is misleading once results are gone.
        status.textContent = "";
        return;
      }
      const found = searchWiki(index, query);
      status.textContent = found.length ? found.length + " results" : "No results";
      const base = new URL(indexUrl, window.location.href);
      for (const entry of found) {
        const li = document.createElement("li");
        const a = document.createElement("a");
        try {
          a.href = new URL(String(entry.url || ""), base).href;
        } catch (err) {
          continue;
        }
        a.textContent = String(entry.title || entry.id || "Untitled");
        const summary = document.createElement("small");
        summary.textContent = String(entry.summary || "");
        a.appendChild(summary);
        li.appendChild(a);
        results.appendChild(li);
      }
    }

    input.addEventListener("input", () => {
      if (failed || !index) return;
      render();
    });
  }

  function init() {
    document.querySelectorAll("[data-wiki-search]").forEach(wireContainer);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
