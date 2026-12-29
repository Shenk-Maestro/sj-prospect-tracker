const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "../site/index.html"), "utf8");
const script = html.split("<script>")[1].split("const themeButton")[0];
const profile = { innerHTML: "", focus() {} };
const search = { value: "" };
const overview = { innerHTML: "" };
const overviewResults = { innerHTML: "" };
const progress = { innerHTML: "" };
const movers = { innerHTML: "" };
const weekly = { innerHTML: "" };
const dashboard = {};
const location = { hash: "" };
const context = vm.createContext({
  location, URLSearchParams,
  history: { replaceState: (_, __, hash) => { location.hash = hash; } },
  document: { querySelector: (selector) => selector === "#search" ? search : selector === "#overview-content" ? overview : selector === "#overview-results" ? overviewResults : selector === "#progress" ? progress : selector === "#movers" ? movers : selector === "#weekly" ? weekly : selector === "#dashboard" ? dashboard : selector === "#home-heading" ? null : profile },
});
vm.runInContext(`${script}
  globalThis.site = {
    positionGroups, playerName, renderOverview, renderProgress, renderMovers, renderWeekly, weeklyComparisons, renderProfile, showRoute, toggleProfileStats, selectTrajectorySeason, selectTrajectoryLeague, selectMobileSeason, highlightTrajectorySeason, previewTrajectorySeason, updateTrajectoryConnections, updateTrajectoryPointOrder, nhleForStats, gsaaPer60,
    setLeagueSavePercentages(value) { leagueSavePercentages = value; },
    setWeeklyBaseline(value) { weeklyBaseline = value; },
    setUpdatedAt(value) { updatedAt = value ? new Date(value) : null; },
    setOverviewFilters(league, position, year) { leaderLeague = league; leaderPosition = position; leaderYear = year; },
    setPlayers(value, season = "stats_2026_27") { players = value; currentSeason = season; }
  };`, context);
const { site } = context;

test("theme toggle preserves its icon and saves the selected mode", () => {
  const attributes = {};
  const button = {
    textContent: "icon",
    setAttribute(name, value) { attributes[name] = value; },
    addEventListener(name, callback) { this[name] = callback; },
  };
  const root = { dataset: {} };
  let savedTheme = "dark";
  const themeContext = vm.createContext({
    $: () => button,
    document: { documentElement: root },
    localStorage: {
      getItem: () => savedTheme,
      setItem: (key, value) => { savedTheme = value; },
    },
    matchMedia: () => ({ matches: false }),
  });
  const themeScript = html.split("const themeButton")[1].split('document.querySelectorAll(".tab")')[0];
  vm.runInContext(`const themeButton${themeScript}`, themeContext);
  assert.equal(root.dataset.theme, "dark");
  assert.equal(attributes["aria-label"], "Switch to light mode");
  button.click();
  assert.equal(root.dataset.theme, "light");
  assert.equal(attributes["aria-label"], "Switch to dark mode");
  assert.equal(savedTheme, "light");
  assert.equal(button.textContent, "icon");
});

test("NHLe projects scoring rates over 84 NHL games", () => {
  const player = { position: "C" };
  assert.equal(site.nhleForStats(player, "NHL", { gp: 20, pts: 20 }).value, 84);
  assert.ok(Math.abs(site.nhleForStats(player, "WHL", { gp: 20, pts: 10 }).value - 12.18) < 1e-10);
  assert.equal(site.nhleForStats(player, "NHL", { gp: 20, pts: 0 }).value, 0);
});

test("canonical league totals drive the overview, comparisons and profile", () => {
  const player = {
    id: "canonical", name: "Canonical", position: "C", league: "NHL",
    stats_by_league_2025_26: { NHL: { league: "NHL", gp: 10, pts: 5 } },
    stats_by_league_2026_27: {
      NHL: { league: "NHL", gp: 10, pts: 5 },
      AHL: { league: "AHL", gp: 10, pts: 2 },
    },
  };
  site.setPlayers([player]);
  site.setWeeklyBaseline({ season: "2026_27", values: { canonical: 42 } });
  site.setOverviewFilters("", "", null);
  search.value = "";
  site.renderOverview();
  site.renderWeekly(site.weeklyComparisons());
  site.renderProgress();
  site.renderProfile(player);
  assert.match(overview.innerHTML, /42\.0 <span class="leader-unit">NHLe/);
  assert.match(weekly.innerHTML, /0\.0 <span class="leader-unit">NHLe/);
  assert.match(profile.innerHTML, /2026–27 · NHL: 42\.0 NHLe/);
  player.stats_by_league_2026_27.NHL.pts = 10;
  site.renderOverview();
  site.renderWeekly(site.weeklyComparisons());
  site.renderProgress();
  site.renderProfile(player);
  assert.match(overview.innerHTML, /84\.0 <span class="leader-unit">NHLe/);
  assert.match(weekly.innerHTML, /\+42\.0 <span class="leader-unit">NHLe/);
  assert.match(progress.innerHTML, /84\.0/);
  assert.match(profile.innerHTML, /2026–27 · NHL: 84\.0 NHLe/);
  player.stats_by_league_2026_27.AHL.gp = 11;
  site.renderOverview();
  assert.match(overview.innerHTML, /AHL:|· AHL/);
  assert.match(overview.innerHTML, /7\.2 <span class="leader-unit">NHLe/);
  site.setWeeklyBaseline(null);
});

test("profile switch replaces all stats and weighted NHLe without altering regular data", () => {
  const player = {
    id: "postseason", name: "Postseason", position: "C", league: "NHL", team: "Current Team",
    stats_by_league_2026_27: { NHL: { league: "NHL", gp: 20, pts: 20, team: "Regular Team" } },
    stats_2024_25: { league: "NHL", gp: 20, pts: 20, team: "Old Regular Team" },
    playoff_stats_by_league_2025_26: { AHL: { gp: 2, pts: 2, team: "Playoff Team" } },
    playoff_stats_by_league_2026_27: {
      AHL: { gp: 6, pts: 0, team: "Playoff Team" },
      NHL: { gp: 4, pts: 1, team: "NHL Playoff Team" },
      "WJC-20": { gp: 7, pts: 10, team: "Canada" },
    },
  };
  const original = JSON.stringify(player);
  site.setPlayers([player]);
  location.hash = "#player=postseason";
  site.showRoute();
  assert.match(profile.innerHTML, /role="switch" aria-checked="false"/);
  assert.match(profile.innerHTML, /2026–27 · NHL: 84\.0 NHLe/);
  assert.doesNotMatch(profile.innerHTML, /<td>Canada<\/td>|<td>Playoff Team<\/td>/);
  site.toggleProfileStats({ target: { closest: () => true } });
  assert.equal(location.hash, "#player=postseason&view=playoffs");
  assert.match(profile.innerHTML, /role="switch" aria-checked="true"/);
  assert.match(profile.innerHTML, /2025–26 · AHL: 39\.5 NHLe/);
  assert.match(profile.innerHTML, /2026–27 · NHL: 21\.0 NHLe/);
  assert.doesNotMatch(profile.innerHTML, /84\.0|Old Regular Team|<td>Regular Team<\/td>/);
  assert.match(profile.innerHTML, /<td>Canada<\/td><td>WJC-20<\/td>/);
  assert.match(profile.innerHTML, /AHL<\/button><\/td><td>8<\/td><td>9\.9<\/td>/);
  assert.doesNotMatch(profile.innerHTML, /class="trajectory-season"[^>]*data-league="WJC-20"/);
  assert.match(profile.innerHTML, /class="trajectory-season"[^>]*data-league="NHL"[^>]*data-secondary="true"/);
  site.showRoute(false, "NHL");
  assert.match(profile.innerHTML, /class="trajectory-season"[^>]*data-league="NHL"[^>]*data-secondary="false"/);
  assert.equal(location.hash, "#player=postseason&view=playoffs");
  site.toggleProfileStats({ target: { closest: () => true } });
  assert.equal(location.hash, "#player=postseason");
  assert.match(profile.innerHTML, /2026–27 · NHL: 84\.0 NHLe/);
  assert.equal(JSON.stringify(player), original);
  location.hash = "";
});

const trajectoryYearLabels = (markup) => [...markup.matchAll(/<text\b[^>]* y="190"[^>]*>([^<]+)<\/text>/g)].map((match) => match[1]);
const trajectoryAxisLabels = (markup) => [...markup.matchAll(/<line class="trajectory-grid"[^>]*><\/line><text[^>]*>([^<]+)<\/text>/g)].map((match) => Number(match[1]));

test("regular and postseason trajectories share a vertical scale across all leagues", () => {
  site.setLeagueSavePercentages({ "2026_27": { NHL: .9, AHL: .9 } });
  const skater = {
    name: "Skater scale", position: "C",
    stats_by_league_2026_27: { NHL: { gp: 10, pts: 5 }, AHL: { gp: 10, pts: 30 } },
    playoff_stats_by_league_2026_27: { NHL: { gp: 10, pts: 5 }, AHL: { gp: 10, pts: 50 }, "WJC-20": { gp: 1, pts: 999 } },
  };
  const goalie = {
    name: "Goalie scale", position: "G",
    stats_by_league_2026_27: {
      NHL: { gp: 10, sa: 100, ga: 8, toi_minutes: 60 },
      AHL: { gp: 10, sa: 100, ga: 5, toi_minutes: 60 },
    },
    playoff_stats_by_league_2026_27: {
      NHL: { gp: 10, sa: 100, ga: 8, toi_minutes: 60 },
      AHL: { gp: 10, sa: 100, ga: 20, toi_minutes: 60 },
    },
  };
  for (const [player, expected] of [[skater, [0, 197]], [goalie, [-10, 5]]]) {
    site.renderProfile(player);
    const regularLabels = trajectoryAxisLabels(profile.innerHTML);
    const regularY = profile.innerHTML.match(/data-season="stats_2026_27"[^>]*data-league="NHL"[^]*?<circle class="trajectory-point"[^>]*cy="([^"]+)"/)[1];
    assert.equal(regularLabels.length, 5);
    assert.ok(regularLabels[0] <= expected[0]);
    assert.ok(regularLabels[4] >= expected[1]);
    site.renderProfile(player, "AHL", true);
    assert.deepEqual(trajectoryAxisLabels(profile.innerHTML), regularLabels);
    const playoffY = profile.innerHTML.match(/data-season="stats_2026_27"[^>]*data-league="NHL"[^]*?<circle class="trajectory-point"[^>]*cy="([^"]+)"/)[1];
    assert.equal(playoffY, regularY);
    assert.doesNotMatch(profile.innerHTML, /class="trajectory-season"[^>]*data-league="WJC-20"/);
  }
  site.setLeagueSavePercentages({});
});

