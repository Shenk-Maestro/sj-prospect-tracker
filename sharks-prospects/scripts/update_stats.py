import json
import logging
import math
import os
import re
import tempfile
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from sportsdataverse.errors import SportsDataverseError
from sportsdataverse.hockeytech import hockeytech_api, resolve_season_id

NHL_API = "https://api-web.nhle.com/v1"
NHL_PLAYER_SEARCH = "https://search.d3.nhle.com/api/v1/search/player"
CHN_STATS_INDEX = "https://www.collegehockeynews.com/stats/"
HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; SharksProspectTracker/1.0)",
    "Accept-Language": "en-US,en;q=0.9",
}
REQUEST_DELAY = 0.35
PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_DIR / "data" / "prospects_config.json"
OUTPUT_PATH = PROJECT_DIR / "site" / "latest.json"
# College Hockey sites reset connections from GitHub runners, so CI relies on this.
NCAA_CACHE_PATH = PROJECT_DIR / "data" / "ncaa_cache.json"
HISTORICAL_SAVE_PERCENTAGES = {
    "2025_26": {"OHL": 0.8962, "QMJHL": 0.8946, "WHL": 0.8935, "NHL": 0.897},
}
NHLE_FACTORS = {
    "NHL": 1, "AHL": 0.47, "OHL": 0.30, "WHL": 0.29, "KHL": 0.73,
    "MHL": 0.31, "SHL": 0.67, "LIIGA": 0.60, "NCAA": 0.41, "ECHL": 0.32,
}

NCAA_SLUG_ALIASES = {
    "north-dakota": ["north dakota"],
    "denver": ["denver"],
    "boston-university": ["boston university"],
    "michigan": ["michigan"],
    "boston-college": ["boston college"],
    "colorado-college": ["colorado college"],
    "umass-lowell": ["umass lowell", "massachusetts lowell", "mass lowell"],
    "notre-dame": ["notre dame"],
    "harvard": ["harvard"],
    "cornell": ["cornell"],
    "connecticut": ["connecticut", "uconn"],
    "penn-state": ["penn state"],
    "michigan-state": ["michigan state"],
    "quinnipiac": ["quinnipiac"],
}


def validate_config(config: dict) -> None:
    if not isinstance(config, dict):
        raise ValueError("prospects_config.json must contain a JSON object")
    prospects = config.get("prospects")
    if not isinstance(prospects, list) or not prospects:
        raise ValueError("prospects_config.json must contain a non-empty prospects array")
    ids = set()
    for player in prospects:
        if not isinstance(player, dict):
            raise ValueError("Each prospect must be a JSON object")
        player_id = player.get("id")
        name = player.get("name")
        if not isinstance(player_id, str) or not player_id.strip():
            raise ValueError("Each prospect must have a non-empty string id")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"Prospect {player_id} must have a non-empty string name")
        if player_id in ids:
            raise ValueError(f"Duplicate prospect id: {player_id}")
        ids.add(player_id)


def validate_payload(payload: dict) -> None:
    if not isinstance(payload, dict):
        raise ValueError("Payload must be a JSON object")
    prospects = payload.get("prospects")
    if not isinstance(prospects, list):
        raise ValueError("Payload prospects must be an array")
    if not isinstance(payload.get("updated_at_utc"), str):
        raise ValueError("Payload updated_at_utc must be a string")
    if not isinstance(payload.get("league_save_percentages"), dict):
        raise ValueError("Payload league_save_percentages must be an object")
    if not isinstance(payload.get("weekly_baseline"), dict):
        raise ValueError("Payload weekly_baseline must be an object")


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def normalized(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in value if char.isalnum() and not unicodedata.combining(char))


def name_keys(value: str) -> set[str]:
    cleaned = re.sub(r"\s+", " ", value.strip())
    cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", cleaned).strip()
    cleaned = re.sub(
        r"\s*,\s*(?:F|D|G|Fr|So|Jr|Sr|Gr|Grad)\.?"
        r"(?:\s*,\s*(?:Fr|So|Jr|Sr|Gr|Grad)\.?)?$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    variants = {cleaned}
    nickname = re.match(r"^(\S+)\s*\(([^)]+)\)\s+(.+)$", cleaned)
    if nickname:
        first, alternate, last = nickname.groups()
        variants.update((f"{first} {last}", f"{alternate} {last}"))
    return {key for variant in variants if (key := normalized(variant))}


def nhl_name_keys(value: str) -> set[str]:
    return {
        re.sub(r"skiy$", "sky", re.sub(r"^(?:ye|e)gor", "egor", key))
        for key in name_keys(value)
    }


def search_nhl_id(player: dict) -> int | None:
    response = requests.get(
        NHL_PLAYER_SEARCH,
        params={"culture": "en-us", "limit": 100, "q": player["name"].split()[-1]},
        timeout=15,
    )
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("NHL player search returned an invalid player list")
    keys = nhl_name_keys(player["name"])
    candidates = {
        int(row["playerId"]) for row in rows
        if row.get("playerId")
        and (row.get("teamAbbrev") or row.get("lastTeamAbbrev")) == "SJS"
        and keys.intersection(nhl_name_keys(row.get("name") or ""))
    }
    if len(candidates) == 1:
        return candidates.pop()
    logging.warning("%s: NHL player search %s", player["name"],
                    "was ambiguous" if candidates else "found no matching Sharks player")
    return None


def parse_int(value, default=0):
    try:
        return int(float(value)) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def parse_float(value, default=0.0):
    try:
        return float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def parse_count(value):
    text = str(value).strip()
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)", text):
        raise ValueError(f"Invalid count: {value!r}")
    return int(text.replace(",", ""))


