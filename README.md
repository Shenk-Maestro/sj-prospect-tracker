# sj-prospect-tracker
A simple tracker for San Jose Sharks prospects.

## Local preview

Install the updater dependencies with `python3 -m pip install -r sharks-prospects/requirements.txt`.
Run `python3 sharks-prospects/scripts/update_stats.py` from the repository root
to generate the local JSON, then run `python3 -m http.server 8000 --directory sharks-prospects/site` and open
`http://localhost:8000/` in VS Code's browser or a web browser. The dashboard fetches
`site/latest.json`, so opening the HTML directly as a file will not work reliably.

The dashboard refreshes its data when the app becomes visible again. Use the
header's Refresh button to retry manually; a failed refresh leaves the previous
data visible and reports the error. To install on iOS, open the deployed page in
Safari and choose Add to Home Screen. If an existing shortcut shows the wrong
icon or an old version, delete it, reload the page in Safari, and add it again.

The JSON must contain a `prospects` array and may include `updated_at_utc`. Prospect
Payloads also include `nhle_factors`, `league_save_percentages`, and aggregate
`source_status` counts for live, snapshot, and unavailable feeds. Each published
prospect can include a `feed_status` entry identifying whether that feed was live,
used a snapshot, or was unavailable. The dashboard shows aggregate source freshness
beside the update time.
records use `name`, `team`, `league`, `position`, and season league maps such as
`stats_by_league_2026_27`. Playoff and tournament totals are stored separately as
`playoff_stats_by_league_2026_27`, with provenance in
`playoff_stats_sources_by_league`. Skater statistics use `gp`, `g`, `a`, and `pts`; goalies can use
`gp`, `w`, `gaa`, and `sv_pct` (a decimal or percentage). Year-over-year comparisons
use the two most recent seasons: NHLe per 84 games for skaters and GSAA/60
for goalies. Missing statistics are shown as unavailable. The updater
publishes each season's league totals only once, selecting the league with the
most games whenever a primary line is needed and preferring the configured league
in a tie. Stats from multiple teams in the same league are combined.

The pool overview searches names and teams and combines league, position, and
draft-year filters, including a WJC roster option. Select a position or draft year again to clear it. Goalies
are separated from skaters and ranked by GSAA/60; unavailable values are unranked.
The WJC roster filter instead shows the current season's WJC-20 tournament totals,
with points per game for skaters and save percentage for goalies. It ranks skaters
by points and goalies separately by games played. Missing current
tournament statistics are shown as unavailable, without substituting prior seasons.
Player links from this view open playoff/tournament statistics and highlight the
current WJC row when available (expanded on mobile).