test("vertical scale is retained when one view has no calculable points", () => {
  for (const player of [
    { name: "Regular only", position: "C", stats_2026_27: { league: "NHL", gp: 10, pts: 10 } },
    { name: "Postseason only", position: "C", playoff_stats_by_league_2026_27: { NHL: { gp: 10, pts: 10 } } },
  ]) {
    site.renderProfile(player);
    const labels = trajectoryAxisLabels(profile.innerHTML);
    assert.equal(labels.length, 5);
    site.renderProfile(player, null, true);
    assert.deepEqual(trajectoryAxisLabels(profile.innerHTML), labels);
  }
});

test("postseason trajectory preserves the regular year range for skaters and goalies", () => {
  site.setLeagueSavePercentages(Object.fromEntries(["2023_24", "2024_25", "2025_26", "2030_31"].map((season) => [season, { AHL: .9 }])));
  for (const goalie of [false, true]) {
    const stats = goalie ? { league: "AHL", gp: 10, sa: 100, ga: 8, toi_minutes: 600 }
      : { league: "AHL", gp: 10, pts: 5 };
    const player = {
      name: "Stable timeline", position: goalie ? "G" : "C", draft: { year: 2025 },
      stats_2022_23: { league: "Unknown", gp: 10 },
      stats_2023_24: { league: "Unknown", gp: 20 },
      stats_by_league_2023_24: { AHL: stats },
      stats_2024_25: stats, stats_2025_26: stats, stats_2030_31: stats,
      stats_2031_32: { league: "Unknown", gp: 10 },
      playoff_stats_by_league_2025_26: { AHL: stats },
    };
    site.renderProfile(player);
    const labels = trajectoryYearLabels(profile.innerHTML);
    const viewBox = profile.innerHTML.match(/viewBox="([^"]+)"/)[1];
    const pointX = profile.innerHTML.match(/data-season="stats_2025_26"[^]*?<circle class="trajectory-point" cx="([^"]+)"/)[1];
    assert.deepEqual(labels, ["D-1", "D0", "D1", "D2", "D3", "D4", "D5", "D6"]);
    assert.ok(Number(viewBox.split(" ")[2]) > 480);
    site.renderProfile(player, null, true);
    assert.deepEqual(trajectoryYearLabels(profile.innerHTML), labels);
    assert.equal(profile.innerHTML.match(/viewBox="([^"]+)"/)[1], viewBox);
    assert.equal(profile.innerHTML.match(/data-season="stats_2025_26"[^]*?<circle class="trajectory-point" cx="([^"]+)"/)[1], pointX);
    assert.equal((profile.innerHTML.match(/class="trajectory-season"/g) || []).length, 1);
    assert.match(profile.innerHTML, /class="trajectory-season" data-season="stats_2025_26"/);
    assert.doesNotMatch(profile.innerHTML, /<tr data-season="stats_2023_24"|<line class="trajectory-line"/);
  }
  site.setLeagueSavePercentages({});
});

test("postseason trajectory extends the regular range only for calculable playoff points", () => {
  const player = {
    name: "Extended timeline", position: "C", draft: { year: 2025 },
    stats_2024_25: { league: "AHL", gp: 10, pts: 5 },
    stats_2026_27: { league: "AHL", gp: 10, pts: 5 },
    playoff_stats_by_league_2022_23: { "WJC-20": { gp: 7, pts: 10 } },
    playoff_stats_by_league_2023_24: { AHL: { gp: 5, pts: 2 } },
    playoff_stats_by_league_2027_28: { NHL: { gp: 5, pts: 2 } },
    playoff_stats_by_league_2028_29: { AHL: { gp: 0, pts: 0 } },
  };
  site.renderProfile(player);
  assert.deepEqual(trajectoryYearLabels(profile.innerHTML), ["D0", "D1", "D2"]);
  site.renderProfile(player, null, true);
  const labels = ["D-1", "D0", "D1", "D2", "D3"];
  assert.deepEqual(trajectoryYearLabels(profile.innerHTML), labels);
  site.renderProfile(player, "AHL", true);
  assert.deepEqual(trajectoryYearLabels(profile.innerHTML), labels);
  assert.match(profile.innerHTML, /data-league="NHL" data-secondary="true"/);
  for (const [season, expected] of [
    ["2027_28", ["D-1", "D0", "D1", "D2"]],
    ["2023_24", ["D0", "D1", "D2", "D3"]],
  ]) {
    site.renderProfile({ ...player, [`playoff_stats_by_league_${season}`]: {} }, null, true);
    assert.deepEqual(trajectoryYearLabels(profile.innerHTML), expected);
  }

  site.renderProfile({ name: "Playoffs only", position: "C",
    playoff_stats_by_league_2024_25: player.playoff_stats_by_league_2023_24,
    playoff_stats_by_league_2025_26: player.playoff_stats_by_league_2027_28 }, null, true);
  assert.deepEqual(trajectoryYearLabels(profile.innerHTML), ["2024–25", "2025–26"]);
});

test("empty postseason view preserves the regular year range without regular stats or points", () => {
  const player = { name: "No playoffs", position: "C", stats_2026_27: { league: "NHL", gp: 10, pts: 10 } };
  site.renderProfile(player);
  const labels = trajectoryYearLabels(profile.innerHTML);
  site.renderProfile(player, null, true);
  assert.match(profile.innerHTML, /No playoff or tournament statistics are available/);
  assert.deepEqual(trajectoryYearLabels(profile.innerHTML), labels);
  assert.match(profile.innerHTML, /No calculable NHLe is available/);
  assert.doesNotMatch(profile.innerHTML, /class="trajectory-season"|class="stats-table"|84\.0/);
});

test("postseason goalie GSAA uses each season's regular league average and playoff-only totals", () => {
  const player = {
    name: "Playoff goalie", position: "G",
    stats_by_league_2026_27: { OHL: { league: "OHL", gp: 30, w: 25, sa: 900, ga: 100, toi_minutes: 1800 } },
    playoff_stats_by_league_2025_26: { OHL: { gp: 4, w: 3, gaa: 2, sv_pct: .92, so: 1, sa: 100, ga: 8, toi_minutes: 240 } },
    playoff_stats_by_league_2026_27: { OHL: { gp: 2, w: 1, gaa: 4.5, sv_pct: .91, so: 0, sa: 100, ga: 9, toi_minutes: 120 } },
  };
  const original = JSON.stringify(player);
  site.setLeagueSavePercentages({ "2025_26": { OHL: .9 }, "2026_27": { OHL: .88, WHL: .95 } });
  site.renderProfile(player, null, true);
  assert.match(profile.innerHTML, /<td>4<\/td><td>3<\/td>/);
  assert.match(profile.innerHTML, /<td>\.920<\/td>/);
  assert.match(profile.innerHTML, /<th scope="col">GSAA\/60<\/th>/);
  assert.match(profile.innerHTML, /2025–26 · OHL: 0\.50 GSAA\/60/);
  assert.match(profile.innerHTML, /2026–27 · OHL: 1\.50 GSAA\/60/);
  assert.match(profile.innerHTML, /0\.50 GSAA\/60<\/span><\/summary>/);
  assert.match(profile.innerHTML, /data-season="stats_2025_26" data-league="OHL" data-selectable="true"/);
  assert.match(profile.innerHTML, /OHL<\/button><\/td><td>6<\/td><td>0\.83<\/td>/);
  assert.match(profile.innerHTML, /regular-season average SV% for the same season/);
  assert.doesNotMatch(profile.innerHTML, /<td>30<\/td>/);
  site.renderProfile(player);
  assert.match(profile.innerHTML, /2026–27 · OHL: 0\.27 GSAA\/60/);
  assert.match(profile.innerHTML, /<td>30<\/td>/);
  assert.equal(JSON.stringify(player), original);
  site.setLeagueSavePercentages({});
});

test("postseason goalie GSAA stays unavailable without a matching benchmark or exact inputs", () => {
  const stats = { gp: 4, sv_pct: .92, sa: 100, ga: 8, toi_minutes: 240 };
  for (const [averages, line] of [
    [{ "2025_26": { OHL: .9 } }, stats],
    [{ "2026_27": { WHL: .9 } }, stats],
    ...["sa", "ga", "toi_minutes"].map((field) => [{ "2026_27": { OHL: .9 } }, {...stats, [field]: null}]),
  ]) {
    site.setLeagueSavePercentages(averages);
    site.renderProfile({ name: "Missing playoff metric", position: "G",
      playoff_stats_by_league_2026_27: { OHL: line } }, null, true);
    assert.match(profile.innerHTML, /<td>\.920<\/td>/);
    assert.match(profile.innerHTML, /<th scope="col">GSAA\/60<\/th>/);
    assert.match(profile.innerHTML, /— GSAA\/60<\/span><\/summary>/);
    assert.match(profile.innerHTML, /No calculable GSAA\/60 is available/);
    assert.doesNotMatch(profile.innerHTML, /trajectory-chart|league-average-table/);
  }
  site.setLeagueSavePercentages({});
});

test("routing works without the home heading", () => {
  assert.doesNotMatch(html, /id="home-heading"/);
  site.setPlayers([{ id: "player", name: "Player", position: "C" }]);
  location.hash = "#player=player";
  site.showRoute();
  assert.equal(dashboard.hidden, true);
  assert.equal(profile.hidden, false);
  assert.match(profile.innerHTML, /Prospect profile/);
  location.hash = "#player=unknown";
  site.showRoute();
  assert.match(profile.innerHTML, /Player not found/);
  location.hash = "";
  site.showRoute();
  assert.equal(dashboard.hidden, false);
  assert.equal(profile.hidden, true);
});