def parse_minutes(value):
    text = str(value).strip()
    match = re.fullmatch(r"(\d+|\d{1,3}(?:,\d{3})+):([0-5]\d)", text)
    if match:
        minutes = int(match.group(1).replace(",", "")) + int(match.group(2)) / 60
    elif re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", text):
        minutes = float(text.replace(",", ""))
    else:
        raise ValueError(f"Invalid minutes: {value!r}")
    if not math.isfinite(minutes):
        raise ValueError(f"Invalid minutes: {value!r}")
    return float(minutes)


def normalize_stat_time(stats, player_name):
    result = dict(stats)
    for field in ("toi_minutes", "toi_seconds", "toi"):
        value = result.get(field)
        if value is not None and value != "":
            try:
                result["toi_minutes"] = (
                    parse_count(value) / 60 if field == "toi_seconds" else parse_minutes(value)
                )
            except ValueError as exc:
                result.pop("toi_minutes", None)
                logging.warning("%s: invalid goalie time: %s", player_name, exc)
            break
    result.pop("toi_seconds", None)
    result.pop("toi", None)
    return result


def build_nhl_id_lookup(prospects: list[dict]) -> dict[str, set[int]]:
    missing = [
        player for player in prospects
        if not any(feed.get("provider") == "nhl" and feed.get("player_id")
                   for feed in player.get("feeds", []))
    ]
    years = sorted({
        int(player["draft"]["year"]) for player in missing
        if player.get("draft", {}).get("year")
    })
    lookup: dict[str, set[int]] = {}

    def add(first: str, last: str, player_id) -> None:
        if not player_id or not (first or last):
            return
        for key in nhl_name_keys(f"{first} {last}"):
            lookup.setdefault(key, set()).add(int(player_id))

    for year in years:
        try:
            response = requests.get(f"{NHL_API}/draft/picks/{year}/all", timeout=15)
            response.raise_for_status()
            for pick in response.json().get("picks", []):
                if pick.get("teamAbbrev") == "SJS":
                    add(
                        pick.get("firstName", {}).get("default", ""),
                        pick.get("lastName", {}).get("default", ""),
                        pick.get("playerId"),
                    )
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            logging.warning("NHL draft ID lookup failed for %s: %s", year, exc)
        time.sleep(REQUEST_DELAY)

    for endpoint in ("roster/SJS/current", "prospects/SJS"):
        try:
            response = requests.get(f"{NHL_API}/{endpoint}", timeout=15)
            response.raise_for_status()
            roster = response.json()
            for group in ("forwards", "defensemen", "goalies"):
                for player in roster.get(group, []):
                    add(
                        player.get("firstName", {}).get("default", ""),
                        player.get("lastName", {}).get("default", ""),
                        player.get("id"),
                    )
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            logging.warning("NHL %s ID lookup failed: %s", endpoint, exc)
        time.sleep(REQUEST_DELAY)
    for player in missing:
        if resolve_nhl_id(player, lookup) is not None:
            continue
        try:
            player_id = search_nhl_id(player)
            if player_id is not None:
                for key in nhl_name_keys(player["name"]):
                    lookup.setdefault(key, set()).add(player_id)
                logging.info("%s: resolved NHL player ID %s using player search", player["name"], player_id)
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            logging.warning("%s: NHL player search failed: %s", player["name"], exc)
        time.sleep(REQUEST_DELAY)
    return lookup


def resolve_nhl_id(player: dict, lookup: dict[str, set[int]]) -> int | None:
    candidates = set()
    for key in nhl_name_keys(player["name"]):
        candidates.update(lookup.get(key, set()))
    if len(candidates) == 1:
        return candidates.pop()
    if candidates:
        logging.warning("%s: NHL ID lookup was ambiguous", player["name"])
    return None


