const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const siteDir = path.join(__dirname, "../site");
const html = fs.readFileSync(path.join(siteDir, "index.html"), "utf8");
const loadScript = html.slice(html.indexOf("    let loadRequest = 0;"), html.indexOf("  </script>"));
const settle = () => new Promise((resolve) => setImmediate(resolve));

function dashboard() {
  const requests = [];
  const listeners = {};
  const classes = new Set();
  const status = {
    hidden: false,
    textContent: "",
    classList: { add: (value) => classes.add(value), remove: (value) => classes.delete(value) },
  };
  const updated = { textContent: "" };
  const refresh = { addEventListener: (event, listener) => { listeners.refresh = listener; } };
  const document = {
    visibilityState: "visible",
    addEventListener: (event, listener) => { listeners[event] = listener; },
  };
  const context = vm.createContext({
    document,
    $: (selector) => ({ "#status": status, "#updated": updated, "#refresh": refresh })[selector],
    fetch: (url, options) => new Promise((resolve, reject) => requests.push({ url, options, resolve, reject })),
    console: { error() {} },
    renderMovers() {}, renderOverview() {}, renderProgress() {}, renderWeekly() {}, showRoute() {},
    weeklyComparisons: () => [],
    seasons: (player) => Object.keys(player).filter((key) => key.startsWith("stats_")),
  });
  vm.runInContext(`let players = [], leagueSavePercentages = {}, currentSeason = null, weeklyBaseline = null, updatedAt = null, sourceStatus = null, nhleFactors = {};
    ${loadScript}
    globalThis.currentPlayers = () => players;
    globalThis.currentUpdateTime = () => updatedAt?.toISOString() ?? null;`, context);
  return { requests, listeners, document, status, updated, classes, context };
}

function respond(request, name) {
  request.resolve({ ok: true, json: async () => ({ prospects: [{ name }] }) });
}

test("refreshes on visibility and button clicks, bypassing cache and reporting failures", async () => {
  const app = dashboard();
  respond(app.requests[0], "First");
  await settle();
  assert.equal(app.context.currentPlayers()[0].name, "First");
  assert.equal(app.status.hidden, true);

  app.document.visibilityState = "hidden";
  app.listeners.visibilitychange();
  assert.equal(app.requests.length, 1);
  app.document.visibilityState = "visible";
  app.listeners.visibilitychange();
  assert.equal(app.requests.length, 2);
  assert.notEqual(app.requests[0].url, app.requests[1].url);
  assert.match(app.requests[1].url, /^\.\/latest\.json\?v=/);
  assert.equal(app.requests[1].options.cache, "no-store");
  app.requests[1].reject(new Error("offline"));
  await settle();
  assert.equal(app.status.hidden, false);
  assert.match(app.status.textContent, /offline/);
  assert.equal(app.context.currentPlayers()[0].name, "First");

  app.listeners.refresh();
  respond(app.requests[2], "Updated");
  await settle();
  assert.equal(app.context.currentPlayers()[0].name, "Updated");
  assert.equal(app.status.hidden, true);
  assert.equal(app.classes.has("error"), false);
});

test("older requests cannot overwrite newer refreshes or report stale errors", async () => {
  const app = dashboard();
  app.listeners.refresh();
  respond(app.requests[1], "Newest");
  await settle();
  respond(app.requests[0], "Old");
  await settle();
  assert.equal(app.context.currentPlayers()[0].name, "Newest");

  app.listeners.refresh();
  app.listeners.refresh();
  respond(app.requests[3], "Latest");
  await settle();
  app.requests[2].reject(new Error("stale failure"));
  await settle();
  assert.equal(app.context.currentPlayers()[0].name, "Latest");
  assert.equal(app.status.hidden, true);
});

test("refresh uses the published update timestamp for the latest weekly chart value", async () => {
  const app = dashboard();
  app.requests[0].resolve({ ok: true, json: async () => ({
    prospects: [{ name: "Player" }], updated_at_utc: "2026-12-28T20:09:19Z",
  }) });
  await settle();
  assert.equal(app.context.currentUpdateTime(), "2026-12-28T20:09:19.000Z");
  app.listeners.refresh();
  app.requests[1].resolve({ ok: true, json: async () => ({ prospects: [], updated_at_utc: "invalid" }) });
  await settle();
  assert.equal(app.context.currentUpdateTime(), null);
});

test("home-screen icons resolve within the project path and match their declared size", () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(siteDir, "manifest.json"), "utf8"));
  assert.match(html, /<link rel="manifest" href="\.\/manifest\.json">/);
  assert.match(html, /<link rel="apple-touch-icon" sizes="192x192" href="\.\/icon-192\.png\?v=2">/);
  for (const icon of manifest.icons) {
    const url = new URL(icon.src, "https://example.com/project/manifest.json");
    assert.ok(url.pathname.startsWith("/project/"));
    const png = fs.readFileSync(path.join(siteDir, path.basename(url.pathname)));
    const [width, height] = icon.sizes.split("x").map(Number);
    assert.equal(png.readUInt32BE(16), width);
    assert.equal(png.readUInt32BE(20), height);
  }
});