test("four-week trends use the oldest snapshot and rank skaters and goalies together", () => {
  site.setLeagueSavePercentages({ "2026_27": { OHL: 0.9 } });
  const oldest = { week_start: "2026-11-23", season: "2026_27", captured_at_utc: "2026-11-25T00:00:00+00:00",
    values: { "up-high": 39.4, "up-low": 39.6, "up-cut": 40, "down-high": 44.6, "down-low": 44.4,
      "up-goalie": -0.3, "down-goalie": -0.1, unchanged: 42, missing: 20 } };
  site.setWeeklyBaseline({ snapshots: [
    { week_start: "2026-12-21", season: "2026_27", values: { "up-high": 42 } }, oldest,
  ] });
  site.setPlayers([
    ...["up-high", "up-low", "up-cut", "down-high", "down-low", "unchanged"].map((id) => ({ id, name: id, position: "C", stats_2026_27: { league: "NHL", gp: 20, pts: 10 } })),
    ...["up-goalie", "down-goalie"].map((id) => ({ id, name: id, position: "G", stats_2026_27: { league: "OHL", sa: 100, ga: 12, toi_minutes: 600 } })),
    { id: "missing", name: "missing", position: "C", stats_2026_27: { league: "NHL", gp: 0, pts: 0 } },
    { id: "no-baseline", name: "no-baseline", position: "C", stats_2026_27: { league: "NHL", gp: 20, pts: 10 } },
  ]);
  site.renderMovers(site.weeklyComparisons());
  site.renderWeekly(site.weeklyComparisons());
  const [up, down] = movers.innerHTML.split("<h3>Trending down</h3>");
  assert.match(up, /Trending up/);
  assert.match(up, /Baseline week of Monday 2026-11-23 · Baseline captured 2026-11-25T00:00:00\+00:00/);
  assert.match(html, /data-tab="weekly">Trending<\/button>/);
  assert.match(weekly.innerHTML, /Trending changes/);
  assert.equal((movers.innerHTML.match(/class="trending-leader"/g) || []).length, 6);
  assert.doesNotMatch(movers.innerHTML, /class="leader"/);
  assert.equal((weekly.innerHTML.match(/class="leader"/g) || []).length, 10);
  assert.doesNotMatch(weekly.innerHTML, /class="trending-leader"/);
  assert.doesNotMatch(movers.innerHTML, /weighted 25×/);
  assert.match(up, />up-high<\/a>.*\+2\.6 <span class="leader-unit">NHLe<\/span>.*>up-goalie<\/a>.*\+0\.10 <span class="leader-unit">GSAA\/60<\/span>.*>up-low<\/a>/);
  assert.match(down, />down-high<\/a>.*−2\.6 <span class="leader-unit">NHLe<\/span>.*>down-goalie<\/a>.*−0\.10 <span class="leader-unit">GSAA\/60<\/span>.*>down-low<\/a>/);
  assert.doesNotMatch(movers.innerHTML, />up-cut<\/a>|>unchanged<\/a>|>missing<\/a>|>no-baseline<\/a>/);
  assert.match(weekly.innerHTML, /weighted 25×/);
  assert.match(weekly.innerHTML, />up-high<\/a>.*>up-goalie<\/a>.*>up-low<\/a>.*>up-cut<\/a>.*>unchanged<\/a>.*0\.0 <span class="leader-unit">NHLe<\/span>.*>down-low<\/a>.*>down-goalie<\/a>.*>down-high<\/a>/);
  assert.match(weekly.innerHTML, />missing<\/a>.*— <span class="leader-unit">NHLe<\/span>.*>no-baseline<\/a>.*— <span class="leader-unit">NHLe<\/span>/);
  site.setWeeklyBaseline({ week_start: "2026-12-21", season: "2025_26", values: { "up-high": 1 } });
  site.renderMovers(site.weeklyComparisons());
  site.renderWeekly(site.weeklyComparisons());
  assert.doesNotMatch(movers.innerHTML, />up-high<\/a>/);
  assert.match(weekly.innerHTML, />up-high<\/a>.*— <span class="leader-unit">NHLe<\/span>/);
  site.setWeeklyBaseline(null);
  site.setPlayers([{ name: "No stats" }], null);
  assert.doesNotThrow(() => site.renderWeekly(site.weeklyComparisons()));
  assert.match(weekly.innerHTML, />No stats<\/a>.*—/);
  site.setLeagueSavePercentages({});
});

test("empty trend history has no baseline or changes", () => {
  site.setWeeklyBaseline({ snapshots: [] });
  site.setPlayers([{ id: "x", name: "Player", position: "C",
    stats_2026_27: { league: "NHL", gp: 20, pts: 10 } }]);
  site.renderWeekly(site.weeklyComparisons());
  assert.match(weekly.innerHTML, /No baseline available/);
  assert.match(weekly.innerHTML, />Player<\/a>.*— <span class="leader-unit">NHLe/);
  site.setWeeklyBaseline(null);
});

test("profile week-by-week chart omits missing weeks and same-day latest values", () => {
  const player = { id: "weekly-skater", name: "Weekly skater", position: "C",
    stats_2026_27: { league: "NHL", gp: 10, pts: 5 },
    playoff_stats_by_league_2026_27: { NHL: { gp: 1, pts: 3 } } };
  site.setPlayers([player]);
  site.setWeeklyBaseline({ snapshots: [
    { week_start: "2026-12-28", season: "2026_27", values: { "weekly-skater": 1 } },
    { week_start: "2026-11-30", season: "2026_27", values: { "weekly-skater": 99 } },
    { week_start: "2026-12-21", season: "2026_27", values: { "weekly-skater": 0 } },
    { week_start: "2026-12-07", season: "2026_27", values: { "weekly-skater": 8 } },
  ] });
  site.setUpdatedAt("2026-12-28T20:00:00Z");
  site.renderProfile(player);
  const chart = profile.innerHTML.match(/<section class="weekly-history">.*?<\/section>/)[0];
  assert.ok(profile.innerHTML.indexOf("</table>") < profile.innerHTML.indexOf('<h3>Week by week</h3>'));
  assert.match(chart, /Week of 2026-12-07: 8\.0 NHLe; Week of 2026-12-21: 0\.0 NHLe; Week of 2026-12-28: 1\.0 NHLe/);
  assert.doesNotMatch(chart, /2026-11-30|2026-12-14|>12\/14<\/text>|Latest 2026-12-28|99\.0/);
  assert.equal((chart.match(/class="weekly-history-point"/g) || []).length, 3);
  assert.equal((chart.match(/class="weekly-history-line"/g) || []).length, 1);
  assert.equal((chart.match(/>12\/28<\/text>/g) || []).length, 1);
  site.renderProfile(player, "NHL", true);
  assert.doesNotMatch(profile.innerHTML, /class="weekly-history"|Week by week/);
  assert.match(profile.innerHTML, /<table class="league-average-table">/);
  site.setUpdatedAt("2026-12-29T20:00:00Z");
  player.stats_2026_27.pts = 10;
  site.renderProfile(player);
  assert.match(profile.innerHTML, /Latest 2026-12-29: 84\.0 NHLe/);
  assert.equal((profile.innerHTML.match(/class="weekly-history-point"/g) || []).length, 4);
  player.stats_2026_27.gp = 840;
  site.renderProfile(player);
  assert.match(profile.innerHTML, /Week of 2026-12-28: 1\.0 NHLe; Latest 2026-12-29: 1\.0 NHLe/);
  site.setWeeklyBaseline(null);
  site.setUpdatedAt(null);
});

test("weekly history handles goalie values and missing data without inventing dates or connecting gaps", () => {
  const goalie = { id: "weekly-goalie", name: "Weekly goalie", position: "G",
    stats_2026_27: { league: "NHL", gp: 2, sa: 100, ga: 8, toi_minutes: 60 } };
  site.setPlayers([goalie]);
  site.setLeagueSavePercentages({ "2026_27": { NHL: .9 } });
  site.setWeeklyBaseline({ week_start: "2026-12-21", season: "2026_27", values: { "weekly-goalie": -0.5 } });
  site.setUpdatedAt("2026-12-28T20:00:00Z");
  site.renderProfile(goalie);
  assert.match(profile.innerHTML, /Week of 2026-12-21: -0\.50 GSAA\/60; Latest 2026-12-28: 2\.00 GSAA\/60/);
  assert.doesNotMatch(profile.innerHTML, /Week of 2026-12-28: unavailable/);
  site.setWeeklyBaseline({ week_start: "2026-12-28", season: "2026_27", values: {} });
  site.renderProfile(goalie);
  assert.match(profile.innerHTML, /Latest 2026-12-28: 2\.00 GSAA\/60/);
  assert.equal((profile.innerHTML.match(/class="weekly-history-point"/g) || []).length, 1);
  site.setWeeklyBaseline({ week_start: "2026-12-21", season: "2026_27", values: { "weekly-goalie": -0.5 } });
  site.setUpdatedAt(null);
  site.renderProfile(goalie);
  assert.match(profile.innerHTML, /Latest update date unavailable/);
  assert.doesNotMatch(profile.innerHTML, /Latest 2026/);
  site.setWeeklyBaseline(null);
  site.renderProfile({ name: "No history", position: "C" });
  assert.match(profile.innerHTML, /No weekly NHLe values are available/);
  site.setPlayers([{ name: "No season", position: "C" }], null);
  site.setUpdatedAt("2026-12-28T20:00:00Z");
  site.renderProfile({ name: "No season", position: "C" });
  assert.match(profile.innerHTML, /No weekly NHLe values are available/);
  site.setUpdatedAt(null);
  site.setLeagueSavePercentages({});
});

test("profile switch hides weekly history in playoff view and restores it in regular view", () => {
  for (const [position, stats] of [
    ["C", { league: "NHL", gp: 10, pts: 5 }],
    ["G", { league: "NHL", gp: 2 }],
  ]) {
    const player = { id: "switch-weekly", name: "Switch weekly", position, stats_2026_27: stats };
    site.setPlayers([player]);
    location.hash = "#player=switch-weekly";
    site.showRoute();
    assert.match(profile.innerHTML, /class="weekly-history"/);
    site.toggleProfileStats({ target: { closest: () => true } });
    assert.doesNotMatch(profile.innerHTML, /class="weekly-history"|Week by week/);
    site.toggleProfileStats({ target: { closest: () => true } });
    assert.match(profile.innerHTML, /class="weekly-history"/);
  }
  location.hash = "";
});

test("position groups include both eligible positions without treating C/F as a wing", () => {
  const groups = (position) => Array.from(site.positionGroups({ position }));
  assert.deepEqual(groups("C/LW"), ["C", "LW/RW"]);
  assert.deepEqual(groups("C/W"), ["C", "LW/RW"]);
  assert.deepEqual(groups("C/F"), ["C"]);
  assert.deepEqual(groups("RHD"), ["D"]);
  assert.deepEqual(groups("LHD"), ["D"]);
  assert.deepEqual(groups("G"), ["G"]);
});

test("WJC tags require an explicit roster flag", () => {
  assert.match(site.playerName({ name: "Roster", wjc_roster: true }), /class="wjc-tag">WJC/);
  assert.doesNotMatch(site.playerName({ name: "Camp", notes: "WJC camp" }), /class="wjc-tag"/);
  site.renderProfile({ name: "Roster", position: "C", wjc_roster: true });
  assert.match(profile.innerHTML, /Roster <span class="wjc-tag">WJC<\/span>/);
});