class NcaaStatsCache:
    def __init__(self):
        self._team_urls = None
        self._parsed_teams = {}

    def _discover_team_urls(self):
        if self._team_urls is not None:
            return self._team_urls
        urls = {}
        try:
            response = requests.get(CHN_STATS_INDEX, headers=HTTP_HEADERS, timeout=20)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            for link in soup.find_all("a", href=True):
                if "/stats/team/" in link["href"]:
                    label = link.get_text(" ", strip=True)
                    if label:
                        urls[normalized(label)] = urljoin(CHN_STATS_INDEX, link["href"])
            time.sleep(REQUEST_DELAY)
        except requests.RequestException as exc:
            logging.warning("College Hockey News index fetch failed: %s", exc)
        self._team_urls = urls
        return urls

    def _resolve_team_url(self, team_slug):
        urls = self._discover_team_urls()
        aliases = NCAA_SLUG_ALIASES.get(team_slug, [team_slug.replace("-", " ")])
        for alias in aliases:
            key = normalized(alias)
            if key in urls:
                return urls[key]
            matches = {url for label, url in urls.items() if key in label}
            if len(matches) == 1:
                return matches.pop()
        return None

    def get_player(self, team_slug, player_name, team_label, is_goalie):
        if team_slug not in self._parsed_teams:
            self._parsed_teams[team_slug] = self._fetch_team_table(team_slug, team_label)
        keys = name_keys(player_name)
        matches = [
            row for row in self._parsed_teams[team_slug]
            if keys.intersection(row["_name_keys"]) and row["_is_goalie"] == is_goalie
        ]
        if len(matches) != 1:
            if matches:
                logging.warning("%s: NCAA name match was ambiguous on %s", player_name, team_label)
            return None
        row = matches[0]
        return {key: value for key, value in row.items() if not key.startswith("_")}

    def _fetch_team_table(self, team_slug, team_label):
        url = self._resolve_team_url(team_slug)
        if not url:
            logging.warning("Could not find College Hockey News stats page for %s", team_label)
            return []
        try:
            response = requests.get(url, headers=HTTP_HEADERS, timeout=20)
            response.raise_for_status()
            time.sleep(REQUEST_DELAY)
        except requests.RequestException as exc:
            logging.warning("College Hockey News fetch failed for %s: %s", team_label, exc)
            return []

        parsed = []
        soup = BeautifulSoup(response.text, "html.parser")
        for table in soup.find_all("table"):
            headers = [
                re.sub(r"[^A-Z0-9+/%-]", "", cell.get_text(" ", strip=True).upper())
                for cell in table.find_all("th")
            ]
            headers = ["PLAYER" if header in {"NAME", "NAMEYR"} else header for header in headers]
            if not headers:
                continue
            goalie_table = "SV%" in headers or "GAA" in headers
            if not goalie_table and not ("PTS" in headers and "GP" in headers):
                continue
            columns = {header: index for index, header in enumerate(headers)}
            name_column = columns.get("PLAYER", columns.get("NAME", 0))
            for row in table.find_all("tr"):
                cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
                if len(cells) < len(headers) or name_column >= len(cells):
                    continue
                player_name = cells[name_column]
                if not player_name or player_name.casefold() in {"totals", "team", "opponents"}:
                    continue
                gp = parse_int(cells[columns["GP"]]) if "GP" in columns else 0
                if goalie_table:
                    sv_pct = parse_float(cells[columns["SV%"]]) if "SV%" in columns else 0.0
                    if sv_pct > 1:
                        sv_pct /= 100
                    stats = {
                        "league": "NCAA", "team": team_label, "gp": gp,
                        "w": parse_int(cells[columns["W"]]) if "W" in columns else 0,
                        "gaa": parse_float(cells[columns["GAA"]]) if "GAA" in columns else 0.0,
                        "sv_pct": round(sv_pct, 3),
                    }
                    for column, field in (("L", "l"), ("T", "ot"), ("OT", "ot"), ("SH", "so"), ("SO", "so")):
                        if column in columns:
                            stats[field] = parse_int(cells[columns[column]])
                    for column, field in (("GA", "ga"), ("SV", "saves"), ("MIN", "toi_minutes")):
                        if column in columns:
                            value = cells[columns[column]].strip()
                            if value and value not in {"-", "—"}:
                                try:
                                    stats[field] = parse_minutes(value) if column == "MIN" else parse_count(value)
                                except ValueError as exc:
                                    logging.warning("%s: invalid NCAA %s: %s", player_name, column, exc)
                    if "ga" in stats and "saves" in stats:
                        stats["sa"] = stats["ga"] + stats["saves"]
                else:
                    goals = parse_int(cells[columns["G"]]) if "G" in columns else 0
                    assists = parse_int(cells[columns["A"]]) if "A" in columns else 0
                    points = parse_int(cells[columns["PTS"]])
                    stats = {
                        "league": "NCAA", "team": team_label, "gp": gp,
                        "g": goals, "a": assists, "pts": points,
                        "p_gp": round(points / gp, 2) if gp else 0.0,
                        "plus_minus": parse_int(cells[columns["+/-"]]) if "+/-" in columns else 0,
                        "pim": parse_int(cells[columns["PIM"]]) if "PIM" in columns else 0,
                    }
                parsed.append({
                    **stats,
                    "_name_keys": name_keys(player_name),
                    "_is_goalie": goalie_table,
                })
        return parsed


@lru_cache(maxsize=None)
def hockey_teams(league: str, end_year: int) -> list:
    module = import_module(f"sportsdataverse.hockey.{league.lower()}")
    return getattr(module, f"{league.lower()}_teams")(season=end_year).to_dicts()


@lru_cache(maxsize=None)
def hockey_roster(league: str, team_id: int, end_year: int) -> list:
    module = import_module(f"sportsdataverse.hockey.{league.lower()}")
    return getattr(module, f"{league.lower()}_team_roster")(
        team_id=team_id, season=end_year
    ).to_dicts()


def sanitize_goalie_shots(stats: dict) -> dict:
    result = dict(stats)
    ga, sa = result.get("ga"), result.get("sa")
    if (result.get("sv_pct") is None
            and isinstance(ga, (int, float)) and not isinstance(ga, bool)
            and isinstance(sa, (int, float)) and not isinstance(sa, bool)
            and ga > 0 and sa <= ga):
        result.pop("sa", None)
        result.pop("saves", None)
    return result