Select a player's name to open a shareable profile with available player details
and season-by-season league statistics, oldest first. The profile's slider switches
between regular-season and playoff/tournament statistics, including historical
seasons. Playoff history starts at D-1, the season ending
one year before the draft or, for undrafted players, their draft-eligible year:
a 2026 draftee keeps 2024–25 onward. Earlier youth
playoff seasons are excluded from every source, without trimming regular-season
history. Players without a known draft or draft-eligible year retain all available playoff seasons.
Playoff view replaces the stat rows, NHLe trajectory and games-weighted
league averages together, using the same NHLe factors and 84-game calculation.
WJC-20 appears as a separate tournament row in playoff view; it has no supported
NHLe factor and is not plotted. The selected view is shareable through
`#player=PLAYER_ID&view=playoffs` and is retained during chart interactions.
No regular-season stats are substituted when postseason data is missing.
Goalie playoff GSAA/60, trajectories and time-weighted league averages use
playoff shots/goals against and ice time, compared with that league's
regular-season average SV% for the same season. Missing matching averages or
required counts/time leave GSAA/60 unavailable; averages from other leagues or
seasons are not substituted.
Outside the WJC roster filter, the dashboard, trending changes and year-over-year comparison remain regular-season only.
Profiles graph NHLe for
skaters and GSAA/60 for goalies, using each season's primary league. If that
league has no calculable value, the calculable league with the most games becomes
that season's main trajectory point (ties use the first listed league). Missing
seasons between plotted points leave gaps. In regular-season view, unavailable
years before the first or after the last point are omitted from the chart, but
remain in season statistics. Playoff view retains that regular-season year range,
even with fewer or no calculable playoff points, and expands it only for calculable
playoff points outside those bounds. Regular-season points and averages are never
included in the playoff chart. The vertical scale is shared between regular and
playoff views, using all calculable points from both, including secondary leagues;
goalie GSAA/60 charts use the same approach.
Each league has a consistent color across
profiles, shared by its primary and secondary dots and its color tag in the
NHLe by league table. Main connections blend the endpoint colors when leagues change.
Select a league name in that table to make it the only primary league across
the chart. All other leagues become secondary, including seasons with no
appearance in the chosen league. Only this explicitly selected league's solid
line connects available points across nonconsecutive seasons; default main
connections and all secondary connections still require adjacent seasons.
Select the same league again to restore the default assignments, or a different
league to switch. League averages are preserved. Selecting a league gives all
its plotted dots black selection rings and highlights their matching stat rows.
Selecting any dot or stat row exits league mode and restores the default primary
trajectory, keeping only that point and row selected. Clicking an already-selected
dot in a multi-point league also keeps just that dot selected. For a single-point
league, clicking its selected dot clears both the dot and league instead.
Outside league mode, clicking an already-selected dot deselects it.
The override resets when opening another profile.
Secondary dots float without visible connections by default. Hovering a dot
fades in its ring and, for secondary dots, its thin dotted connections.
Hovering a league name in the NHLe by league table previews all its dots the same
way, without changing primary/secondary roles, selections, or highlighted rows.
These previews fade out when the pointer leaves unless the dot is selected.
Primary dots draw above secondary dots by default, including after a league
override. Hovered dots draw above selected dots, which draw above the default
layers, so an active overlapping point remains visible.
Gap-spanning solid lines draw above inactive dots, but hovered or selected dots
draw above those lines. The lines do not block pointer interaction with dots.
Selecting a secondary dot or its stat row keeps its ring and connections visible until
it is deselected or another point or row is selected. Connections prefer the same league in adjacent
seasons, falling back to the main point when no calculable same-league point exists.
Primary dots preview only their ring. Keyboard focus shows a focus ring;
press Enter or Space to select the dot and reveal secondary connections.
Secondary labels are lighter, not italicized, and placed above or below points to reduce overlap.
Below the league averages, the Week by week chart shows available baselines from
the current and three preceding weeks, plus the latest published regular-season
NHLe (GSAA/60 for goalies) when its date is later than the last available baseline.
Baseline dates are their Monday week starts; the latest date is the data update
date in UTC. Missing or different-season values are omitted, and lines do not
bridge missing weeks. The chart is hidden in playoff view.
The compact chart appears above the season stats,
with draft-relative labels: D0 is the season ending in the draft year, D1 is the
following season, and D-1 is the preceding season. Click a chart point (or focus
it and press Enter or Space) to highlight only that season and league's stat row.
Number labels are not clickable.
Select a stat row, or its season button, to highlight the matching chart point.
On mobile, season rows expand to show their remaining statistics, including rows
without a calculable trajectory value. Multiple rows can stay open; selecting
a chart point or league opens its matching rows and closes the others.
Beside the graph, the league table shows this player's games-weighted NHLe across
all available seasons: `(total points / total games) × league factor × 84`.
It includes both primary and secondary league lines with calculable NHLe and
stacks below the graph on narrow screens.
For goalies, the equivalent league table shows time-weighted GSAA/60:
total goals saved above the respective season averages divided by total time played,
scaled to 60 minutes. League and point selection work the same way as for skaters.
When the draft year is missing,
the chart shows calendar seasons instead. Profiles show only
seasons and statistics present in the JSON; missing values are marked with a dash.
Add historical seasons to a prospect's configuration as `baseline_YYYY_YY`
objects or lists of league records (for example, `baseline_2024_25`). The updater
includes all configured regular seasons in the site JSON; historical regular
seasons continue to use configuration. Optionally add `baseline_as_of_YYYY_YY`
or `fallback_as_of_YYYY_YY` beside a season's snapshots to override the global
snapshot date for that player's season. Historical playoffs and WJC-20 are fetched
automatically where the player feeds provide them. To supply a missing postseason
line, add a league map such as `playoff_stats_by_league_2025_26` to the player's
configuration, and label it in `playoff_stats_sources_by_league` with the season,
league, and `{"type": "snapshot", "as_of": "YYYY-MM-DD"}`. These snapshots survive
refreshes when the feed omits that season/league; a matching live line replaces
the snapshot in the published data when available.
The separate year-over-year dashboard continues to compare only
the two most recent seasons in the dataset. The prospect-pool
position filter groups centers, wings, defensemen, and goalies; players listed
at multiple positions appear in each applicable group.