test("overview combines search, league, position and draft-year filters", () => {
  site.setLeagueSavePercentages({});
  site.setPlayers([
    { name: "Wing", position: "LW", draft: { year: 2026 }, stats_2026_27: { team: "Shared", league: "AHL", gp: 10, pts: 5 } },
    { name: "Center", position: "C", draft: { year: 2026 }, stats_2026_27: { team: "Shared", league: "AHL", gp: 10, pts: 2 } },
    { name: "Defense", position: "D", draft: { year: 2026 }, stats_2026_27: { team: "Shared", league: "AHL", gp: 10, pts: 1 } },
    { name: "Old wing", position: "RW", draft: { year: 2025 }, stats_2026_27: { team: "Shared", league: "AHL", gp: 10, pts: 1 } },
    { name: "Other league", position: "C", draft: { year: 2026 }, stats_2026_27: { team: "Shared", league: "NHL", gp: 10, pts: 1 } },
    { name: "Goalie", position: "G", stats_2026_27: { team: "Shared", league: "AHL", gp: 10 } },
    { name: "Undrafted 2022", position: "D", draft: { year: null, undrafted: true, draft_eligible_year: 2022 }, stats_2026_27: { team: "Shared", league: "AHL", gp: 10, pts: 1 } },
  ]);
  search.value = "shared";
  site.setOverviewFilters("AHL", "C", 2026);
  site.renderOverview();
  assert.match(overview.innerHTML, /Showing 1 of 7 prospects/);
  assert.match(overview.innerHTML, />Center<\/a>/);
  assert.doesNotMatch(overview.innerHTML, />Wing<\/a>|>Defense<\/a>|>Old wing<\/a>|>Other league<\/a>|>Goalie<\/a>/);
  assert.match(overview.innerHTML, /data-position="C" aria-pressed="true"/);
  assert.match(overview.innerHTML, /data-year="2026" aria-pressed="true"/);
  assert.match(overview.innerHTML, /<option value="AHL" selected>AHL \(6\)<\/option>/);
  assert.ok(overview.innerHTML.indexOf('class="leader-list"') < overview.innerHTML.indexOf("Estimated NHL points per 84 games"));
  search.value = "no matches";
  site.renderOverview();
  assert.match(overview.innerHTML, /No prospects match these filters/);
  search.value = "";
  site.setOverviewFilters("", "G", null);
  site.renderOverview();
  assert.match(overview.innerHTML, /— <span class="leader-unit">GSAA\/60<\/span>/);
  assert.match(overview.innerHTML, /10 GP · — W · — GAA · — SV% · AHL/);
  assert.doesNotMatch(overview.innerHTML, /goalie-heading separated/);
  site.setOverviewFilters("", "", null);
  site.renderOverview();
  assert.match(overview.innerHTML, /goalie-heading separated/);
  assert.ok(overview.innerHTML.indexOf(">Old wing</a>") < overview.innerHTML.indexOf('class="goalie-heading separated"'));
  assert.ok(overview.innerHTML.indexOf('class="goalie-heading separated"') < overview.innerHTML.indexOf(">Goalie</a>"));
  site.setOverviewFilters("AHL", "", 2022);
  site.renderOverview();
  assert.match(overview.innerHTML, /Showing 1 of 7 prospects/);
  assert.match(overview.innerHTML, />Undrafted 2022<\/a>/);
  assert.match(overview.innerHTML, /data-year="2022" aria-pressed="true"/);
});

test("league changes update results and desktop selection without replacing controls", () => {
  const buttons = ["", "AHL", "NHL"].map((league) => ({
    dataset: { league },
    setAttribute(name, value) { this[name] = value; },
  }));
  overview.querySelectorAll = () => buttons;
  site.setPlayers([
    { name: "AHL player", position: "C", stats_2026_27: { league: "AHL", gp: 10, pts: 5 } },
    { name: "NHL player", position: "C", stats_2026_27: { league: "NHL", gp: 10, pts: 5 } },
  ]);
  search.value = "";
  site.setOverviewFilters("", "", null);
  site.renderOverview();
  const controls = overview.innerHTML;
  site.setOverviewFilters("AHL", "", null);
  site.renderOverview(true);
  assert.equal(overview.innerHTML, controls);
  assert.match(overviewResults.innerHTML, /Showing 1 of 2 prospects/);
  assert.match(overviewResults.innerHTML, />AHL player<\/a>/);
  assert.doesNotMatch(overviewResults.innerHTML, />NHL player<\/a>/);
  assert.deepEqual(buttons.map((button) => button["aria-pressed"]), ["false", "true", "false"]);
});

test("WJC roster filter combines with existing filters without matching camp invitees", () => {
  site.setPlayers([
    { name: "Roster center", position: "C", wjc_roster: true, draft: { year: 2026 }, stats_2026_27: { league: "NCAA", gp: 10, pts: 5 } },
    { name: "Roster defense", position: "D", wjc_roster: true, draft: { year: 2026 }, stats_2026_27: { league: "WHL", gp: 10, pts: 5 } },
    { name: "Camp center", position: "C", notes: "WJC camp", draft: { year: 2026 }, stats_2026_27: { league: "NCAA", gp: 10, pts: 5 } },
  ]);
  search.value = "";
  site.setOverviewFilters("@wjc-roster", "C", 2026);
  site.renderOverview();
  assert.match(overview.innerHTML, /<option value="@wjc-roster" selected>WJC roster \(2\)<\/option>/);
  assert.match(overview.innerHTML, /data-league="@wjc-roster" aria-pressed="true"/);
  assert.match(overview.innerHTML, /Showing 1 of 3 prospects/);
  assert.match(overview.innerHTML, />Roster center<\/a>/);
  assert.doesNotMatch(overview.innerHTML, />Roster defense<\/a>|>Camp center<\/a>/);
});

test("WJC roster displays and ranks only current tournament totals", () => {
  const players = [
    { id: "older", name: "Older only", position: "C", wjc_roster: true,
      stats_2026_27: { league: "NHL", gp: 10, pts: 100 },
      playoff_stats_by_league_2025_26: { "WJC-20": { gp: 7, pts: 12, team: "Old team" } } },
    { id: "zero", name: "Zero", position: "D", wjc_roster: true,
      stats_2026_27: { league: "NHL", gp: 10, pts: 0 },
      playoff_stats_by_league_2026_27: { "WJC-20": { gp: 1, g: 0, a: 0, pts: 0, team: "Canada" } } },
    { id: "scorer", name: "Scorer", position: "C", wjc_roster: true,
      stats_2026_27: { league: "NHL", gp: 10, pts: 1 },
      playoff_stats_by_league_2026_27: { "WJC-20": { gp: 2, g: 1, a: 2, pts: 3, team: "USA" } } },
    { id: "goalie", name: "Goalie", position: "G", wjc_roster: true,
      playoff_stats_by_league_2026_27: { "WJC-20": { gp: 2, w: 1, l: 1, gaa: 2.5, sv_pct: .92, so: 0, team: "USA" } } },
  ];
  site.setPlayers(players);
  site.setOverviewFilters("@wjc-roster", "", null);
  search.value = "";
  site.renderOverview();
  const results = overview.innerHTML.split('<div id="overview-results">')[1].split("</article>")[0];
  assert.ok(results.indexOf(">Scorer</a>") < results.indexOf(">Zero</a>"));
  assert.ok(results.indexOf(">Zero</a>") < results.indexOf(">Older only</a>"));
  assert.match(results, /3 PTS · 2 GP · USA<\/div><\/div><div class="leader-value">1\.50 <span class="leader-unit">PPG/);
  assert.match(results, /0 PTS · 1 GP · Canada<\/div><\/div><div class="leader-value">0\.00 <span class="leader-unit">PPG/);
  assert.match(results, /2 GP · 1 W · 2\.5 GAA · USA<\/div><\/div><div class="leader-value">\.920 <span class="leader-unit">SV%/);
  assert.match(results, /— PTS · — GP · WJC-20<\/div><\/div><div class="leader-value">— <span class="leader-unit">PPG/);
  assert.match(results, /href="#player=scorer&amp;view=playoffs&amp;highlight=wjc"/);
  assert.doesNotMatch(results, /NHLe|GSAA\/60|Old team/);
  search.value = "usa";
  site.renderOverview();
  assert.match(overview.innerHTML, /Showing 2 of 4 prospects/);
  search.value = "";
  site.setOverviewFilters("", "", null);
  site.renderOverview();
  assert.match(overview.innerHTML, /NHLe/);
  assert.doesNotMatch(overview.innerHTML, /highlight=wjc/);
});

test("WJC rates are unavailable without games, points, or a valid save percentage", () => {
  site.setPlayers([
    { name: "No games", position: "C", wjc_roster: true,
      playoff_stats_by_league_2026_27: { "WJC-20": { gp: 0, pts: 0 } } },
    { name: "No points", position: "C", wjc_roster: true,
      playoff_stats_by_league_2026_27: { "WJC-20": { gp: 2 } } },
    { name: "No save percentage", position: "G", wjc_roster: true,
      playoff_stats_by_league_2026_27: { "WJC-20": { gp: 1, sv_pct: 101 } } },
  ]);
  site.setOverviewFilters("@wjc-roster", "", null);
  search.value = "";
  site.renderOverview();
  const results = overview.innerHTML.split('<div id="overview-results">')[1].split("</article>")[0];
  assert.equal((results.match(/class="leader-value">— <span class="leader-unit">PPG/g) || []).length, 2);
  assert.match(results, /1 GP · — W · — GAA · WJC-20<\/div><\/div><div class="leader-value">— <span class="leader-unit">SV%/);
});

test("WJC profile links highlight only the current tournament row and clear on toggle", () => {
  const player = { id: "wjc", name: "WJC player", position: "C", wjc_roster: true,
    stats_2026_27: { league: "NHL", gp: 10, pts: 5 },
    playoff_stats_by_league_2025_26: { "WJC-20": { gp: 5, pts: 4 } },
    playoff_stats_by_league_2026_27: { "WJC-20": { gp: 2, pts: 3 } } };
  site.setPlayers([player]);
  location.hash = "#player=wjc&view=playoffs&highlight=wjc";
  site.showRoute();
  assert.match(profile.innerHTML, /aria-checked="true"/);
  assert.match(profile.innerHTML, /<tr class="selected-season" aria-label="Current WJC tournament statistics" data-season="stats_2026_27" data-league="WJC-20"/);
  assert.match(profile.innerHTML, /class="mobile-season" data-season="stats_2026_27" data-league="WJC-20" data-selectable="false" open/);
  assert.doesNotMatch(profile.innerHTML, /class="selected-season"[^>]*data-season="stats_2025_26"/);
  site.toggleProfileStats({ target: { closest: () => true } });
  assert.equal(location.hash, "#player=wjc");
  assert.doesNotMatch(profile.innerHTML, /selected-season|data-league="WJC-20"/);
  site.setPlayers([{ ...player, playoff_stats_by_league_2026_27: {} }]);
  location.hash = "#player=wjc&view=playoffs&highlight=wjc";
  site.showRoute();
  assert.match(profile.innerHTML, /aria-checked="true"/);
  assert.doesNotMatch(profile.innerHTML, /class="selected-season"|data-league="WJC-20" data-selectable="false" open/);
  location.hash = "";
});