def combine_live_stats(lines: list[dict]) -> dict:
    lines = [sanitize_goalie_shots(line) for line in lines]
    if len(lines) == 1:
        return lines[0]
    stats = {}
    for field in ("gp", "g", "a", "pts", "plus_minus", "pim", "w", "l", "ot",
                  "so", "ga", "sa", "saves", "toi_minutes"):
        values = [line.get(field) for line in lines]
        if all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in values):
            stats[field] = sum(values)
    if stats.get("toi_minutes", 0) > 0 and "ga" in stats:
        stats["gaa"] = stats["ga"] * 60 / stats["toi_minutes"]
    if stats.get("sa", 0) > 0:
        saves = stats.get("saves")
        if saves is None and "ga" in stats:
            saves = stats["sa"] - stats["ga"]
        if saves is not None:
            stats["sv_pct"] = saves / stats["sa"]
    teams = list(dict.fromkeys(line["team"] for line in lines if line.get("team")))
    if teams:
        stats["team"] = " / ".join(teams)
    return stats


def fetch_hockey_stats(player: dict, feed: dict, start_year: int) -> tuple[dict, dict]:
    league = feed["league"].lower()
    player_id = feed.get("player_id")
    team_id = None
    if player.get("team") or not player_id:
        teams = [team for team in hockey_teams(league, start_year + 1)
                 if normalized(team.get("team_name") or "") == normalized(player.get("team") or "")]
        if len(teams) != 1:
            raise ValueError(f"could not uniquely match team {player.get('team')!r} in {league.upper()}")
        team_id = teams[0]["team_id"]
    if not player_id:
        player_keys = name_keys(player["name"])
        matches = [row for row in hockey_roster(league, team_id, start_year + 1)
                   if player_keys.intersection(name_keys(row.get("name") or ""))]
        player_ids = {row.get("player_id") or row.get("id") for row in matches}
        player_ids.discard(None)
        if len(player_ids) != 1:
            raise ValueError("could not uniquely match player on current team roster")
        player_id = player_ids.pop()
    module = import_module(f"sportsdataverse.hockey.{league}")
    rows = getattr(module, f"{league}_player_stats")(player_id=player_id).to_dicts()
    season_pattern = rf"^{start_year}\s*-\s*{str(start_year + 1)[-2:]}\b"
    groups = {}
    for row in rows:
        if row.get("team_id") is None:
            continue
        name = str(row.get("season_name", ""))
        if row.get("stat_type") == "regular" and re.match(season_pattern, name):
            groups.setdefault(("regular", start_year), []).append(row)
        elif row.get("stat_type") == "playoff":
            match = re.match(r"^(\d{4})(?:\s*-\s*(\d{2}|\d{4})\b)?", name)
            if not match:
                logging.warning("%s: unrecognized playoff season %r", player["name"], name)
                continue
            year = int(match.group(1)) - (0 if match.group(2) else 1)
            groups.setdefault(("playoff", year), []).append(row)
    fields = {
        "gp": "games_played", "g": "goals", "a": "assists", "pts": "points",
        "plus_minus": "plus_minus", "pim": "penalty_minutes", "w": "wins",
        "gaa": "goals_against_average", "sv_pct": "savepct",
        "ga": "goals_against", "sa": "shots_against", "saves": "saves",
        "toi_seconds": "seconds_played", "l": "losses", "ot": "ot", "so": "shutouts",
    }
    regular, playoffs = {}, {}
    for (kind, year), matches in groups.items():
        if len({row["team_id"] for row in matches}) != len(matches):
            logging.warning("%s: duplicate team lines in %s %s stats", player["name"], year, kind)
            continue
        if kind == "regular" and team_id is not None and not any(row["team_id"] == team_id for row in matches):
            logging.warning("%s: could not match current team in regular season stats", player["name"])
            continue
        lines = []
        try:
            for row in matches:
                line = {
                    target: float(row[source]) if target in ("gaa", "sv_pct") else int(row[source])
                    for target, source in fields.items() if row.get(source) not in (None, "")
                }
                if (kind == "playoff" or team_id is None) and row.get("team_name"):
                    line["team"] = row["team_name"]
                lines.append(normalize_stat_time(line, player["name"]))
        except (ValueError, TypeError) as exc:
            logging.warning("%s: invalid %s %s stats: %s", player["name"], year, kind, exc)
            continue
        stats = combine_live_stats(lines)
        if "gp" not in stats:
            logging.warning("%s: %s %s stats have no games played", player["name"], year, kind)
            continue
        if kind == "regular":
            regular = stats
        else:
            playoffs[f"{year}_{str(year + 1)[-2:]}"] = {feed["league"]: stats}
    if not regular and not playoffs:
        raise ValueError("could not match regular season or playoff stats")
    return regular, playoffs


