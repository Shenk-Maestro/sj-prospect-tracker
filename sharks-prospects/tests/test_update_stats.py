import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from scripts import update_stats


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        clock = patch("scripts.update_stats.datetime")
        self.addCleanup(clock.stop)
        clock.start().now.return_value = datetime(2026, 12, 15, tzinfo=timezone.utc)

    def test_weekly_baseline_rolls_over_once_and_uses_current_metrics(self):
        skater = {"id": "skater", "position": "C", "stats_by_league_2026_27": {"WHL": {"league": "WHL", "gp": 20, "pts": 10}}}
        goalie = {"id": "goalie", "position": "G", "stats_by_league_2026_27": {"OHL": {"league": "OHL", "sa": 100, "ga": 12, "toi_minutes": 600}}}
        missing = {"id": "missing", "position": "G", "stats_by_league_2026_27": {"OHL": {"league": "OHL", "sa": 100}}}
        config = {"weekly_baseline": {"week_start": "2026-12-21", "season": "2026_27", "values": {"old": 1}}}
        averages = {"2026_27": {"OHL": 0.9}}
        now = datetime(2026, 12, 29, tzinfo=timezone.utc)
        self.assertTrue(update_stats.update_weekly_baseline(config, [skater, goalie, missing], "2026_27", averages, now))
        snapshots = config["weekly_baseline"]["snapshots"]
        self.assertEqual([item["week_start"] for item in snapshots], ["2026-12-21", "2026-12-28"])
        baseline = snapshots[-1]
        self.assertEqual(baseline["week_start"], "2026-12-28")
        self.assertEqual(baseline["captured_at_utc"], "2026-12-29T00:00:00+00:00")
        self.assertEqual(set(baseline["values"]), {"skater", "goalie"})
        self.assertAlmostEqual(baseline["values"]["skater"], 12.18)
        self.assertAlmostEqual(baseline["values"]["goalie"], -0.2)
        skater["stats_by_league_2026_27"]["WHL"]["pts"] = 20
        self.assertFalse(update_stats.update_weekly_baseline(config, [skater], "2026_27", averages, now))
        self.assertAlmostEqual(config["weekly_baseline"]["snapshots"][-1]["values"]["skater"], 12.18)
        with self.assertRaises(ValueError):
            update_stats.update_weekly_baseline(config, [], "2026_27", averages, datetime(2026, 12, 21, tzinfo=timezone.utc))

    def test_weekly_history_keeps_four_mondays_of_comparison_and_expires_gaps(self):
        config = {"weekly_baseline": {"snapshots": []}}
        player = {"id": "skater", "position": "C", "stats_by_league_2026_27": {"NHL": {"league": "NHL", "gp": 1, "pts": 1}}}
        for day in (2, 9, 16, 23, 30):
            update_stats.update_weekly_baseline(config, [player], "2026_27", {}, datetime(2026, 11, day, tzinfo=timezone.utc))
        snapshots = config["weekly_baseline"]["snapshots"]
        self.assertEqual([item["week_start"] for item in snapshots],
                         ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30"])
        update_stats.update_weekly_baseline(config, [player], "2026_27", {}, datetime(2026, 12, 7, tzinfo=timezone.utc))
        self.assertEqual(config["weekly_baseline"]["snapshots"][0]["week_start"], "2026-11-09")
        update_stats.update_weekly_baseline(config, [player], "2026_27", {}, datetime(2027, 1, 18, tzinfo=timezone.utc))
        self.assertEqual([item["week_start"] for item in config["weekly_baseline"]["snapshots"]], ["2027-01-18"])

    def test_same_week_legacy_baseline_is_migrated_without_recapturing(self):
        baseline = {"week_start": "2026-12-21", "season": "2026_27", "values": {"x": 1}}
        config = {"weekly_baseline": baseline}
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        self.assertTrue(update_stats.update_weekly_baseline(config, [], "2026_27", {}, now))
        self.assertEqual(config["weekly_baseline"], {"snapshots": [baseline]})
        self.assertFalse(update_stats.update_weekly_baseline(config, [], "2026_27", {}, now))

    def test_config_validation_rejects_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError, "Duplicate prospect id"):
            update_stats.validate_config({"prospects": [
                {"id": "duplicate", "name": "First"},
                {"id": "duplicate", "name": "Second"},
            ]})

    def test_payload_validation_rejects_missing_required_metadata(self):
        with self.assertRaisesRegex(ValueError, "weekly_baseline"):
            update_stats.validate_payload({
                "updated_at_utc": "2026-12-24T00:00:00+00:00",
                "league_save_percentages": {},
                "prospects": [],
            })

    def test_writing_weekly_baseline_preserves_other_config_formatting(self):
        original = '{\n  "weekly_baseline": {"week_start": "old", "values": {}},\n  "prospects": [ { "id": "x" } ]\n}\n'
        baseline = {"snapshots": [{"week_start": "2026-12-28", "season": "2026_27", "values": {"x": 1.5}}]}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            with patch.object(update_stats, "CONFIG_PATH", path):
                update_stats.write_weekly_baseline(original, baseline)
            text = path.read_text(encoding="utf-8")
        self.assertIn('  "prospects": [ { "id": "x" } ]', text)
        self.assertEqual(update_stats.json.loads(text)["weekly_baseline"], baseline)

    @patch("scripts.update_stats.fetch_hockey_league_save_percentage", return_value=0.9)
    @patch("scripts.update_stats.fetch_ncaa_league_save_percentage", return_value=0.9)
    def test_main_persists_and_publishes_the_same_weekly_baseline(self, ncaa, hockey):
        config = {
            "weekly_baseline": {"week_start": "2026-12-07", "season": "2026_27", "values": {}},
            "prospects": [{
                "id": "skater", "name": "Skater", "position": "C", "league": "NHL",
                "fallback_2026_27": {"league": "NHL", "gp": 20, "pts": 10},
            }],
        }
        with TemporaryDirectory() as directory:
            config_path, output_path = Path(directory) / "config.json", Path(directory) / "latest.json"
            config_path.write_text(update_stats.json.dumps(config, indent=2), encoding="utf-8")
            with patch.object(update_stats, "CONFIG_PATH", config_path), patch.object(update_stats, "OUTPUT_PATH", output_path), \
                    patch.object(update_stats, "NCAA_CACHE_PATH", Path(directory) / "ncaa_cache.json"):
                update_stats.main()
                saved = config_path.read_text(encoding="utf-8")
                update_stats.main()
            self.assertEqual(config_path.read_text(encoding="utf-8"), saved)
            baseline = update_stats.json.loads(saved)["weekly_baseline"]
            payload = update_stats.json.loads(output_path.read_text(encoding="utf-8"))
        self.assertEqual([item["week_start"] for item in baseline["snapshots"]], ["2026-12-07", "2026-12-14"])
        self.assertEqual(baseline["snapshots"][-1]["values"], {"skater": 42.0})
        self.assertEqual(payload["weekly_baseline"], baseline)

    @patch("scripts.update_stats.fetch_hockey_league_save_percentage", return_value=0.9)
    def test_main_reuses_saved_ncaa_data_when_fetches_fail(self, hockey):
        config = {
            "weekly_baseline": {"snapshots": []},
            "prospects": [{
                "id": "goalie", "name": "Goalie", "position": "G", "league": "NCAA",
                "feeds": [{"provider": "ncaa", "league": "NCAA", "team_slug": "example"}],
            }],
        }
        stats = {"league": "NCAA", "gp": 10, "sa": 300, "ga": 20, "toi_minutes": 600.0}
        with TemporaryDirectory() as directory:
            config_path, output_path = Path(directory) / "config.json", Path(directory) / "latest.json"
            config_path.write_text(update_stats.json.dumps(config, indent=2), encoding="utf-8")
            with patch.object(update_stats, "CONFIG_PATH", config_path), \
                    patch.object(update_stats, "OUTPUT_PATH", output_path), \
                    patch.object(update_stats, "NCAA_CACHE_PATH", Path(directory) / "ncaa_cache.json"), \
                    patch.object(update_stats, "resolve_nhl_id", return_value=None):
                with patch.object(update_stats.NcaaStatsCache, "get_player", return_value=stats), \
                        patch.object(update_stats, "fetch_ncaa_league_save_percentage", return_value=0.9):
                    update_stats.main()
                with patch.object(update_stats.NcaaStatsCache, "get_player", return_value=None), \
                        patch.object(update_stats, "fetch_ncaa_league_save_percentage",
                                     side_effect=requests.ConnectionError("reset")):
                    update_stats.main()
            payload = update_stats.json.loads(output_path.read_text(encoding="utf-8"))
        player = payload["prospects"][0]
        season = next(key for key in player if key.startswith("stats_by_league_"))[-7:]
        self.assertEqual(player[f"stats_by_league_{season}"]["NCAA"]["gp"], 10)
        self.assertEqual(player["feed_status"][0]["status"], "snapshot")
        self.assertEqual(payload["league_save_percentages"][season]["NCAA"], 0.9)

    @patch("scripts.update_stats.import_module")
    @patch("scripts.update_stats.hockey_roster")
    @patch("scripts.update_stats.hockey_teams")
    def test_hockeytech_separates_regular_and_historical_playoffs(self, teams, roster, module):
        teams.return_value = [{"team_name": "Portland Winterhawks", "team_id": 208}]
        roster.return_value = [{"name": "Jake Gustafson", "player_id": 123}]
        module.return_value.whl_player_stats.return_value.to_dicts.return_value = [
            {"season_name": "2026 - 27 Regular Season", "stat_type": "regular",
             "team_id": 208, "games_played": "29", "goals": "7", "points": "13"},
            {"season_name": "2026 - 27 Playoffs", "stat_type": "playoff",
             "team_id": 208, "games_played": "4", "goals": "2", "points": "4"},
            {"season_name": "2026 Playoffs", "stat_type": "playoff",
             "team_id": 208, "games_played": "6", "points": "8"},
            {"season_name": "2026 Playoffs", "stat_type": "playoff",
             "team_id": 209, "games_played": "2", "points": "1"},
            {"season_name": "Total", "stat_type": "playoff",
             "team_id": None, "games_played": "12", "points": "13"},
        ]
        player = {"name": "Jake Gustafson", "team": "Portland Winterhawks"}
        stats, playoffs = update_stats.fetch_hockey_stats(player, {"league": "WHL"}, 2026)
        self.assertEqual(stats, {"gp": 29, "g": 7, "pts": 13})
        self.assertEqual(playoffs, {
            "2026_27": {"WHL": {"gp": 4, "g": 2, "pts": 4}},
            "2025_26": {"WHL": {"gp": 8, "pts": 9}},
        })
        module.return_value.whl_player_stats.assert_called_once_with(player_id=123)

    @patch("scripts.update_stats.requests.get")
    def test_nhl_landing_publishes_playoffs_and_wjc_without_mixing_regular_stats(self, get):
        def row(season, league, kind, gp, pts, team="Sharks"):
            return {"season": season, "leagueAbbrev": league, "gameTypeId": kind,
                    "gamesPlayed": gp, "points": pts, "teamName": {"default": team}}

        get.return_value.json.return_value = {"seasonTotals": [
            row(20262027, "NHL", 2, 20, 12),
            row(20262027, "NHL", 3, 5, 6),
            row(20252026, "NHL", 3, 4, 3, "Former"),
            row(20252026, "NHL", 3, 2, 1),
            row(20242025, "WJC-20", 2, 7, 10, "Canada"),
            row(20232024, "J20 Nationell", 3, 8, 10, "Linkoping HC J20"),
            row(20232024, "J20 Nationell", 3, 8, 10, "Linkoping HC U20"),
            row(20262027, "NHL", 1, 3, 99),
            row(20242025, "WJC-18", 2, 5, 99),
        ]}
        player = {"name": "Player", "league": "NHL", "team": "Sharks",
                  "feeds": [{"provider": "nhl", "league": "NHL", "player_id": 123}]}
        result = update_stats.build_player(player, None)
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["pts"], 12)
        self.assertEqual(result["playoff_stats_by_league_2026_27"]["NHL"]["pts"], 6)
        historical = result["playoff_stats_by_league_2025_26"]["NHL"]
        self.assertEqual((historical["gp"], historical["pts"]), (6, 4))
        self.assertEqual(historical["team"], "Former / Sharks")
        self.assertEqual(result["playoff_stats_by_league_2024_25"]["WJC-20"]["pts"], 10)
        self.assertEqual(result["playoff_stats_by_league_2023_24"]["J20 Nationell"]["gp"], 8)
        self.assertNotIn("stats_by_league_2024_25", result)
        self.assertEqual(result["playoff_stats_sources_by_league"]["2026_27"]["NHL"], {"type": "nhl"})
        get.assert_called_once()

    @patch("scripts.update_stats.requests.get")
    def test_nhl_deduplicates_team_aliases_and_discards_unreliable_goalie_shots(self, get):
        def row(team, ga, sa, **extra):
            return {"season": 20222023, "leagueAbbrev": "U17-Elit", "gameTypeId": 3,
                    "gamesPlayed": 6, "goalsAgainst": ga, "shotsAgainst": sa,
                    "teamName": {"default": team}, **extra}

        get.return_value.json.return_value = {"seasonTotals": [
            row("Zug U17", 15, 15),
            row("EV Zug U17", 15, 15),
            row("Other U17", 15, 15),
        ]}
        _, _, playoffs = update_stats.fetch_nhl_player_stats(123)
        line = playoffs["2022_23"]["U17-Elit"]
        self.assertEqual((line["gp"], line["ga"]), (12, 30))
        self.assertEqual(line["team"], "Zug U17 / Other U17")
        self.assertNotIn("sa", line)
        self.assertNotIn("sv_pct", line)
        get.return_value.json.return_value = {"seasonTotals": [
            row("Zug U17", 15, 15), row("EV Zug U17", 14, 14),
        ]}
        _, _, playoffs = update_stats.fetch_nhl_player_stats(123)
        self.assertEqual(playoffs["2022_23"]["U17-Elit"]["ga"], 29)

    def test_combining_goalie_stats_handles_missing_shots_and_explicit_zero_save_percentage(self):
        incomplete = {"gp": 2, "ga": 5, "sa": 5, "saves": 0}
        complete = {"gp": 3, "ga": 4, "sa": 100, "saves": 96}
        single = update_stats.combine_live_stats([incomplete])
        self.assertNotIn("sa", single)
        self.assertNotIn("saves", single)
        self.assertEqual(incomplete["sa"], 5)
        combined = update_stats.combine_live_stats([incomplete, complete])
        self.assertNotIn("sa", combined)
        self.assertNotIn("sv_pct", combined)
        zero = update_stats.combine_live_stats([{**incomplete, "sv_pct": 0.0}, complete])
        self.assertEqual(zero["sa"], 105)
        self.assertAlmostEqual(zero["sv_pct"], 96 / 105)
        self.assertEqual(update_stats.combine_live_stats([{**incomplete, "sv_pct": 0.0}])["sv_pct"], 0.0)
        self.assertEqual(update_stats.combine_live_stats([complete]), complete)

    @patch("scripts.update_stats.requests.get")
    def test_wjc_is_fetched_for_resolved_non_nhl_prospect_without_current_nhl_stats(self, get):
        get.return_value.json.return_value = {"seasonTotals": [{
            "season": 20252026, "leagueAbbrev": "WJC-20", "gameTypeId": 2,
            "gamesPlayed": 7, "points": 5, "teamName": {"default": "USA"},
        }]}
        player = {"name": "College Player", "league": "NCAA",
                  "fallback_2026_27": {"league": "NCAA", "gp": 10, "pts": 12}}
        result = update_stats.build_player(player, None, nhl_ids={"collegeplayer": {123}})
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["pts"], 12)
        self.assertEqual(result["playoff_stats_by_league_2025_26"]["WJC-20"]["gp"], 7)
        self.assertNotIn("NHL", result["stats_by_league_2026_27"])
        get.assert_called_once()

    @patch("scripts.update_stats.import_module")
    @patch("scripts.update_stats.hockey_teams")
    def test_goalie_playoffs_survive_missing_current_regular_stats_and_combine_rates(self, teams, module):
        teams.return_value = [{"team_name": "Current", "team_id": 2}]
        module.return_value.echl_player_stats.return_value.to_dicts.return_value = [
            {"season_name": "2026 Kelly Cup Playoffs", "stat_type": "playoff",
             "team_id": 1, "team_name": "Former", "games_played": "2", "wins": "2",
             "goals_against": "4", "shots_against": "50", "seconds_played": "7200"},
            {"season_name": "2026 Kelly Cup Playoffs", "stat_type": "playoff",
             "team_id": 2, "team_name": "Current", "games_played": "3", "wins": "2",
             "goals_against": "6", "shots_against": "70", "seconds_played": "10800"},
        ]
        player = {
            "name": "Goalie", "position": "G", "team": "Current", "league": "ECHL",
            "feeds": [{"provider": "hockeytech", "league": "ECHL", "player_id": 123}],
            "fallback_2026_27": {"league": "ECHL", "gp": 12, "w": 8},
        }
        with self.assertLogs(level="WARNING"):
            result = update_stats.build_player(player, None)
        stats = result["playoff_stats_by_league_2025_26"]["ECHL"]
        self.assertEqual((stats["gp"], stats["w"], stats["toi_minutes"]), (5, 4, 300))
        self.assertEqual(stats["gaa"], 2)
        self.assertAlmostEqual(stats["sv_pct"], 110 / 120)
        self.assertEqual(stats["team"], "Former / Current")
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["gp"], 12)

    @patch("scripts.update_stats.import_module")
    def test_known_hockey_id_fetches_playoffs_without_secondary_team_snapshot(self, module):
        module.return_value.ahl_player_stats.return_value.to_dicts.return_value = [
            {"season_name": "2026 Calder Cup Playoffs", "stat_type": "playoff",
             "team_id": 1, "team_name": "Barracuda", "games_played": "4", "points": "3"},
            {"season_name": "2025 Calder Cup Playoffs", "stat_type": "playoff",
             "team_id": 1, "games_played": "bad", "points": "1"},
        ]
        player = {"name": "Player", "league": "NHL", "team": "Sharks",
                  "feeds": [{"provider": "hockeytech", "league": "AHL", "player_id": 123}]}
        with self.assertLogs(level="WARNING"):
            result = update_stats.build_player(player, None)
        self.assertEqual(result["playoff_stats_by_league_2025_26"]["AHL"], {
            "league": "AHL", "team": "Barracuda", "gp": 4, "pts": 3,
        })
        self.assertNotIn("playoff_stats_by_league_2024_25", result)
        module.return_value.ahl_player_stats.assert_called_once_with(player_id=123)

    def test_combines_same_league_fallbacks(self):
        player = {
            "name": "Player", "team": "Current", "league": "OHL",
            "fallback_2026_27": [
                {"team": "Former", "league": "OHL", "gp": 10, "pts": 8},
                {"team": "Current", "league": "OHL", "gp": 5, "pts": 3},
            ],
            "baseline_2025_26": {"gp": 10, "pts": 5},
        }
        result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(update_stats.primary_stats(result, "2026_27"), {"league": "OHL", "gp": 15, "pts": 11})
        self.assertEqual(update_stats.primary_stats(result, "2025_26")["pts"], 5)
        self.assertEqual(result["stats_sources_by_league"]["2026_27"]["OHL"], {
            "type": "snapshot", "as_of": "2026-12-13"
        })
        self.assertNotIn("fallback_2026_27", result)
        self.assertNotIn("baseline_2025_26", result)
        self.assertNotIn("stats_2026_27", result)
        self.assertNotIn("stats_sources", result)

    def test_manual_feed_status_and_individual_snapshot_date(self):
        player = {
            "name": "Player", "league": "Liiga",
            "feeds": [{"provider": "liiga", "league": "Liiga"},
                      {"provider": "manual", "league": "MHL"}],
            "baseline_2025_26": {"league": "MHL", "gp": 3},
            "fallback_2026_27": {"league": "Liiga", "gp": 34},
            "fallback_as_of_2026_27": "2026-12-29",
        }
        result = update_stats.build_player(player, "2026-12-21")
        self.assertEqual([status["status"] for status in result["feed_status"]], ["snapshot", "unavailable"])
        self.assertEqual(result["stats_sources_by_league"]["2026_27"]["Liiga"]["as_of"], "2026-12-29")
        self.assertEqual(result["stats_sources_by_league"]["2025_26"]["MHL"]["as_of"], "2026-12-21")
        self.assertNotIn("fallback_as_of_2026_27", result)

    @patch("scripts.update_stats.requests.get")
    def test_live_nhl_response_replaces_matching_snapshot(self, get):
        response = Mock()
        response.json.return_value = {"featuredStats": {
            "season": 20262027,
            "regularSeason": {"subSeason": {"gamesPlayed": 10, "points": 12}},
        }}
        get.return_value = response
        player = {
            "name": "Player", "league": "NHL", "team": "Sharks",
            "feeds": [{"provider": "nhl", "league": "NHL", "player_id": 123}],
            "fallback_2026_27": [{"league": "NHL", "team": "Sharks", "pts": 5}],
        }
        result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(update_stats.primary_stats(result, "2026_27"), {
            "league": "NHL", "team": "Sharks", "gp": 10, "pts": 12
        })
        self.assertEqual(result["stats_sources_by_league"]["2026_27"]["NHL"], {"type": "nhl"})

    @patch("scripts.update_stats.requests.get", side_effect=requests.Timeout("offline"))
    def test_failed_live_request_retains_labeled_snapshot(self, get):
        player = {
            "name": "Player", "league": "NHL", "team": "Sharks",
            "feeds": [{"provider": "nhl", "league": "NHL", "player_id": 123}],
            "fallback_2026_27": [{"league": "NHL", "team": "Sharks", "pts": 5}],
        }
        with self.assertLogs(level="WARNING") as captured:
            result = update_stats.build_player(player, "2026-12-13")
        self.assertIn("Player: NHL update skipped (offline)", "\n".join(captured.output))
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["pts"], 5)
        self.assertEqual(result["stats_sources_by_league"]["2026_27"]["NHL"]["type"], "snapshot")

    def test_invalid_snapshot_time_is_not_reported_as_minutes(self):
        player = {
            "name": "Goalie", "position": "G",
            "baseline_2025_26": {"league": "OHL", "toi": "1:60"},
        }
        with self.assertLogs(level="INFO") as captured:
            result = update_stats.build_player(player, "2026-12-13")
        self.assertIn("Goalie: invalid goalie time", "\n".join(captured.output))
        self.assertNotIn("toi_minutes", update_stats.primary_stats(result, "2025_26"))
        self.assertNotIn("toi", update_stats.primary_stats(result, "2025_26"))

    def test_primary_league_uses_games_and_current_league_breaks_ties(self):
        player = {
            "name": "Player", "league": "NHL", "team": "Sharks",
            "fallback_2026_27": [
                {"league": "NHL", "team": "Sharks", "gp": 5, "pts": 1},
                {"league": "AHL", "team": "Barracuda", "gp": 12, "pts": 8},
            ],
        }
        result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["league"], "AHL")
        self.assertEqual(result["stats_by_league_2026_27"]["NHL"]["pts"], 1)
        player["fallback_2026_27"][0]["gp"] = 12
        result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["league"], "NHL")

    @patch("scripts.update_stats.fetch_hockey_stats")
    @patch("scripts.update_stats.fetch_nhl_player_stats")
    def test_refreshes_secondary_feed_and_selects_updated_totals(self, nhl, hockey):
        nhl.return_value = ("2026_27", {"gp": 6, "pts": 2}, {"2025_26": {"AHL": {"gp": 2, "pts": 1}}})
        hockey.return_value = ({"gp": 15, "pts": 10}, {"2025_26": {"AHL": {"gp": 3, "pts": 2}}})
        player = {
            "name": "Player", "league": "NHL", "team": "Sharks",
            "feeds": [
                {"provider": "nhl", "league": "NHL", "player_id": 123},
                {"provider": "hockeytech", "league": "AHL"},
            ],
            "fallback_2026_27": [
                {"league": "NHL", "team": "Sharks", "gp": 5, "pts": 1},
                {"league": "AHL", "team": "Barracuda", "gp": 12, "pts": 8},
            ],
        }
        result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(hockey.call_args.args[0]["team"], "Barracuda")
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["league"], "AHL")
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["gp"], 15)
        self.assertEqual(result["stats_by_league_2026_27"]["NHL"]["pts"], 2)
        self.assertEqual(result["stats_sources_by_league"]["2026_27"]["AHL"], {"type": "hockeytech"})
        self.assertEqual(result["playoff_stats_by_league_2025_26"]["AHL"]["pts"], 2)
        player["feeds"].reverse()
        reversed_result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(reversed_result["playoff_stats_by_league_2025_26"], result["playoff_stats_by_league_2025_26"])

    @patch("scripts.update_stats.fetch_hockey_stats", side_effect=ValueError("not on roster"))
    def test_failed_secondary_feed_keeps_its_snapshot(self, hockey):
        player = {
            "name": "Player", "league": "NHL", "team": "Sharks",
            "feeds": [{"provider": "hockeytech", "league": "AHL"}],
            "fallback_2026_27": [
                {"league": "NHL", "team": "Sharks", "gp": 5, "pts": 1},
                {"league": "AHL", "team": "Barracuda", "gp": 12, "pts": 8},
            ],
        }
        with self.assertLogs(level="INFO") as captured:
            result = update_stats.build_player(player, "2026-12-13")
        self.assertIn("Player: AHL update skipped (not on roster)", "\n".join(captured.output))
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["league"], "AHL")
        self.assertEqual(result["stats_by_league_2026_27"]["AHL"]["pts"], 8)
        self.assertEqual(result["stats_sources_by_league"]["2026_27"]["AHL"], {"type": "snapshot", "as_of": "2026-12-13"})

    @patch("scripts.update_stats.fetch_nhl_player_stats", return_value=("2025_26", {"gp": 20, "pts": 10}, {}))
    def test_old_nhl_response_does_not_replace_baseline(self, nhl):
        player = {
            "name": "Player", "league": "NHL", "team": "Sharks",
            "feeds": [{"provider": "nhl", "league": "NHL", "player_id": 123}],
            "baseline_2025_26": {"league": "OHL", "gp": 15, "pts": 9},
        }
        with self.assertLogs(level="WARNING"):
            result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(update_stats.primary_stats(result, "2025_26")["league"], "OHL")

    @patch("scripts.update_stats.import_module")
    @patch("scripts.update_stats.hockey_teams")
    def test_hockeytech_combines_multiple_teams_in_same_league(self, teams, module):
        teams.return_value = [{"team_name": "Current", "team_id": 2}]
        module.return_value.ohl_player_stats.return_value.to_dicts.return_value = [
            {"season_name": "2026 - 27 Regular Season", "stat_type": "regular",
             "team_id": 1, "games_played": "10", "points": "8"},
            {"season_name": "2026 - 27 Regular Season", "stat_type": "regular",
             "team_id": 2, "games_played": "5", "points": "3"},
        ]
        result, playoffs = update_stats.fetch_hockey_stats(
            {"name": "Player", "team": "Current"}, {"league": "OHL", "player_id": 123}, 2026
        )
        self.assertEqual(result, {"gp": 15, "pts": 11})
        self.assertEqual(playoffs, {})

    @patch("scripts.update_stats.fetch_nhl_player_stats")
    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_nhl_missing_id_is_resolved_and_live_stats_are_used(self, get, sleep, fetch_stats):
        draft = Mock()
        draft.json.return_value = {"picks": [{
            "teamAbbrev": "SJS", "playerId": 123,
            "firstName": {"default": "Haoxi"}, "lastName": {"default": "Wang"},
        }]}
        roster = Mock()
        roster.json.return_value = {"forwards": [], "defensemen": [], "goalies": []}
        get.side_effect = [draft, roster, roster]
        player = {
            "name": "Haoxi (Simon) Wang", "league": "NHL", "team": "Sharks",
            "draft": {"year": 2025},
            "feeds": [{"provider": "nhl", "league": "NHL", "player_id": None}],
            "fallback_2026_27": [{"league": "NHL", "team": "Sharks", "gp": 4, "pts": 1}],
        }
        ids = update_stats.build_nhl_id_lookup([player])
        self.assertEqual(update_stats.resolve_nhl_id(player, ids), 123)
        fetch_stats.return_value = ("2026_27", {"gp": 5, "pts": 4}, {})
        result = update_stats.build_player(player, "2026-12-13", nhl_ids=ids)
        fetch_stats.assert_called_once_with(123)
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["pts"], 4)

    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_non_nhl_player_id_is_resolved_from_prospects_roster(self, get, sleep):
        roster = Mock()
        roster.json.return_value = {"forwards": [], "defensemen": [], "goalies": []}
        prospects = Mock()
        prospects.json.return_value = {"forwards": [{
            "id": 123, "firstName": {"default": "College"}, "lastName": {"default": "Player"},
        }]}
        get.side_effect = [roster, prospects]
        player = {"name": "College Player", "league": "NCAA"}
        ids = update_stats.build_nhl_id_lookup([player])
        self.assertEqual(update_stats.resolve_nhl_id(player, ids), 123)
        self.assertTrue(get.call_args.args[0].endswith("/prospects/SJS"))

    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_nhl_search_resolves_recent_draftee_when_draft_pick_has_no_id(self, get, sleep):
        draft, roster, search = Mock(), Mock(), Mock()
        draft.json.return_value = {"picks": [{
            "teamAbbrev": "SJS", "firstName": {"default": "Ryan"}, "lastName": {"default": "Lin"},
        }]}
        roster.json.return_value = {"forwards": [], "defensemen": [], "goalies": []}
        search.json.return_value = [
            {"playerId": "456", "name": "Ryan Lin", "teamAbbrev": "SJS"},
            {"playerId": "789", "name": "Ryan Lindgren", "teamAbbrev": "SJS"},
            {"playerId": "999", "name": "Ryan Lin", "teamAbbrev": "BOS"},
        ]
        get.side_effect = [draft, roster, roster, search]
        player = {"name": "Ryan Lin", "league": "NCAA", "draft": {"year": 2026}}
        ids = update_stats.build_nhl_id_lookup([player])
        self.assertEqual(update_stats.resolve_nhl_id(player, ids), 456)
        self.assertEqual(get.call_args.args[0], update_stats.NHL_PLAYER_SEARCH)
        self.assertEqual(get.call_args.kwargs["params"]["q"], "Lin")

    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_nhl_roster_accepts_verified_transliteration_variants_without_search(self, get, sleep):
        roster = Mock()
        roster.json.return_value = {"forwards": [{
            "id": 8484477, "firstName": {"default": "Yegor"}, "lastName": {"default": "Rimashevskiy"},
        }]}
        get.side_effect = [roster, roster]
        player = {"name": "Yegor Rimashevsky"}
        ids = update_stats.build_nhl_id_lookup([player])
        for name in ("Yegor Rimashevsky", "Egor Rimashevsky", "Yegor Rimashevskiy"):
            self.assertEqual(update_stats.resolve_nhl_id({"name": name}, ids), 8484477)
        self.assertEqual(get.call_count, 2)

    @patch("scripts.update_stats.requests.get")
    def test_nhl_search_rejects_ambiguous_unrelated_and_invalid_results(self, get):
        player = {"name": "Keaton Verhoeff"}
        for rows in (
            [{"playerId": "123", "name": "Keaton Verhoeff", "teamAbbrev": "SJS"},
             {"playerId": "456", "name": "Keaton Verhoeff", "teamAbbrev": "SJS"}],
            [{"playerId": "123", "name": "Keaton Other", "teamAbbrev": "SJS"}],
            [{"playerId": "123", "name": "Keaton Verhoeff", "teamAbbrev": "BOS"}],
            [],
        ):
            with self.subTest(rows=rows), self.assertLogs(level="WARNING"):
                get.return_value.json.return_value = rows
                self.assertIsNone(update_stats.search_nhl_id(player))
        get.return_value.json.return_value = {"players": []}
        with self.assertRaisesRegex(ValueError, "invalid player list"):
            update_stats.search_nhl_id(player)

    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_nhl_search_failure_is_reported_without_inventing_an_id(self, get, sleep):
        roster = Mock()
        roster.json.return_value = {}
        get.side_effect = [roster, roster, requests.Timeout("offline")]
        with self.assertLogs(level="WARNING") as logs:
            ids = update_stats.build_nhl_id_lookup([{"name": "Missing Player"}])
        self.assertEqual(ids, {})
        self.assertTrue(any("NHL player search failed" in message and "offline" in message
                            for message in logs.output))

    def test_playoff_cutoff_keeps_d_minus_one_and_later_without_changing_regular_history(self):
        player = {
            "name": "Player", "draft": {"year": 2026},
            "baseline_2023_24": {"league": "WHL", "gp": 20, "pts": 10},
            "playoff_stats_by_league_2023_24": {"WHL": {"gp": 4, "pts": 0}},
            "playoff_stats_by_league_2024_25": {"WHL": {"gp": 11, "pts": 10}},
            "playoff_stats_by_league_2025_26": {"WJC-20": {"gp": 5, "pts": 4}},
            "playoff_stats_sources_by_league": {
                "2023_24": {"WHL": {"type": "hockeytech"}},
                "2024_25": {"WHL": {"type": "hockeytech"}},
                "2025_26": {"WJC-20": {"type": "nhl"}},
            },
        }
        result = update_stats.build_player(player, None)
        self.assertNotIn("playoff_stats_by_league_2023_24", result)
        self.assertNotIn("2023_24", result["playoff_stats_sources_by_league"])
        self.assertEqual(result["playoff_stats_by_league_2024_25"]["WHL"]["gp"], 11)
        self.assertEqual(result["playoff_stats_by_league_2025_26"]["WJC-20"]["pts"], 4)
        self.assertEqual(result["stats_by_league_2023_24"]["WHL"]["gp"], 20)
        self.assertIn("2023_24", player["playoff_stats_sources_by_league"])
        self.assertIn("playoff_stats_by_league_2023_24", player)
        player["draft"]["year"] = None
        self.assertIn("playoff_stats_by_league_2023_24", update_stats.build_player(player, None))
        player["draft"]["draft_eligible_year"] = 2026
        self.assertNotIn("playoff_stats_by_league_2023_24", update_stats.build_player(player, None))
        self.assertIn("playoff_stats_by_league_2024_25", update_stats.build_player(player, None))

    @patch("scripts.update_stats.requests.get")
    def test_resolved_player_without_qualifying_postseason_does_not_get_invented_stats(self, get):
        get.return_value.json.return_value = {"seasonTotals": [
            {"season": 20222023, "leagueAbbrev": "HPHL 15U", "gameTypeId": 3,
             "gamesPlayed": 5, "points": 15},
            {"season": 20242025, "leagueAbbrev": "WJC-18", "gameTypeId": 2,
             "gamesPlayed": 7, "points": 5},
            {"season": 20252026, "leagueAbbrev": "NCAA", "gameTypeId": 2,
             "gamesPlayed": 40, "points": 20},
        ]}
        player = {"name": "Cole McKinney", "draft": {"year": 2025}, "wjc_roster": True,
                  "fallback_2026_27": {"league": "NCAA", "gp": 17, "pts": 15}}
        result = update_stats.build_player(player, None, nhl_ids={"colemckinney": {8485407}})
        self.assertFalse(any(key.startswith("playoff_stats_by_league_") for key in result))
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["pts"], 15)
        get.assert_called_once()

    @patch("scripts.update_stats.fetch_nhl_player_stats")
    def test_current_wjc_snapshot_survives_omission_and_is_replaced_by_live_stats(self, fetch):
        player = {
            "name": "Player",
            "playoff_stats_by_league_2026_27": {"WJC-20": {"gp": 2, "pts": 1}},
            "playoff_stats_sources_by_league": {
                "2026_27": {"WJC-20": {"type": "snapshot", "as_of": "2026-12-29"}}
            },
        }
        fetch.return_value = (None, {}, {})
        result = update_stats.build_player(player, None, nhl_ids={"player": {123}})
        self.assertEqual(result["playoff_stats_by_league_2026_27"]["WJC-20"]["gp"], 2)
        self.assertEqual(result["playoff_stats_sources_by_league"]["2026_27"]["WJC-20"]["type"], "snapshot")
        fetch.return_value = (None, {}, {"2026_27": {"WJC-20": {"gp": 3, "pts": 2}}})
        result = update_stats.build_player(player, None, nhl_ids={"player": {123}})
        self.assertEqual(result["playoff_stats_by_league_2026_27"]["WJC-20"]["gp"], 3)
        self.assertEqual(result["playoff_stats_sources_by_league"]["2026_27"]["WJC-20"]["type"], "nhl")

    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_ncaa_scraper_matches_nickname_and_parses_skater_stats(self, get, sleep):
        index = Mock()
        index.text = '<a href="/stats/team/bu/">Boston University</a>'
        page = Mock()
        page.text = """
          <table><thead><tr><th>Name, Yr</th><th>GP</th><th>G</th><th>A</th>
          <th>Pts.</th><th>+/-</th><th>PIM</th></tr></thead>
          <tbody><tr><td>Simon Wang, F, Fr</td><td>18</td><td>3</td><td>7</td>
          <td>10</td><td>2</td><td>4</td></tr></tbody></table>
        """
        get.side_effect = [index, page]
        stats = update_stats.NcaaStatsCache().get_player(
            "boston-university", "Haoxi (Simon) Wang", "Boston Univ.", False
        )
        self.assertEqual(stats, {
            "league": "NCAA", "team": "Boston Univ.", "gp": 18,
            "g": 3, "a": 7, "pts": 10, "p_gp": 0.56,
            "plus_minus": 2, "pim": 4,
        })

    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_ncaa_scraper_normalizes_goalie_save_percentage(self, get, sleep):
        index = Mock()
        index.text = '<a href="/stats/team/und/">North Dakota</a>'
        page = Mock()
        page.text = """
          <table><tr><th>Name, Yr</th><th>GP</th><th>G</th><th>A</th><th>Pts.</th></tr>
          <tr><td>Goalie Example, G, Fr</td><td>1</td><td>0</td><td>0</td><td>0</td></tr></table>
          <table><tr><th>Name, Yr</th><th>GP</th><th>W</th><th>GAA</th>
          <th>SV%</th></tr><tr><td>Goalie Example, G, Fr</td><td>12</td>
          <td>8</td><td>1.90</td><td>93.4</td></tr></table>
        """
        get.side_effect = [index, page]
        stats = update_stats.NcaaStatsCache().get_player(
            "north-dakota", "Goalie Example", "North Dakota", True
        )
        self.assertEqual(stats, {
            "league": "NCAA", "team": "North Dakota", "gp": 12,
            "w": 8, "gaa": 1.9, "sv_pct": 0.934,
        })

    @patch("scripts.update_stats.requests.get")
    def test_ncaa_league_average_weights_team_goals_by_shots(self, get):
        get.return_value.text = """
          <title>2026-27 National Team Statistics</title>
          <table><thead><tr><th>Team</th><th>GA</th><th>ShA</th></tr></thead>
          <tbody><tr><td>One</td><td>5</td><td>50</td></tr>
          <tr><td>Two</td><td>10</td><td>200</td></tr></tbody></table>
        """
        get.return_value.text = get.return_value.text.replace("<td>200</td>", "<td>1,200</td>")
        self.assertAlmostEqual(update_stats.fetch_ncaa_league_save_percentage(2027), 1 - 15 / 1250)
        with self.assertRaises(ValueError):
            update_stats.fetch_ncaa_league_save_percentage(2026)

    @patch("scripts.update_stats.hockeytech_api")
    @patch("scripts.update_stats.hockey_teams")
    @patch("scripts.update_stats.resolve_season_id", return_value=88)
    def test_hockey_league_average_uses_team_totals_once(self, resolve, teams, api):
        teams.return_value = [{"team_code": "ONE"}, {"team_code": "TWO"}]
        api.return_value = [{"sections": [{"data": [
            {"row": {"player_id": "1", "team_code": "ONE", "shots": "100", "goals_against": "9"},
             "teams": [{"team_code": "ONE", "shots": "40", "goals_against": "4"},
                       {"team_code": "TWO", "shots": "60", "goals_against": "5"}]},
            {"row": {"player_id": "2", "team_code": "TWO", "shots": "1,100", "goals_against": "111"}},
            {"row": {"player_id": "3", "team_code": "OTHER", "shots": "50", "goals_against": "20"}},
        ]}]}]
        self.assertAlmostEqual(update_stats.fetch_hockey_league_save_percentage("OHL", 2027), 0.9)
        api.return_value[0]["sections"][0]["data"].append(api.return_value[0]["sections"][0]["data"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            update_stats.fetch_hockey_league_save_percentage("OHL", 2027)

    @patch("scripts.update_stats.import_module")
    @patch("scripts.update_stats.hockey_teams")
    def test_live_goalie_stats_keep_exact_shots_goals_and_seconds(self, teams, module):
        teams.return_value = [{"team_name": "Current", "team_id": 2}]
        module.return_value.ohl_player_stats.return_value.to_dicts.return_value = [{
            "season_name": "2026-27 Regular Season", "stat_type": "regular", "team_id": 2,
            "games_played": "10", "goals_against": "20", "saves": "280",
            "shots_against": "300", "seconds_played": "35000",
        }]
        stats, _ = update_stats.fetch_hockey_stats(
            {"name": "Goalie", "team": "Current"}, {"league": "OHL", "player_id": 123}, 2026
        )
        self.assertEqual(stats["ga"], 20)
        self.assertEqual(stats["sa"], 300)
        self.assertAlmostEqual(stats["toi_minutes"], 35000 / 60)

    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_ncaa_goalie_live_totals_include_minutes_and_shots(self, get, sleep):
        index, page = Mock(), Mock()
        index.text = '<a href="/stats/team/und/">North Dakota</a>'
        page.text = """
          <table><tr><th>Name, Yr</th><th>GP</th><th>GA</th><th>MIN</th><th>SV</th><th>SV%</th></tr>
          <tr><td>Goalie Example, Fr</td><td>12</td><td>20</td><td>700</td><td>300</td><td>.938</td></tr></table>
        """
        get.side_effect = [index, page]
        stats = update_stats.NcaaStatsCache().get_player("north-dakota", "Goalie Example", "North Dakota", True)
        self.assertEqual((stats["ga"], stats["sa"], stats["toi_minutes"]), (20, 320, 700))

    @patch("scripts.update_stats.fetch_hockey_stats", side_effect=update_stats.SportsDataverseError("offline"))
    def test_sportsdataverse_error_keeps_snapshot(self, hockey):
        player = {
            "name": "Goalie", "position": "G", "league": "OHL", "team": "Current",
            "feeds": [{"provider": "hockeytech", "league": "OHL"}],
            "fallback_2026_27": [{"league": "OHL", "team": "Current", "gp": 5}],
        }
        with self.assertLogs(level="WARNING"):
            result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(update_stats.primary_stats(result, "2026_27")["gp"], 5)
        self.assertEqual(result["stats_sources_by_league"]["2026_27"]["OHL"]["type"], "snapshot")

    @patch("scripts.update_stats.time.sleep")
    @patch("scripts.update_stats.requests.get")
    def test_ncaa_goalie_minutes_accept_clock_decimal_and_commas(self, get, sleep):
        index, page = Mock(), Mock()
        index.text = '<a href="/stats/team/und/">North Dakota</a>'
        page.text = """
          <table><tr><th>Name</th><th>GP</th><th>GA</th><th>MIN</th><th>SV</th><th>SV%</th></tr>
          <tr><td>Clock Goalie</td><td>12</td><td>20</td><td>819:36</td><td>1,042</td><td>.981</td></tr>
          <tr><td>Decimal Goalie</td><td>12</td><td>20</td><td>1,200.5</td><td>300</td><td>.938</td></tr>
          <tr><td>Invalid Goalie</td><td>12</td><td>20</td><td>1:60</td><td>300</td><td>.938</td></tr></table>
        """
        get.side_effect = [index, page]
        cache = update_stats.NcaaStatsCache()
        with self.assertLogs(level="WARNING"):
            clock = cache.get_player("north-dakota", "Clock Goalie", "North Dakota", True)
        decimal = cache.get_player("north-dakota", "Decimal Goalie", "North Dakota", True)
        invalid = cache.get_player("north-dakota", "Invalid Goalie", "North Dakota", True)
        self.assertEqual((clock["toi_minutes"], clock["sa"]), (819.6, 1062))
        self.assertEqual(decimal["toi_minutes"], 1200.5)
        self.assertNotIn("toi_minutes", invalid)

    @patch("scripts.update_stats.fetch_hockey_stats", return_value=({"gp": 10, "toi_seconds": 35000}, {}))
    def test_build_player_normalizes_goalie_time_without_mutating_snapshots(self, hockey):
        player = {
            "name": "Goalie", "position": "G", "league": "OHL", "team": "Current",
            "feeds": [{"provider": "hockeytech", "league": "OHL"}],
            "baseline_2024_25": {"league": "OHL", "toi": "819:36"},
            "baseline_2025_26": [{"league": "OHL", "gp": 2, "toi": "60:30"}],
            "fallback_2026_27": [{"league": "OHL", "team": "Current", "gp": 5, "toi": "100:00"}],
        }
        result = update_stats.build_player(player, "2026-12-13")
        self.assertEqual(update_stats.primary_stats(result, "2024_25")["toi_minutes"], 819.6)
        self.assertEqual(result["stats_by_league_2025_26"]["OHL"]["toi_minutes"], 60.5)
        self.assertAlmostEqual(update_stats.primary_stats(result, "2026_27")["toi_minutes"], 35000 / 60)
        for stats in (update_stats.primary_stats(result, season) for season in ("2024_25", "2025_26", "2026_27")):
            self.assertNotIn("toi", stats)
            self.assertNotIn("toi_seconds", stats)
        self.assertEqual(player["baseline_2024_25"]["toi"], "819:36")

    def test_parse_comma_formatted_clock_minutes(self):
        self.assertEqual(update_stats.parse_minutes("1,024:15"), 1024.25)
        for value in ("10,24:15", "1,024:60"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                update_stats.parse_minutes(value)


if __name__ == "__main__":
    unittest.main()