test("progress ranks skaters and goalies by change and uses comparable GSAA/60 values", () => {
  const goalie = (name, oldGoals, newGoals, league = "AHL") => ({
    name, position: "G",
    stats_2025_26: { league, gp: 10, sa: 100, ga: oldGoals, toi: "600:00" },
    stats_2026_27: { league, gp: 10, sa: 100, ga: newGoals, toi: "600:00" },
  });
  const skater = (name, oldPoints, newPoints) => ({
    name, position: "C",
    stats_2025_26: { league: "NHL", gp: 20, pts: oldPoints },
    stats_2026_27: { league: "NHL", gp: 20, pts: newPoints },
  });
  site.setLeagueSavePercentages({ "2025_26": { AHL: 0.9 }, "2026_27": { AHL: 0.9 } });
  site.setPlayers([goalie("Declining goalie", 8, 13), skater("Declining skater", 10, 5),
    goalie("Improving goalie", 13, 8), skater("Improving skater", 5, 10), goalie("Missing average", 8, 13, "NHL")]);
  site.renderProgress();
  const [skaterSection, goalieSection] = progress.innerHTML.split('<div class="goalie-progress">');
  const skaterList = skaterSection.split('class="progress-list"')[1];
  const goalieList = goalieSection.split('class="progress-list"')[1];
  assert.match(skaterSection, /Skater progress chart/);
  assert.match(skaterList, /aria-label="Skaters ranked by change"/);
  assert.ok(skaterList.indexOf(">Improving skater</a>") < skaterList.indexOf(">Declining skater</a>"));
  assert.match(skaterList, /NHL → NHL/);
  assert.match(skaterList, />21\.0<\/span><span class="stat-label">2025–26/);
  assert.match(skaterList, />42\.0<\/span><span class="stat-label">2026–27/);
  assert.match(skaterList, />\+21\.0<\/span><span class="stat-label">Change/);
  assert.match(goalieSection, /Goalie progress chart/);
  assert.match(goalieSection, /2025–26 -0\.30, 2026–27 0\.20 GSAA\/60, change \+0\.50/);
  assert.match(goalieSection, /2025–26 0\.20, 2026–27 -0\.30 GSAA\/60, change −0\.50/);
  assert.match(goalieSection, /class="chart-tick"[^>]*>-\d/);
  for (const [, position] of goalieSection.matchAll(/class="plot-dot(?: previous)?" style="left:([\d.]+)%"/g)) {
    assert.ok(Number(position) >= 0 && Number(position) <= 100);
  }
  assert.match(goalieList, /aria-label="Goalies ranked by change"/);
  assert.ok(goalieList.indexOf(">Improving goalie</a>") < goalieList.indexOf(">Declining goalie</a>"));
  assert.match(goalieList, /AHL → AHL/);
  assert.match(goalieList, />-0\.30<\/span><span class="stat-label">2025–26/);
  assert.match(goalieList, />0\.20<\/span><span class="stat-label">2026–27/);
  assert.match(goalieList, />\+0\.50<\/span><span class="stat-label">Change/);
  assert.doesNotMatch(goalieSection, /Missing average|save percentage|SV%|NaN|Infinity/);
  site.setPlayers([goalie("Zero goalie", 10, 10)]);
  site.renderProgress();
  assert.match(progress.innerHTML, /0\.00 GSAA\/60, change 0\.00/);
  assert.doesNotMatch(progress.innerHTML, /NaN|Infinity|-0\.00/);
  site.setPlayers([goalie("Negative goalie", 15, 13)]);
  site.renderProgress();
  assert.match(progress.innerHTML, /-0\.50, 2026–27 -0\.30 GSAA\/60/);
  assert.doesNotMatch(progress.innerHTML, /NaN|Infinity/);
  site.setLeagueSavePercentages({});
});

test("GSAA/60 uses exact counts and season-specific averages and ranks goalies separately", () => {
  site.setLeagueSavePercentages({ "2026_27": { AHL: 0.9 }, "2025_26": { AHL: 0.91 } });
  const stats = { gp: 10, ga: 12, sa: 100, toi: "600:00" };
  assert.ok(Math.abs(site.gsaaPer60("AHL", "stats_2026_27", stats).value - -0.2) < 1e-10);
  assert.ok(Math.abs(site.gsaaPer60("AHL", "stats_2026_27", { gp: 10, ga: 12, sa: 100, toi_minutes: 600 }).value - -0.2) < 1e-10);
  assert.equal(site.gsaaPer60("AHL", "stats_2024_25", stats), null);
  assert.equal(site.gsaaPer60("AHL", "stats_2026_27", { ...stats, toi: "1:60" }), null);
  site.setPlayers([
    { name: "Goalie negative", position: "G", stats_2026_27: { ...stats, league: "AHL" } },
    { name: "Goalie positive", position: "G", stats_2026_27: { ...stats, ga: 8, league: "AHL" } },
    { name: "Skater unavailable", position: "C", stats_2026_27: { league: "AHL" } },
    { name: "Goalie unavailable", position: "G", stats_2026_27: { league: "AHL" } },
  ]);
  site.setOverviewFilters("", "", null);
  site.renderOverview();
  assert.ok(overview.innerHTML.indexOf(">Skater unavailable</a>") < overview.innerHTML.indexOf('class="goalie-heading separated"'));
  assert.ok(overview.innerHTML.indexOf(">Goalie positive</a>") < overview.innerHTML.indexOf(">Goalie negative</a>"));
  assert.ok(overview.innerHTML.indexOf(">Goalie negative</a>") < overview.innerHTML.indexOf(">Goalie unavailable</a>"));
  assert.match(overview.innerHTML, /0\.20 <span class="leader-unit">GSAA\/60/);
  site.renderProfile({ name: "Test goalie", position: "G", stats_2025_26: { ...stats, league: "AHL" }, stats_2026_27: { ...stats, league: "AHL" } });
  assert.match(profile.innerHTML, /GSAA\/60 trajectory/);
  assert.match(profile.innerHTML, /2025–26: -0\.30 GSAA\/60, AHL/);
  assert.match(profile.innerHTML, /2026–27: -0\.20 GSAA\/60, AHL/);
  assert.equal((profile.innerHTML.match(/<line class="trajectory-line"/g) || []).length, 1);
  site.renderProfile({ name: "Gap goalie", position: "G", stats_2024_25: { ...stats, league: "AHL" }, stats_2026_27: { ...stats, league: "AHL" } });
  assert.doesNotMatch(profile.innerHTML, /<line class="trajectory-line"/);
  site.setLeagueSavePercentages({});
});