## NHLe and year-over-year comparisons

The leaders show an estimated 84-game NHL equivalent: `(points / games played)
× league factor × 84`. All seasons use the same 84-game basis for comparability.
These are rough historical estimates, not predictions;
small samples and snapshot data can make them misleading. The dashboard uses
each stat line's league and does not blend multiple seasons or leagues. When a
player has appeared in multiple leagues, the leaderboard uses their primary
league and shows other leagues' NHLe below it. League filters and YoY comparisons
also use the primary league for each season.
Goalies, zero-game lines and leagues without a listed factor have no NHLe;
they still appear in the full prospect list.

Goalie GSAA/60 is `(shots against × (1 − league SV%) − goals against) × 3600 /
seconds played`. Both regular-season and playoff views use the same season's
regular-season league SV% as the benchmark, with the goalie counts and time from
the selected view. Exact shots and goals against are used rather than the
rounded displayed player SV%. The updater calculates current NCAA D-I league SV% from
[College Hockey Inc. team totals](https://collegehockeyinc.com/conferences/national/)
and OHL/ECHL league SV% from HockeyTech goalie totals, counting traded goalies'
team lines once and excluding teams outside the league. NCAA team totals include
empty-net goals. Goalie season statistics use `toi_minutes` as a float, preserving
the precision supplied by College Hockey News, HockeyTech, or configured snapshot
times. Original `baseline_` and `fallback_` configuration records remain unchanged
in the configuration and are not duplicated in the published JSON. Edit those
configuration records, not `site/latest.json`, to update snapshot statistics;
the updater replaces snapshots with live data when available. The 2025–26 reference averages are OHL .8962, QMJHL .8946,
WHL .8935 and NHL .897. Other historical leagues or seasons remain unavailable
unless a matching league average is provided; a failed live league fetch also
leaves the value unavailable and logs a warning. A snapshot goalie line may be
compared with a newer live league average, so check the data update date.

The factors are NHL 1.00, AHL 0.47, OHL 0.30, WHL 0.29, KHL 0.73, MHL 0.31,
SHL 0.67 and Liiga 0.60 from [Tulloch's 2017 discussion](https://theleafsnation.com/news/re-approaching-the-methodology-of-nhle);
NCAA 0.41 from the [published college translation factor](https://hockey.kodoanalytics.com/articles/college-translation-factor-tested-2026);
and ECHL 0.32 from [HockeyScout](https://hockeyscout.dev/behind-the-math).
These sources use different methodologies and older factors may not reflect
current league strength. USports and ambiguous league combinations cannot be
assigned an NHLe until an appropriate factor and unambiguous stat line are available.

The year-over-year view compares each season's NHLe, using the league factor for
that season. Goalies are compared separately using GSAA/60. Only players with
calculable values in both seasons are included. Desktop charts and mobile lists
rank each group by change.

Trending up/down compares current NHLe or GSAA/60 with the oldest available
Monday baseline within the last four weeks,
ranking skaters and goalies together. For ranking only, GSAA/60 changes are
multiplied by 25, so a change of 0.10 GSAA/60 ranks alongside 2.5 NHLe.
This is a heuristic weighting, not a proven equivalence; displayed changes retain
their original units. On desktop, Overview shows the three biggest gains and
declines; the Trending tab lists every prospect on desktop and mobile, including
unchanged and unavailable values. The updater records `weekly_baseline` snapshots
in the prospect config on its first run each UTC week, using that run's current
statistics and league averages. It retains up to five Monday snapshots (the
current Monday and the four preceding Mondays), so the oldest can be four weeks
old. While history builds or after missed weeks, the oldest available snapshot
within that window is used. If Monday's run is missed, the first later run sets
the baseline instead, and the dashboard shows when it was captured. A player's
primary league can change during the week, and snapshots may be stale. Players
without a calculable value at either point show a dash in the Trending tab and
are omitted from the trending cards. The initial snapshot uses the published
statistics from December 23, 2026, for the week of December 21.

## Daily deployment

The workflow in `.github/workflows/deploy.yml` runs daily at 14:00 UTC, on pushes
to `main`, or manually from the Actions tab. It runs the updater from
`sharks-prospects` and deploys `sharks-prospects/site` as a GitHub Pages artifact.
The workflow commits changes to the weekly baseline and NCAA cache back to
`main`, so Actions needs permission to write repository contents and branch
protection must allow that push. A rejected push fails the deployment rather than
losing those updates.
In repository Settings > Pages, select **GitHub Actions** as the source, then
commit and push the workflow, updater, site, and populated prospect configuration.
The updater fetches NHL statistics for players with an NHL `player_id` in their
`feeds`, and AHL, OHL, WHL and ECHL statistics through SportsDataverse.
SportsDataverse player payloads supply both current regular-season and all
available historical/current playoff lines, including Calder Cup, CHL and Kelly
Cup playoffs. Single-year playoff names such as `2026 Calder Cup Playoffs` belong
to the `2025_26` season. NHL landing payloads provide playoff `seasonTotals`
(`gameTypeId == 3`) and WJC-20 tournament totals without a separate stats request.
When both APIs supply the same league's playoff totals, SportsDataverse takes
precedence; the lines are not added twice.
Secondary
league feeds use the team in the configured fallback record; when a player ID is
absent, the updater matches the player on that team's roster. A known
SportsDataverse player ID can still supply stats without a secondary-team snapshot.
If a feed cannot
be matched or is unavailable, the updater logs a warning and uses the dated
snapshot, which can be stale. When an NHL player ID is missing, the updater
attempts to resolve it from Sharks draft picks, the current roster and the NHL
prospects roster, then falls back to NHL player search for unresolved names.
Search requires a unique full-name match associated with the Sharks; it does not
accept the first search result or a surname-only match. Matching accommodates
nicknames, accents, punctuation, and the Egor/Yegor and -sky/-skiy variants.
This includes non-NHL prospects so their WJC-20 and playoff totals can be collected,
even when the draft endpoint omits `playerId`. Supplemental NHL lookups do not
replace those players' configured regular-season feeds.
Unavailable or unresolvable feeds leave postseason data unavailable, not zero.
An NHL ID or WJC roster flag does not guarantee a WJC-20 stat row; missing
tournament rows are not synthesized from roster membership or WJC-18 appearances.
NCAA
statistics are fetched from College Hockey News team tables using each feed's
`team_slug`; unmatched players and unavailable pages keep their configured
snapshots. KHL, Liiga, MHL, and USports continue to use configured snapshots.

Both NCAA stats sites sometimes reset connections from GitHub Actions, so the
updater saves each successful NCAA player line and league SV% to
`sharks-prospects/data/ncaa_cache.json` and reuses them when a fetch fails. The
workflow commits that file along with the weekly baseline, so a blocked run uses
the last successful fetch. If runs stay blocked, run the updater locally, then
commit and push that file.
The roster is manually maintained. The config's existing eligibility criteria
and exclusions do not automatically enforce the age-or-games-played rule.
Injury status is also maintained in the config: set a player's `status` to
`IR`, `LTIR`, or `Injured` to show the injury tag, and update it when they return.
Set `wjc_roster` to `true` for confirmed World Junior Championship roster members;
remove or update it when the roster changes.
Regenerate `latest.json` after changing the config.