def fetch_ncaa_league_save_percentage(end_year: int) -> float:
    url = f"https://collegehockeyinc.com/conferences/national/natteam{end_year % 100:02}.php"
    response = requests.get(url, headers=HTTP_HEADERS, timeout=20)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    if not re.search(rf"\b{end_year - 1}\s*[-–]\s*{end_year % 100:02}\b", soup.title.get_text() if soup.title else ""):
        raise ValueError("NCAA team statistics page has the wrong season")
    for table in soup.find_all("table"):
        for header in table.find_all("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in header.find_all(["th", "td"])]
            if "Team" not in cells or "GA" not in cells or "ShA" not in cells:
                continue
            ga_index, sa_index = cells.index("GA"), cells.index("ShA")
            totals = []
            for row in table.select("tbody tr"):
                values = [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"])]
                if len(values) != len(cells):
                    raise ValueError("Unexpected NCAA team statistics row")
                ga, sa = parse_count(values[ga_index]), parse_count(values[sa_index])
                if ga < 0 or sa < ga:
                    raise ValueError("Invalid NCAA team goalie totals")
                totals.append((ga, sa))
            if not totals or sum(sa for _, sa in totals) <= 0:
                raise ValueError("NCAA team statistics have no shots")
            return 1 - sum(ga for ga, _ in totals) / sum(sa for _, sa in totals)
    raise ValueError("NCAA team statistics table not found")


def fetch_hockey_league_save_percentage(league: str, end_year: int) -> float:
    code = league.lower()
    season_id = resolve_season_id(code, season=end_year)
    teams = {team["team_code"] for team in hockey_teams(code, end_year)}
    if not teams:
        raise ValueError(f"{league} has no season teams")
    payload = hockeytech_api(code, "statviewfeed", "players", {
        "season": season_id, "team": "all", "position": "goalies", "rookies": 0,
        "statsType": "expanded", "first": 0, "limit": 1000, "sort": "gaa",
        "league_id": 1, "division": -1, "qualified": "all",
    })
    entries = payload[0]["sections"][0]["data"]
    if not entries or len(entries) >= 1000:
        raise ValueError(f"{league} goalie statistics are empty or may be truncated")
    seen = set()
    goals = shots = 0
    for entry in entries:
        row = entry["row"]
        player_id = row["player_id"]
        if player_id in seen:
            raise ValueError(f"{league} goalie statistics contain duplicate players")
        seen.add(player_id)
        lines = entry.get("teams") or [row]
        for line in lines:
            if line.get("team_code") not in teams:
                continue
            ga, sa = parse_count(line["goals_against"]), parse_count(line["shots"])
            if ga < 0 or sa < ga:
                raise ValueError(f"{league} goalie statistics contain invalid totals")
            goals += ga
            shots += sa
    if shots <= 0:
        raise ValueError(f"{league} goalie statistics have no shots")
    return 1 - goals / shots


def fetch_nhl_player_stats(nhl_id: int) -> tuple[str | None, dict, dict]:
    response = requests.get(f"{NHL_API}/player/{nhl_id}/landing", timeout=15)
    response.raise_for_status()
    payload = response.json()
    fields = {
        "gp": "gamesPlayed", "g": "goals", "a": "assists", "pts": "points",
        "plus_minus": "plusMinus", "pim": "pim", "w": "wins",
        "gaa": "goalsAgainstAvg", "sv_pct": "savePctg",
        "ga": "goalsAgainst", "sa": "shotsAgainst", "saves": "saves",
        "l": "losses", "ot": "otLosses", "so": "shutouts",
    }
    postseason = {}
    regular = {}
    seen = {}
    for row in payload.get("seasonTotals", []):
        league = row.get("leagueAbbrev")
        game_type = row.get("gameTypeId")
        if not league or game_type not in (2, 3):
            continue
        if league != "WJC-20" and game_type != 3 and league != "NHL":
            continue
        season = str(row["season"])
        if not re.fullmatch(r"\d{8}", season) or int(season[4:]) != int(season[:4]) + 1:
            raise ValueError(f"Invalid NHL season: {season}")
        key = f"{season[:4]}_{season[6:]}"
        stats = {target: row[source] for target, source in fields.items() if source in row}
        team = row.get("teamName", {}).get("default")
        if team:
            stats["team"] = team
        if row.get("timeOnIce") not in (None, ""):
            stats["toi"] = row["timeOnIce"]
        stats = sanitize_goalie_shots(normalize_stat_time(stats, str(nhl_id)))
        # NHL history can repeat a team with alternate names, including J20/U20.
        team_key = normalized(re.sub(r"\b[JU](\d{2})\b", r"U\1", team or "", flags=re.IGNORECASE))
        signature = (key, league, game_type,
                     json.dumps({key: value for key, value in stats.items() if key != "team"}, sort_keys=True))
        previous_teams = seen.setdefault(signature, [])
        if any(team_key == previous or (
            len(team_key) >= 6 and len(previous) >= 6
            and (team_key in previous or previous in team_key)
        ) for previous in previous_teams):
            logging.info("%s: ignoring duplicate %s %s NHL season line", nhl_id, key, league)
            continue
        previous_teams.append(team_key)
        target = postseason if game_type == 3 or league == "WJC-20" else regular
        target.setdefault(key, {}).setdefault(league, []).append(stats)
    playoffs = {
        season: {league: combine_live_stats(lines) for league, lines in leagues.items()}
        for season, leagues in postseason.items()
    }
    featured = payload.get("featuredStats", {})
    if featured.get("regularSeason", {}).get("subSeason"):
        season = str(featured["season"])
        if not re.fullmatch(r"\d{8}", season):
            raise ValueError(f"Invalid NHL season: {season}")
        stats = featured["regularSeason"]["subSeason"]
        return f"{season[:4]}_{season[6:]}", sanitize_goalie_shots({
            target: stats[source] for target, source in fields.items() if source in stats
        }), playoffs
    season = max(regular, default=None)
    return season, combine_live_stats(regular[season]["NHL"]) if season else {}, playoffs


def snapshot_for_player(player: dict, rows: list) -> dict | None:
    if not rows:
        return None
    exact = [row for row in rows if row.get("league") == player.get("league")
             and row.get("team") == player.get("team")]
    if len(exact) == 1:
        return exact[0]
    same_league = [row for row in rows if row.get("league") == player.get("league")]
    if len(same_league) == 1:
        return same_league[0]
    if len(rows) == 1:
        return rows[0]
    logging.warning("%s: cannot select an unambiguous fallback stat line", player["name"])
    return None


def snapshot_leagues(player: dict, rows: list) -> dict:
    groups = {}
    for row in rows:
        if row.get("league"):
            groups.setdefault(row["league"], []).append(row)
    result = {}
    for league, lines in groups.items():
        if len(lines) == 1:
            result[league] = dict(lines[0])
        elif not player.get("is_goalie") and player.get("position") != "G":
            stats = {"league": league}
            for field in ("gp", "g", "a", "pts", "plus_minus", "pim"):
                values = [line.get(field) for line in lines]
                if all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in values):
                    stats[field] = sum(values)
            result[league] = stats
        else:
            logging.warning("%s: cannot combine goalie snapshots for %s", player["name"], league)
    return result


def build_player(
    player: dict,
    as_of: str | None,
    ncaa_cache: NcaaStatsCache | None = None,
    nhl_ids: dict[str, set[int]] | None = None,
    saved_ncaa: dict | None = None,
) -> dict:
    entry = {
        key: value for key, value in player.items()
        if not re.fullmatch(r"(baseline|fallback)(?:_as_of)?_\d{4}_\d{2}", key)
    }
    feed_status = []

    def record_feed_status(provider, league, status):
        feed_status.append({"provider": provider, "league": league, "status": status})

    for key, value in player.items():
        match = re.fullmatch(r"(baseline|fallback)_(\d{4}_\d{2})", key)
        if not match or not value:
            continue
        season = match.group(2)
        if isinstance(value, list):
            leagues = snapshot_leagues(player, value)
            if not leagues:
                stats = snapshot_for_player(player, value)
                leagues = {stats.get("league") or "": dict(stats)} if stats else {}
        else:
            leagues = {value.get("league") or "": dict(value)}
        if leagues:
            entry[f"stats_by_league_{season}"] = leagues
            entry.setdefault("stats_sources_by_league", {})[season] = {
                league: {"type": "snapshot", "as_of": player.get(f"{match.group(1)}_as_of_{season}", as_of)}
                for league in leagues
            }

    today = datetime.now(timezone.utc)
    start_year = today.year if today.month >= 7 else today.year - 1
    current_season = f"{start_year}_{str(start_year + 1)[-2:]}"
    feeds = list(player.get("feeds", []))
    has_nhl_feed = any(feed.get("provider") == "nhl" for feed in feeds)
    if not has_nhl_feed:
        player_id = resolve_nhl_id(player, nhl_ids or {})
        if player_id:
            feeds.append({"provider": "nhl", "league": "NHL", "player_id": player_id})

    def publish_playoffs(playoffs, provider):
        for season, leagues in playoffs.items():
            by_league = entry.setdefault(f"playoff_stats_by_league_{season}", {})
            sources = entry.setdefault("playoff_stats_sources_by_league", {}).setdefault(season, {})
            for league, stats in leagues.items():
                if provider == "nhl" and sources.get(league, {}).get("type") == "hockeytech":
                    continue
                by_league[league] = {**stats, "league": league}
                sources[league] = {"type": provider}

    for feed in feeds:
        provider, league = feed.get("provider"), feed.get("league")
        if provider == "nhl" and league == "NHL":
            player_id = feed.get("player_id") or resolve_nhl_id(player, nhl_ids or {})
            if not player_id:
                logging.warning("%s: NHL player ID could not be resolved; using configured snapshot if available", player["name"])
                snapshot_available = bool(entry.get(f"stats_by_league_{current_season}", {}).get("NHL"))
                record_feed_status("nhl", "NHL", "snapshot" if snapshot_available else "unavailable")
                continue
            try:
                season, stats, playoffs = fetch_nhl_player_stats(player_id)
                publish_playoffs(playoffs, provider)
                if not has_nhl_feed:
                    record_feed_status("nhl", "NHL", "live")
                    continue
                if not stats:
                    raise ValueError("NHL response contains no season statistics")
                if season != current_season:
                    raise ValueError(f"NHL response is for {season}, not {current_season}")
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                log = logging.warning if league == player.get("league") else logging.info
                log("%s: %s update skipped (%s)", player["name"], league, exc)
                snapshot_available = bool(entry.get(f"stats_by_league_{current_season}", {}).get("NHL"))
                record_feed_status("nhl", "NHL", "snapshot" if snapshot_available else "unavailable")
                continue
            record_feed_status("nhl", "NHL", "live")
        elif provider == "ncaa" and league == "NCAA":
            team_slug = feed.get("team_slug")
            if not team_slug:
                logging.warning("%s: NCAA team slug missing; using configured snapshot if available", player["name"])
                snapshot_available = bool(entry.get(f"stats_by_league_{current_season}", {}).get("NCAA"))
                record_feed_status("ncaa", "NCAA", "snapshot" if snapshot_available else "unavailable")
                continue
            season = current_season
            cache = ncaa_cache or NcaaStatsCache()
            stats = cache.get_player(
                team_slug,
                player["name"],
                player.get("team", ""),
                bool(player.get("is_goalie")) or player.get("position") == "G",
            )
            if not stats:
                logging.warning("%s: NCAA stats unavailable; using saved or configured snapshot if available", player["name"])
                saved = (saved_ncaa or {}).get(player.get("id"))
                configured = entry.get("stats_sources_by_league", {}).get(season, {}).get("NCAA")
                if saved and (not configured or saved["as_of"] >= (configured.get("as_of") or "")):
                    entry.setdefault(f"stats_by_league_{season}", {})["NCAA"] = dict(saved["stats"])
                    entry.setdefault("stats_sources_by_league", {}).setdefault(season, {})["NCAA"] = {
                        "type": "snapshot", "as_of": saved["as_of"],
                    }
                snapshot_available = bool(entry.get(f"stats_by_league_{season}", {}).get("NCAA"))
                record_feed_status("ncaa", "NCAA", "snapshot" if snapshot_available else "unavailable")
                continue
            if saved_ncaa is not None:
                saved_ncaa[player["id"]] = {
                    "as_of": today.date().isoformat(), "stats": dict(stats),
                }
            record_feed_status("ncaa", "NCAA", "live")
        elif provider == "hockeytech" and league in ("AHL", "OHL", "WHL", "ECHL"):
            season = current_season
            lines = player.get(f"fallback_{season}", [])
            if isinstance(lines, dict):
                lines = [lines]
            candidates = [line for line in lines if line.get("league") == league and line.get("team")]
            team = player.get("team") if league == player.get("league") else (candidates[-1]["team"] if candidates else None)
            if not team and not feed.get("player_id"):
                logging.warning("%s: %s team missing; using configured snapshot if available", player["name"], league)
                snapshot_available = bool(entry.get(f"stats_by_league_{current_season}", {}).get(league))
                record_feed_status("hockeytech", league, "snapshot" if snapshot_available else "unavailable")
                continue
            try:
                stats, playoffs = fetch_hockey_stats({**player, "team": team or ""}, feed, start_year)
                publish_playoffs(playoffs, provider)
                if not stats:
                    raise ValueError("current regular season stats unavailable")
            except (requests.RequestException, SportsDataverseError, ValueError, KeyError, TypeError) as exc:
                log = logging.warning if league == player.get("league") else logging.info
                log("%s: %s update skipped (%s)", player["name"], league, exc)
                snapshot_available = bool(entry.get(f"stats_by_league_{current_season}", {}).get(league))
                record_feed_status("hockeytech", league, "snapshot" if snapshot_available else "unavailable")
                continue
            record_feed_status("hockeytech", league, "live")
        else:
            snapshot_available = bool(entry.get(f"stats_by_league_{current_season}", {}).get(league))
            record_feed_status(str(provider or "unknown"), str(league or "Unknown"),
                               "snapshot" if snapshot_available else "unavailable")
            continue
        by_league = entry.setdefault(f"stats_by_league_{season}", {})
        existing = by_league.get(league, {})
        team = existing.get("team") or (player.get("team") if league == player.get("league") else None)
        by_league[league] = {**({"team": team} if team else {}), **stats, "league": league}
        entry.setdefault("stats_sources_by_league", {}).setdefault(season, {})[league] = {"type": provider}

    if feed_status:
        entry["feed_status"] = feed_status

    draft_year = player.get("draft", {}).get("year") or player.get("draft", {}).get("draft_eligible_year")
    for key, stats in list(entry.items()):
        playoff_season = re.fullmatch(r"playoff_stats_by_league_(\d{4})_\d{2}", key)
        if playoff_season and draft_year is not None and int(playoff_season.group(1)) < int(draft_year) - 2:
            del entry[key]
            continue
        if re.fullmatch(r"(?:playoff_)?stats_by_league_\d{4}_\d{2}", key):
            entry[key] = {
                league: normalize_stat_time(line, player["name"])
                for league, line in stats.items()
            }
    if "playoff_stats_sources_by_league" in entry:
        entry["playoff_stats_sources_by_league"] = {
            season: sources for season, sources in entry["playoff_stats_sources_by_league"].items()
            if f"playoff_stats_by_league_{season}" in entry
        }
    return entry


def primary_stats(player: dict, season: str) -> dict | None:
    leagues = player.get(f"stats_by_league_{season}", {})
    if not leagues:
        return None

    def rank(item):
        league, stats = item
        games = stats.get("gp")
        return (-(games if isinstance(games, (int, float)) and not isinstance(games, bool) else -1),
                league != player.get("league"), league)

    return min(leagues.items(), key=rank)[1]


def weekly_metric(player: dict, season: str, league_save_percentages: dict) -> float | None:
    stats = primary_stats(player, season)
    if not isinstance(stats, dict):
        return None
    league = stats.get("league") or player.get("league")

    def valid_number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    if player.get("is_goalie") is True or str(player.get("position", "")).strip().upper() in ("G", "GOALIE", "GOALTENDER"):
        average = league_save_percentages.get(season, {}).get(league)
        shots, goals, minutes = stats.get("sa"), stats.get("ga"), stats.get("toi_minutes")
        if not all(valid_number(value) for value in (average, shots, goals, minutes)):
            return None
        if not (0 <= average <= 1 and shots > 0 and 0 <= goals <= shots and minutes > 0):
            return None
        return (shots * (1 - average) - goals) * 60 / minutes
    factor = NHLE_FACTORS.get(str(league or "").strip().upper())
    points, games = stats.get("pts"), stats.get("gp")
    if factor is None or not valid_number(points) or not valid_number(games) or points < 0 or games <= 0:
        return None
    return points / games * factor * 84


def update_weekly_baseline(config: dict, results: list[dict], season: str,
                           league_save_percentages: dict, now: datetime) -> bool:
    monday = now.date() - timedelta(days=now.weekday())
    week_start = monday.isoformat()
    cutoff = (monday - timedelta(weeks=4)).isoformat()
    baseline = config.get("weekly_baseline")
    snapshots = baseline.get("snapshots", [baseline]) if baseline else []
    for snapshot in snapshots:
        if snapshot["week_start"] > week_start:
            raise ValueError(f"Weekly baseline {snapshot['week_start']} is in the future")
    retained = [snapshot for snapshot in snapshots if snapshot["week_start"] >= cutoff]
    if any(snapshot["week_start"] == week_start for snapshot in retained):
        updated = {"snapshots": retained}
        if updated == baseline:
            return False
        config["weekly_baseline"] = updated
        return True
    values = {}
    for player in results:
        metric = weekly_metric(player, season, league_save_percentages)
        if metric is not None:
            values[player["id"]] = metric
    if len(values) < len(results):
        logging.warning("Weekly baseline unavailable for %d prospects", len(results) - len(values))
    retained.append({
        "week_start": week_start, "captured_at_utc": now.isoformat(),
        "season": season, "values": values,
    })
    config["weekly_baseline"] = {"snapshots": retained}
    return True


def write_weekly_baseline(config_text: str, baseline: dict) -> None:
    match = re.search(r'^  "weekly_baseline":\s*', config_text, flags=re.MULTILINE)
    if not match:
        raise ValueError("prospects_config.json must contain a root-level weekly_baseline")
    _, end = json.JSONDecoder().raw_decode(config_text, match.end())
    formatted = json.dumps(baseline, indent=2, ensure_ascii=False).replace("\n", "\n  ")
    atomic_write_text(CONFIG_PATH, config_text[:match.end()] + formatted + config_text[end:])


def main():
    config_text = CONFIG_PATH.read_text(encoding="utf-8")
    config = json.loads(config_text)
    validate_config(config)
    prospects = config["prospects"]
    missing_nhl_ids = any(
        not any(feed.get("provider") == "nhl" and feed.get("player_id")
                for feed in player.get("feeds", []))
        and (player.get("draft", {}).get("year")
             or any(feed.get("provider") == "nhl" for feed in player.get("feeds", [])))
        for player in prospects
    )
    nhl_ids = build_nhl_id_lookup(prospects) if missing_nhl_ids else {}
    ncaa_cache = NcaaStatsCache()
    now = datetime.now(timezone.utc)
    start_year = now.year if now.month >= 7 else now.year - 1
    season = f"{start_year}_{str(start_year + 1)[-2:]}"
    saved_text = NCAA_CACHE_PATH.read_text(encoding="utf-8") if NCAA_CACHE_PATH.exists() else ""
    saved_seasons = json.loads(saved_text) if saved_text else {}
    saved_season = saved_seasons.setdefault(season, {})
    saved_players = saved_season.setdefault("players", {})
    results = [
        build_player(player, config.get("as_of"), ncaa_cache, nhl_ids, saved_players)
        for player in prospects
    ]
    league_save_percentages = {
        key: dict(values) for key, values in HISTORICAL_SAVE_PERCENTAGES.items()
    }
    for league in ("NCAA", "OHL", "ECHL"):
        try:
            average = (fetch_ncaa_league_save_percentage(start_year + 1) if league == "NCAA"
                       else fetch_hockey_league_save_percentage(league, start_year + 1))
            league_save_percentages.setdefault(season, {})[league] = average
            if league == "NCAA":
                saved_season["league_save_percentage"] = average
        except (requests.RequestException, SportsDataverseError, ValueError, KeyError, TypeError, IndexError) as exc:
            logging.warning("%s league save percentage unavailable for %s: %s", league, season, exc)
            if league == "NCAA" and "league_save_percentage" in saved_season:
                league_save_percentages.setdefault(season, {})[league] = saved_season["league_save_percentage"]
    cache_text = json.dumps(saved_seasons, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    if cache_text != saved_text:
        atomic_write_text(NCAA_CACHE_PATH, cache_text)
    if update_weekly_baseline(config, results, season, league_save_percentages, now):
        write_weekly_baseline(config_text, config["weekly_baseline"])
    source_status = {"live": 0, "snapshot": 0, "unavailable": 0}
    for player in results:
        for feed in player.get("feed_status", []):
            status = feed.get("status")
            if status in source_status:
                source_status[status] += 1
    payload = {
        "updated_at_utc": now.isoformat(),
        "league_save_percentages": league_save_percentages,
        "weekly_baseline": config["weekly_baseline"],
        "nhle_factors": NHLE_FACTORS,
        "source_status": source_status,
        "prospects": results,
    }
    validate_payload(payload)
    atomic_write_text(OUTPUT_PATH, json.dumps(payload, indent=2) + "\n")
    logging.info("Wrote %d prospects to %s", len(results), OUTPUT_PATH)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    main()