test("goalie trajectory provides selectable leagues, stat rows and time-weighted averages", () => {
  site.setLeagueSavePercentages({ "2025_26": { AHL: 0.9, NHL: 0.9 }, "2026_27": { AHL: 0.9 } });
  const first = { league: "AHL", gp: 10, sa: 100, ga: 13, toi: "600:00" };
  const second = { league: "AHL", gp: 10, sa: 100, ga: 8, toi: "1200:00" };
  const player = {
    name: "Goalie", position: "G", draft: { year: 2025 },
    stats_2025_26: first, stats_2026_27: second,
    stats_by_league_2025_26: { AHL: first, NHL: { gp: 2, sa: 40, ga: 5, toi: "120:00" } },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  assert.match(profile.innerHTML, /Time-weighted GSAA\/60 by league/);
  assert.match(profile.innerHTML, /data-league="AHL" aria-pressed="false"/);
  assert.match(profile.innerHTML, /<\/button><\/td><td>20<\/td><td>-0\.03<\/td>/);
  assert.match(profile.innerHTML, /data-league="NHL" data-secondary="true"/);
  assert.match(profile.innerHTML, /data-season="stats_2025_26" data-league="NHL" data-selectable="true"/);
  assert.match(profile.innerHTML, />D1<\/text>/);
  site.renderProfile(player, "NHL");
  assert.match(profile.innerHTML, /data-league="NHL" aria-pressed="true"/);
  assert.match(profile.innerHTML, /data-league="NHL" data-secondary="false"/);
  site.setLeagueSavePercentages({});
});

test("trajectory omits unavailable edge years while retaining internal gaps for all positions", () => {
  site.setLeagueSavePercentages({ "2023_24": { AHL: 0.9 }, "2025_26": { AHL: 0.9 } });
  for (const goalie of [false, true]) {
    const valid = goalie ? { league: "AHL", gp: 10, sa: 100, ga: 10, toi: "600:00" } : { league: "AHL", gp: 10, pts: 10 };
    const missing = { league: "AHL", gp: 0 };
    const player = { name: "Prospect", position: goalie ? "G" : "C",
      stats_2022_23: missing, stats_2023_24: valid, stats_2024_25: missing,
      stats_2025_26: valid, stats_2026_27: missing };
    site.setPlayers([player]);
    site.renderProfile(player);
    const chart = profile.innerHTML.split("<svg")[1].split("</svg>")[0];
    assert.doesNotMatch(chart, /2022–23|2026–27/);
    assert.match(chart, /2023–24/);
    assert.match(chart, /2024–25/);
    assert.match(chart, /2025–26/);
    assert.doesNotMatch(chart, /<line class="trajectory-line"/);
    const stats = profile.innerHTML.split('<table class="stats-table">')[1];
    assert.match(stats, /2022–23/);
    assert.match(stats, /2026–27/);
  }
  site.setLeagueSavePercentages({});
});

test("profile links and skater tables show each available season and league", () => {
  const player = {
    id: "test-player", name: "Test <Player>", position: "C",
    stats_2025_26: { league: "WHL", team: "Old team", gp: 20, g: 4, a: 6, pts: 10, pim: 8, plus_minus: -3 },
    stats_2026_27: { league: "AHL", team: "Primary", gp: 10, g: 2, a: 3, pts: 5 },
    stats_by_league_2026_27: {
      AHL: { team: "Primary", gp: 10, g: 2, a: 3, pts: 5 },
      NHL: { team: "Other", gp: 2, g: 1, a: 0, pts: 1 },
    },
  };
  site.setPlayers([player]);
  assert.match(site.playerName(player), /href="#player=test-player">Test &lt;Player&gt;<\/a>/);
  site.renderProfile(player);
  assert.match(profile.innerHTML, /<details class="trajectory-help">.*Estimated NHL points per 84 games\./);
  const statsTable = profile.innerHTML.split('<table class="stats-table">')[1].split("</table>")[0];
  assert.equal((statsTable.match(/<tr(?:\s[^>]*)?>/g) || []).length, 4);
  assert.match(profile.innerHTML, /2025–26/);
  assert.match(profile.innerHTML, /Old team/);
  assert.match(profile.innerHTML, /Primary/);
  assert.match(profile.innerHTML, /Other/);
  assert.match(profile.innerHTML, /<td>—<\/td>/);
  const mobile = profile.innerHTML.split('<div class="mobile-season-stats">')[1].split("</div>")[0];
  assert.deepEqual([...mobile.matchAll(/<strong>([^<]+)<\/strong>([^<]+)/g)].map((match) => [match[1], match[2]]),
    [["Team", "Old team"], ["GP", "20"], ["+/−", "-3"], ["PTS", "10"], ["G", "4"], ["A", "6"], ["PIM", "8"]]);
  assert.match(statsTable, /<td>20<\/td><td>4<\/td><td>6<\/td><td>10<\/td><td>8<\/td><td>-3<\/td>/);
});

test("undrafted prospects show their draft-eligible year beside their name", () => {
  const player = {
    id: "phillip-sinn", name: "Phillip Sinn", position: "LHD",
    draft: { year: null, undrafted: true, draft_eligible_year: 2022 },
  };
  site.setPlayers([player]);
  assert.match(site.playerName(player), /Phillip Sinn<\/a> <span class="draft-info">\(2022\) · Undrafted<\/span>/);
  site.renderProfile(player);
  assert.match(profile.innerHTML, /<h2 tabindex="-1">Phillip Sinn <span class="draft-info">\(2022\) · Undrafted<\/span><\/h2>/);
});

test("goalie profiles show goalie statistics and missing values", () => {
  const player = {
    id: "goalie", name: "Goalie", position: "G",
    stats_2025_26: { league: "WHL", gp: 10, w: 6, sv_pct: 0.919 },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  assert.match(profile.innerHTML, /<th scope="col">SV%<\/th>/);
  assert.match(profile.innerHTML, /<td>\.919<\/td>/);
  assert.match(profile.innerHTML, /<td>—<\/td>/);
  assert.doesNotMatch(profile.innerHTML, /<th scope="col">NHLe<\/th>/);
  const mobile = profile.innerHTML.split('<div class="mobile-season-stats">')[1].split("</div>")[0];
  assert.deepEqual([...mobile.matchAll(/<strong>([^<]+)<\/strong>/g)].map((match) => match[1]),
    ["Team", "GP", "W", "L", "OT", "GAA", "SV%", "SO"]);
  assert.match(profile.innerHTML, /No calculable GSAA\/60 is available/);
  assert.doesNotMatch(profile.innerHTML, /<svg/);
});

test("profile orders multiple seasons and graphs primary-league NHLe without bridging gaps", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2026_27: { league: "NHL", gp: 10, pts: 0 },
    stats_2023_24: { league: "WHL", gp: 10, pts: 10 },
    stats_2024_25: { league: "Unknown", gp: 10, pts: 4 },
    stats_2025_26: { league: "AHL", gp: 10, pts: 5 },
    stats_by_league_2025_26: {
      AHL: { gp: 10, pts: 5 },
      NHL: { gp: 2, pts: 2 },
    },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  const table = profile.innerHTML.split('<table class="stats-table">')[1].split("<tbody>")[1].split("</tbody>")[0];
  assert.deepEqual([...table.matchAll(/<tr data-season="stats_(\d{4})_(\d{2})"/g)].map((match) => `${match[1]}–${match[2]}`),
    ["2023–24", "2024–25", "2025–26", "2025–26", "2026–27"]);
  assert.match(profile.innerHTML, /2023–24: 24\.4 NHLe, WHL; 2024–25: NHLe unavailable; 2025–26: 19\.7 NHLe, AHL; 2026–27: 0\.0 NHLe, NHL/);
  assert.equal((profile.innerHTML.match(/class="trajectory-point"/g) || []).length, 4);
  assert.equal((profile.innerHTML.match(/class="trajectory-line"/g) || []).length, 2);
});

test("trajectory handles a single season and missing NHLe", () => {
  const player = { name: "Skater", position: "LW", stats_2025_26: { league: "WHL", gp: 10, pts: 5 } };
  site.setPlayers([player]);
  site.renderProfile(player);
  assert.equal((profile.innerHTML.match(/class="trajectory-point"/g) || []).length, 1);
  assert.equal((profile.innerHTML.match(/class="trajectory-line"/g) || []).length, 0);
  player.stats_2025_26.gp = 0;
  site.renderProfile(player);
  assert.match(profile.innerHTML, /No calculable NHLe is available/);
  assert.doesNotMatch(profile.innerHTML, /<svg/);
});

test("compact trajectory precedes stats and labels seasons relative to the draft year", () => {
  const player = {
    name: "Skater", position: "C", draft: { year: 2025 },
    stats_2023_24: { league: "WHL", gp: 10, pts: 5 },
    stats_2024_25: { league: "WHL", gp: 10, pts: 10 },
    stats_2025_26: { league: "WHL", gp: 10, pts: 15 },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  const chart = profile.innerHTML.split("<svg")[1].split("</svg>")[0];
  assert.match(chart, />D-1<\/text>/);
  assert.match(chart, />D0<\/text>/);
  assert.match(chart, />D1<\/text>/);
  assert.match(chart, /2024–25: 24\.4 NHLe/);
  assert.ok(profile.innerHTML.indexOf("trajectory-panel") < profile.innerHTML.indexOf("<h3>Season statistics"));
  const [, width, height] = chart.match(/viewBox="0 0 (\d+) (\d+)"/);
  assert.ok(Number(width) < 560 && Number(height) < 275);
  delete player.draft;
  site.renderProfile(player);
  assert.match(profile.innerHTML, /Draft year unavailable; showing season labels/);
  assert.match(profile.innerHTML, />2024–25<\/text>/);
  assert.doesNotMatch(profile.innerHTML, />D0<\/text>/);
});

test("trajectory points map to season rows and have equal grid-edge padding", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2024_25: { league: "WHL", gp: 10, pts: 10 },
    stats_2025_26: { league: "AHL", gp: 10, pts: 5 },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  assert.match(profile.innerHTML, /class="trajectory-season" data-season="stats_2024_25" role="button" tabindex="0"/);
  assert.match(profile.innerHTML, /<tr data-season="stats_2024_25" data-league="WHL" data-selectable="true">/);
  const [, left, right] = profile.innerHTML.match(/class="trajectory-grid" x1="([\d.]+)"[^>]*x2="([\d.]+)"/);
  const points = [...profile.innerHTML.matchAll(/class="trajectory-point" cx="([\d.]+)"/g)].map((match) => Number(match[1]));
  assert.ok(points[0] - Number(left) >= 30);
  assert.equal(points[0] - Number(left), Number(right) - points.at(-1));
});

test("league colors match across primary points, secondary points, and the league table", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2024_25: { league: "MHL", gp: 10, pts: 5 },
    stats_by_league_2024_25: {
      MHL: { gp: 10, pts: 5 }, KHL: { gp: 5, pts: 10 },
    },
    stats_2025_26: { league: "AHL", gp: 10, pts: 5 },
    stats_by_league_2025_26: {
      AHL: { gp: 10, pts: 5 }, NHL: { gp: 5, pts: 10 }, KHL: { gp: 2, pts: 1 },
      Unknown: { gp: 5, pts: 10 },
    },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  const secondary = [...profile.innerHTML.matchAll(/<g[^>]*data-secondary="true"[^>]*>/g)].map((match) => match[0]);
  assert.equal(secondary.length, 3);
  const colors = new Map();
  for (const [, league, color] of profile.innerHTML.matchAll(/<g[^>]*data-league="([^"]+)"[^>]*style="--point-color:([^"]+)"/g)) {
    if (colors.has(league)) assert.equal(color, colors.get(league));
    colors.set(league, color);
    assert.ok(profile.innerHTML.includes(`style="--league-color:${color}" aria-hidden="true"></span>${league}</button></td>`));
  }
  assert.equal(new Set(colors.values()).size, 4);
  assert.match(profile.innerHTML, />170<\/text>/);
  assert.equal((profile.innerHTML.match(/class="trajectory-line"/g) || []).length, 3);
  const khlColor = colors.get("KHL");
  player.stats_2024_25 = { league: "KHL", gp: 5, pts: 10 };
  site.renderProfile(player);
  assert.ok(profile.innerHTML.includes(`data-league="KHL" data-secondary="false" style="--point-color:${khlColor}"`));
  assert.doesNotMatch(profile.innerHTML, /trajectory-legend|NHLe league legend/);
});

test("season-to-season league transitions use league-colored dots and gradient connections", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2024_25: { league: "MHL", gp: 10, pts: 5 },
    stats_by_league_2024_25: { MHL: { gp: 10, pts: 5 } },
    stats_2025_26: { league: "KHL", gp: 10, pts: 5 },
    stats_by_league_2025_26: { KHL: { gp: 10, pts: 5 } },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  assert.doesNotMatch(profile.innerHTML, /data-secondary="true"|trajectory-legend/);
  const colors = [...profile.innerHTML.matchAll(/<g[^>]*style="--point-color:([^"]+)"/g)].map((match) => match[1]);
  assert.notEqual(colors[0], colors[1]);
  assert.ok(profile.innerHTML.includes(`<stop offset="0%" stop-color="${colors[0]}">`));
  assert.ok(profile.innerHTML.includes(`<stop offset="100%" stop-color="${colors[1]}">`));
  assert.match(profile.innerHTML, /class="trajectory-line" style="--line-color:url\(#trajectory-gradient-0\)"/);
});

test("a supported secondary league replaces an unsupported primary in the main trajectory", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2024_25: { league: "Unknown", gp: 10, pts: 5 },
    stats_by_league_2024_25: { Unknown: { gp: 10, pts: 5 }, NHL: { gp: 2, pts: 1 } },
    stats_2025_26: { league: "NHL", gp: 3, pts: 1 },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  assert.doesNotMatch(profile.innerHTML, /data-secondary="true"/);
  assert.match(profile.innerHTML, /2024–25: 42\.0 NHLe, NHL; 2025–26: 28\.0 NHLe, NHL/);
  assert.equal((profile.innerHTML.match(/class="trajectory-point"/g) || []).length, 2);
  assert.equal((profile.innerHTML.match(/class="trajectory-line"/g) || []).length, 1);
  const table = profile.innerHTML.split('<table class="league-average-table">')[1].split("</table>")[0];
  assert.match(table, /NHL<\/button><\/td><td>5<\/td><td>33\.6<\/td>/);
});

test("primary fallback chooses the most games and supports seasons with only per-league stats", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2024_25: { league: "WHL", gp: 0, pts: 0 },
    stats_by_league_2024_25: {
      WHL: { gp: 0, pts: 0 }, SHL: { gp: 12, pts: 6 },
      AHL: { gp: 20, pts: 10 }, NHL: { gp: 5, pts: 2 },
    },
    stats_by_league_2025_26: { NHL: { gp: 5, pts: 0 } },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  assert.match(profile.innerHTML, /2024–25: 19\.7 NHLe, AHL; 2025–26: 0\.0 NHLe, NHL/);
  assert.match(profile.innerHTML, /data-league="AHL" data-secondary="false"/);
  assert.equal((profile.innerHTML.match(/<g[^>]*data-secondary="true"/g) || []).length, 2);
  assert.equal((profile.innerHTML.match(/class="trajectory-point"/g) || []).length, 4);
});

test("choosing a league makes every other league secondary and resetting restores defaults", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2023_24: { league: "AHL", gp: 20, pts: 10 },
    stats_2024_25: { league: "AHL", gp: 20, pts: 10 },
    stats_by_league_2024_25: { AHL: { gp: 20, pts: 10 }, NHL: { gp: 5, pts: 1 } },
    stats_2025_26: { league: "NHL", gp: 10, pts: 2 },
    stats_2026_27: { league: "OHL", gp: 20, pts: 10 },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  const defaults = profile.innerHTML;
  assert.equal((defaults.match(/<g[^>]*data-secondary="false"/g) || []).length, 4);
  site.renderProfile(player, "NHL");
  const mainPoints = [...profile.innerHTML.matchAll(/<g[^>]*data-secondary="false"[^>]*>/g)].map((match) => match[0]);
  assert.equal(mainPoints.length, 2);
  assert.ok(mainPoints.every((point) => point.includes('data-league="NHL"')));
  assert.equal((profile.innerHTML.match(/<g[^>]*data-secondary="true"/g) || []).length, 3);
  assert.equal((profile.innerHTML.match(/<line class="trajectory-line" style=/g) || []).length, 1);
  assert.match(profile.innerHTML, /data-season="stats_2023_24"[^>]*data-league="AHL" data-secondary="true"/);
  assert.match(profile.innerHTML, /data-season="stats_2026_27"[^>]*data-league="OHL" data-secondary="true"/);
  assert.match(profile.innerHTML, /class="trajectory-league-select"[^>]*data-league="NHL" aria-pressed="true"/);
  const averages = (markup) => markup.split('<table class="league-average-table">')[1].split("</table>")[0].replaceAll('aria-pressed="true"', 'aria-pressed="false"');
  assert.equal(averages(profile.innerHTML), averages(defaults));
  site.renderProfile(player);
  assert.equal(profile.innerHTML, defaults);
});

test("secondary lines prefer same-league neighbors and fall back to adjacent primary points", () => {
  const player = { name: "Skater", position: "D" };
  for (const season of ["2023_24", "2024_25", "2025_26", "2026_27"]) {
    player[`stats_${season}`] = { league: "MHL", gp: 20, pts: 10 };
  }
  for (const season of ["2024_25", "2025_26"]) {
    player[`stats_by_league_${season}`] = {
      MHL: { gp: 20, pts: 10 }, KHL: { gp: 5, pts: 2 },
    };
  }
  site.setPlayers([player]);
  site.renderProfile(player);
  const edges = [...profile.innerHTML.matchAll(/<line class="trajectory-line" data-secondary="true"[^>]*>/g)].map((match) => match[0]);
  assert.equal(edges.length, 3);
  const khlColor = profile.innerHTML.match(/<g[^>]*data-league="KHL"[^>]*style="--point-color:([^"]+)"/)[1];
  assert.ok(edges.every((edge) => edge.includes(`--line-color:${khlColor}`)));
  assert.match(edges[0], /data-from-season="stats_2023_24" data-from-league="MHL" data-to-season="stats_2024_25" data-to-league="KHL"/);
  assert.match(edges[1], /data-from-season="stats_2024_25" data-from-league="KHL" data-to-season="stats_2025_26" data-to-league="KHL"/);
  assert.match(edges[2], /data-from-season="stats_2025_26" data-from-league="KHL" data-to-season="stats_2026_27" data-to-league="MHL"/);
  player.stats_2026_27.league = "KHL";
  site.renderProfile(player);
  assert.match(profile.innerHTML, /data-from-season="stats_2025_26" data-from-league="KHL" data-to-season="stats_2026_27" data-to-league="KHL"/);
});

test("only an explicitly chosen league's solid trajectory bridges nonconsecutive seasons", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2023_24: { league: "NHL", gp: 10, pts: 2 },
    stats_by_league_2023_24: { NHL: { gp: 10, pts: 2 }, AHL: { gp: 20, pts: 10 } },
    stats_2024_25: { league: "Unknown", gp: 10, pts: 2 },
    stats_2025_26: { league: "NHL", gp: 10, pts: 3 },
    stats_by_league_2025_26: { NHL: { gp: 10, pts: 3 }, AHL: { gp: 20, pts: 10 } },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  assert.doesNotMatch(profile.innerHTML, /class="trajectory-line"/);
  site.renderProfile(player, "NHL");
  assert.match(profile.innerHTML, /class="trajectory-line" style="[^"]+" data-from-season="stats_2023_24" data-to-season="stats_2025_26"/);
  assert.equal((profile.innerHTML.match(/class="trajectory-line"/g) || []).length, 1);
  const bridge = profile.innerHTML.match(/<line[^>]*data-bridge="true"[^>]*>/)[0];
  assert.ok(profile.innerHTML.indexOf(bridge) > profile.innerHTML.lastIndexOf('<g class="trajectory-season"'));
  assert.doesNotMatch(profile.innerHTML, /<line[^>]*data-secondary="true"/);
  site.renderProfile(player);
  assert.doesNotMatch(profile.innerHTML, /class="trajectory-line"/);
});

test("close primary and secondary labels appear on opposite sides of the points", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2024_25: { league: "AHL", gp: 20, pts: 10 },
    stats_by_league_2024_25: {
      AHL: { gp: 20, pts: 10 }, NHL: { gp: 40, pts: 10 },
    },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  const groups = [...profile.innerHTML.matchAll(/<g class="trajectory-season"[^>]*>[\s\S]*?<\/g>/g)].map((match) => match[0]);
  assert.match(groups[0], /data-secondary="true"/);
  assert.match(groups[1], /data-secondary="false"/);
  groups.reverse();
  const positions = groups.map((group) => ({
    point: Number(group.match(/cy="([\d.]+)"/)[1]),
    label: Number(group.match(/<text[^>]* y="([\d.]+)"/)[1]),
  }));
  assert.ok(positions[0].label > positions[0].point);
  assert.ok(positions[1].label < positions[1].point);
  assert.ok(Math.abs(positions[0].label - positions[1].label) >= 16);
  assert.match(groups[1], /class="trajectory-secondary-value"[^>]*>21\.0<\/text>/);
  player.stats_by_league_2024_25.NHL.pts = 9;
  site.renderProfile(player);
  const lowerSecondary = profile.innerHTML.match(/<g class="trajectory-season"[^>]*data-secondary="true"[^>]*>[\s\S]*?<\/g>/)[0];
  assert.ok(Number(lowerSecondary.match(/<text[^>]* y="([\d.]+)"/)[1]) > Number(lowerSecondary.match(/cy="([\d.]+)"/)[1]));
});

test("point selection highlights only the selected season and league", () => {
  const rows = [
    { dataset: { season: "stats_2024_25", league: "AHL" } },
    { dataset: { season: "stats_2024_25", league: "NHL" } },
    { dataset: { season: "stats_2025_26", league: "NHL" } },
  ];
  rows.forEach((row) => {
    row.classList = { toggle: (_, selected) => { row.selected = selected; } };
    row.querySelector = () => null;
  });
  const point = { dataset: rows[1].dataset, setAttribute: () => {}, getAttribute: () => "false" };
  profile.querySelectorAll = (selector) => selector === ".trajectory-season" ? [point] : selector === ".stats-table tr[data-season]" ? rows : [];
  site.selectTrajectorySeason({ type: "click", target: { closest: () => point }, preventDefault: () => {} });
  assert.deepEqual(rows.map((row) => row.selected), [false, true, false]);
  point.dataset = rows[0].dataset;
  site.selectTrajectorySeason({ type: "keydown", key: "Enter", target: { closest: () => point }, preventDefault: () => {} });
  assert.deepEqual(rows.map((row) => row.selected), [true, false, false]);
});

test("mobile seasons can stay open together and plot selection closes unrelated rows", () => {
  const rows = [
    { dataset: { season: "stats_2024_25", league: "AHL", selectable: "true" }, open: false },
    { dataset: { season: "stats_2025_26", league: "Unknown", selectable: "false" }, open: false },
    { dataset: { season: "stats_2026_27", league: "NHL", selectable: "true" }, open: false },
  ];
  const points = [rows[0], rows[2]].map((row) => ({
    dataset: row.dataset, setAttribute(_, value) { this.pressed = value; }, getAttribute() { return this.pressed; },
  }));
  profile.querySelectorAll = (selector) => selector === ".trajectory-season" ? points : selector === ".mobile-season" ? rows : [];
  const open = (row) => site.selectMobileSeason({ target: { closest: () => ({ parentElement: row }) }, preventDefault() {} });
  open(rows[0]);
  open(rows[1]);
  open(rows[2]);
  assert.deepEqual(rows.map((row) => row.open), [true, true, true]);
  assert.deepEqual(points.map((point) => point.pressed), ["false", "true"]);
  site.highlightTrajectorySeason("stats_2024_25", "AHL");
  assert.deepEqual(rows.map((row) => row.open), [true, false, false]);
  site.highlightTrajectorySeason(null, "NHL");
  assert.deepEqual(rows.map((row) => row.open), [false, false, true]);
});

test("clicking a point label or group does not select a season", () => {
  const point = { dataset: { season: "stats_2024_25", league: "NHL" } };
  let prevented = false;
  site.selectTrajectorySeason({
    type: "click",
    target: { closest: (selector) => selector === ".trajectory-point" ? null : point },
    preventDefault: () => { prevented = true; },
  });
  assert.equal(prevented, false);
});

test("stat row selection updates the matching point and clears the previous league", () => {
  const points = ["AHL", "NHL"].map((league) => ({
    dataset: { season: "stats_2024_25", league },
    setAttribute(_, value) { this.pressed = value; },
    getAttribute() { return this.pressed; },
  }));
  const rows = points.map((point) => ({
    dataset: point.dataset,
    classList: { toggle: () => {} },
    querySelector: () => null,
  }));
  profile.querySelectorAll = (selector) => selector === ".trajectory-season" ? points : selector === ".stats-table tr[data-season]" ? rows : [];
  site.selectTrajectorySeason({ type: "click", target: { closest: (selector) => selector === ".trajectory-season" ? null : rows[1] }, preventDefault: () => {} });
  assert.deepEqual(points.map((point) => point.pressed), ["false", "true"]);
  site.selectTrajectorySeason({ type: "keydown", key: " ", target: { closest: (selector) => selector === ".trajectory-season" ? null : rows[0] }, preventDefault: () => {} });
  assert.deepEqual(points.map((point) => point.pressed), ["true", "false"]);
});

test("hover previews secondary connections without changing or clearing the pinned selection", () => {
  const points = ["AHL", "NHL"].map((league) => ({
    dataset: { season: "stats_2024_25", league },
    pressed: "false",
    getAttribute() { return this.pressed; },
    setAttribute(_, value) { this.pressed = value; },
  }));
  const rows = points.map((point) => ({
    dataset: point.dataset, classList: { toggle: () => {} }, querySelector: () => null,
  }));
  const lines = points.map((point) => {
    const line = {
      dataset: { fromSeason: "stats_2023_24", fromLeague: "WHL", toSeason: point.dataset.season, toLeague: point.dataset.league },
    };
    line.classList = { toggle: (_, visible) => { line.visible = visible; } };
    return line;
  });
  profile.querySelectorAll = (selector) => {
    if (selector === ".trajectory-season" || selector === '.trajectory-season[data-secondary="true"]') return points;
    if (selector === '.trajectory-line[data-secondary="true"]') return lines;
    return selector === ".stats-table tr[data-season]" ? rows : [];
  };
  points[1].dataset.focused = "true";
  site.updateTrajectoryConnections();
  assert.deepEqual(lines.map((line) => line.visible), [false, false]);
  const preview = (type, point) => {
    const dot = { closest: () => point, contains: () => false };
    site.previewTrajectorySeason({ type, target: { closest: () => dot }, relatedTarget: null, pointerType: "mouse" });
  };
  preview("pointerover", points[0]);
  assert.deepEqual(lines.map((line) => line.visible), [true, false]);
  assert.ok(points.every((point) => point.pressed === "false"));
  preview("pointerout", points[0]);
  assert.deepEqual(lines.map((line) => line.visible), [false, false]);
  site.selectTrajectorySeason({ type: "click", target: { closest: (selector) => selector === ".trajectory-season" ? null : rows[0] }, preventDefault: () => {} });
  assert.deepEqual(lines.map((line) => line.visible), [true, false]);
  preview("pointerover", points[1]);
  assert.deepEqual(lines.map((line) => line.visible), [true, true]);
  preview("pointerout", points[1]);
  assert.deepEqual(lines.map((line) => line.visible), [true, false]);
  site.selectTrajectorySeason({ type: "keydown", key: "Enter", target: { closest: () => points[1] }, preventDefault: () => {} });
  assert.deepEqual(lines.map((line) => line.visible), [false, true]);
});

test("league hover previews every matching dot without changing roles or pinned selections", () => {
  const points = [
    { dataset: { season: "stats_2024_25", league: "AHL", secondary: "false" }, pressed: "false" },
    { dataset: { season: "stats_2025_26", league: "AHL", secondary: "true" }, pressed: "false" },
    { dataset: { season: "stats_2025_26", league: "NHL", secondary: "true" }, pressed: "true" },
  ];
  points.forEach((point) => { point.getAttribute = () => point.pressed; });
  const lines = points.slice(1).map((point) => {
    const line = { dataset: { fromSeason: point.dataset.season, fromLeague: point.dataset.league } };
    line.classList = { toggle: (_, value) => { line.visible = value; } };
    return line;
  });
  profile.querySelectorAll = (selector) => selector === ".trajectory-season" ? points
    : selector === '.trajectory-season[data-secondary="true"]' ? points.slice(1)
      : selector === '.trajectory-line[data-secondary="true"]' ? lines : [];
  const child = {};
  const button = { dataset: { league: "AHL" }, closest: () => null, contains: (target) => target === child };
  const preview = (type, relatedTarget = null, pointerType = "mouse") => site.previewTrajectorySeason({
    type, target: { closest: () => button }, relatedTarget, pointerType,
  });
  preview("pointerover", null, "touch");
  assert.ok(points.every((point) => point.dataset.hovered === undefined));
  preview("pointerover");
  assert.deepEqual(points.map((point) => point.dataset.hovered), ["true", "true", undefined]);
  assert.deepEqual(lines.map((line) => line.visible), [true, true]);
  preview("pointerout", child);
  assert.equal(points[0].dataset.hovered, "true");
  preview("pointerout");
  assert.deepEqual(points.map((point) => point.dataset.hovered), ["false", "false", undefined]);
  assert.deepEqual(lines.map((line) => line.visible), [false, true]);
  assert.deepEqual(points.map((point) => point.dataset.secondary), ["false", "true", "true"]);
  assert.deepEqual(points.map((point) => point.pressed), ["false", "false", "true"]);
});

test("league mode selects all plotted seasons and exits into an individual selection", () => {
  const originalRoute = context.showRoute;
  const routes = [];
  const points = [
    { dataset: { season: "stats_2024_25", league: "NHL" } },
    { dataset: { season: "stats_2024_25", league: "AHL" } },
    { dataset: { season: "stats_2025_26", league: "AHL" } },
  ];
  points.forEach((point) => {
    point.pressed = "false";
    point.getAttribute = () => point.pressed;
    point.setAttribute = (_, value) => { point.pressed = value; };
    point.focus = () => { point.focused = true; };
  });
  const rows = points.map((point) => ({
    dataset: point.dataset,
    classList: { toggle: (_, value) => { point.rowSelected = value; } },
    querySelector: () => null,
  }));
  const unplottedRow = { dataset: { season: "stats_2026_27", league: "AHL" }, classList: { toggle: (_, value) => { unplottedRow.selected = value; } }, querySelector: () => null };
  rows.push(unplottedRow);
  const button = { dataset: { league: "NHL" }, pressed: "false", getAttribute() { return this.pressed; }, focus: () => {} };
  profile.querySelectorAll = (selector) => selector === ".trajectory-season" ? points
    : selector === ".stats-table tr[data-season]" ? rows : selector === ".trajectory-league-select" ? [button] : [];
  context.showRoute = (_, league = null) => {
    routes.push(league);
    button.pressed = String(league !== null);
    points.forEach((point) => { point.pressed = "false"; point.rowSelected = false; });
  };
  const clickDot = (point, type = "click") => site.selectTrajectorySeason({
    type, key: "Enter", target: { closest: () => point }, preventDefault: () => {},
  });
  try {
    site.selectTrajectoryLeague({ target: { closest: () => button } });
    assert.deepEqual(points.map((point) => point.pressed), ["true", "false", "false"]);
    assert.equal(points[0].rowSelected, true);
    clickDot(points[0]);
    assert.deepEqual(routes, ["NHL", null]);
    assert.ok(points.every((point) => point.pressed === "false"));

    button.dataset.league = "AHL";
    site.selectTrajectoryLeague({ target: { closest: () => button } });
    assert.deepEqual(points.map((point) => point.pressed), ["false", "true", "true"]);
    assert.deepEqual(points.map((point) => point.rowSelected), [false, true, true]);
    assert.equal(unplottedRow.selected, false);
    clickDot(points[1], "keydown");
    assert.deepEqual(points.map((point) => point.pressed), ["false", "true", "false"]);
    assert.equal(points[1].focused, true);
    assert.equal(button.pressed, "false");
    assert.equal(points[1].pressed, "true");
    clickDot(points[1]);
    assert.ok(points.every((point) => point.pressed === "false"));
    assert.ok(points.every((point) => point.rowSelected === false));
    assert.deepEqual(routes, ["NHL", null, "AHL", null]);

    site.selectTrajectoryLeague({ target: { closest: () => button } });
    clickDot(points[0]);
    assert.deepEqual(points.map((point) => point.pressed), ["true", "false", "false"]);
    assert.equal(button.pressed, "false");
    site.selectTrajectoryLeague({ target: { closest: () => button } });
    site.selectTrajectorySeason({ type: "click", target: { closest: (selector) => selector === ".trajectory-season" ? null : rows[2] }, preventDefault: () => {} });
    assert.deepEqual(points.map((point) => point.pressed), ["false", "false", "true"]);
    assert.equal(button.pressed, "false");
    site.selectTrajectoryLeague({ target: { closest: () => button } });
    site.selectTrajectoryLeague({ target: { closest: () => button } });
    assert.ok(points.every((point) => point.pressed === "false"));
    assert.equal(button.pressed, "false");
  } finally {
    context.showRoute = originalRoute;
  }
});

test("gap-spanning lines stay above default dots but below hovered and selected dots", () => {
  const primary = { dataset: { secondary: "false" } };
  const selected = { dataset: { secondary: "true" } };
  const hovered = { dataset: { secondary: "true" } };
  const bridge = { dataset: { bridge: "true" } };
  const points = [primary, selected, hovered, bridge];
  const parent = {
    append(point) { points.splice(points.indexOf(point), 1); points.push(point); },
  };
  points.forEach((point) => {
    point.parentNode = parent;
    point.pressed = "false";
    point.getAttribute = () => point.pressed;
  });
  profile.querySelectorAll = () => points;
  site.updateTrajectoryPointOrder();
  assert.equal(points.at(-1), bridge);
  assert.equal(points.at(-2), primary);
  selected.pressed = "true";
  site.updateTrajectoryPointOrder();
  assert.equal(points.at(-1), selected);
  assert.equal(points.at(-2), bridge);
  hovered.dataset.hovered = "true";
  site.updateTrajectoryPointOrder();
  assert.equal(points.at(-1), hovered);
  hovered.dataset.hovered = "false";
  site.updateTrajectoryPointOrder();
  assert.equal(points.at(-1), selected);
  selected.pressed = "false";
  site.updateTrajectoryPointOrder();
  assert.equal(points.at(-1), bridge);
  assert.equal(points.at(-2), primary);
  primary.dataset.secondary = "true";
  selected.dataset.secondary = "false";
  site.updateTrajectoryPointOrder();
  assert.equal(points.at(-1), bridge);
  assert.equal(points.at(-2), selected);
});

test("league NHLe averages weight by games and include secondary seasons without double counting", () => {
  const player = {
    name: "Skater", position: "C",
    stats_2023_24: { league: "AHL", gp: 10, pts: 10 },
    stats_2024_25: { league: "AHL", gp: 30, pts: 0 },
    stats_by_league_2024_25: {
      AHL: { gp: 30, pts: 0 }, NHL: { gp: 5, pts: 2 },
    },
    stats_2025_26: { league: "NHL", gp: 15, pts: 8 },
    stats_by_league_2025_26: {
      NHL: { gp: 15, pts: 8 }, AHL: { gp: 0, pts: 0 }, Unknown: { gp: 10, pts: 5 },
    },
  };
  site.setPlayers([player]);
  site.renderProfile(player);
  const table = profile.innerHTML.split('<table class="league-average-table">')[1].split("</table>")[0];
  assert.match(table, /AHL<\/button><\/td><td>40<\/td><td>9\.9<\/td><\/tr>/);
  assert.match(table, /NHL<\/button><\/td><td>20<\/td><td>42\.0<\/td><\/tr>/);
  assert.doesNotMatch(table, /Unknown/);
});
