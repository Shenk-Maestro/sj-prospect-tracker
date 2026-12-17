"""
Scrape San Jose Sharks prospect & rookie career stats from EliteProspects.

Collects:
  • All non-NHL affiliates ("In the System" page)
  • NHL rookies (first NHL season is 2024-2025 or later)

For each qualifying player, fetches full career stats via EP's GraphQL API
and filters to Draft−1 season onward.

Usage:
    python scraper.py
"""

import re
import time
import unicodedata

import pandas as pd
import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
TEAM_ID = 73  # NHL San Jose Sharks
SYSTEM_URL = (
    "https://www.eliteprospects.com/team/{team_id}/san-jose-sharks/in-the-system"
)
ROSTER_URL = "https://www.eliteprospects.com/team/{team_id}/san-jose-sharks"
GQL_URL = "https://gql.eliteprospects.com"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

GQL_HEADERS = {
    **HTTP_HEADERS,
    "Content-Type": "application/json",
    "Origin": "https://www.eliteprospects.com",
    "Referer": "https://www.eliteprospects.com/",
}

# Polite delay between GraphQL requests (seconds)
REQUEST_DELAY = 0.4

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def clean_name(raw: str) -> str:
    """
    '\\n  Macklin Celebrini(C/LW)  ' → 'Macklin Celebrini'
    Strips whitespace, position tags, and normalises unicode.
    """
    name = raw.strip()
    name = re.sub(r"\s+", " ", name)
    name = re.sub(r"\([\w/]+\)\s*$", "", name)
    name = name.strip()
    name = unicodedata.normalize("NFC", name)
    return name


def gql(query: str, variables: dict | None = None) -> dict:
    """Execute a GraphQL query against EP's API."""
    payload: dict = {"query": query}
    if variables:
        payload["variables"] = variables
    resp = requests.post(GQL_URL, json=payload, headers=GQL_HEADERS, timeout=20)
    if resp.status_code != 200:
        return {"errors": [{"message": f"HTTP {resp.status_code}"}]}
    return resp.json()


# ---------------------------------------------------------------------------
# 1. Discover prospects
# ---------------------------------------------------------------------------

def get_system_player_ids() -> list[dict]:
    """
    Scrape the 'In the System' page for non-NHL affiliates.
    Returns list of {id, name, positions}.
    """
    url = SYSTEM_URL.format(team_id=TEAM_ID)
    resp = requests.get(url, headers=HTTP_HEADERS, timeout=20)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    script = soup.find("script", type="application/json")
    data = __import__("json").loads(script.string)
    edges = data["props"]["pageProps"]["data"]["skaters"]["edges"]

    players = []
    for edge in edges:
        p = edge["player"]
        path = p["eliteprospectsUrlPath"]
        m = re.search(r"/player/(\d+)/", path)
        if not m:
            continue
        players.append({
            "id": int(m.group(1)),
            "name": p["name"],
            "positions": p.get("detailedPosition", []),
            "source": "system",
        })
    return players


def get_nhl_roster_player_ids() -> list[dict]:
    """
    Scrape the NHL roster page for player links.
    Returns list of {id, name}.
    """
    url = ROSTER_URL.format(team_id=TEAM_ID)
    resp = requests.get(url, headers=HTTP_HEADERS, timeout=20)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    players = []
    seen = set()
    for link in soup.find_all("a", href=True):
        href = link.get("href", "")
        m = re.match(r"/player/(\d+)/", href)
        if m and int(m.group(1)) not in seen:
            pid = int(m.group(1))
            seen.add(pid)
            txt = clean_name(link.get_text(strip=True))
            if txt and len(txt) > 2:
                players.append({"id": pid, "name": txt, "source": "nhl_roster"})
    return players


# ---------------------------------------------------------------------------
# 2. GraphQL queries
# ---------------------------------------------------------------------------

BIO_QUERY = """
query PlayerBio($pid: ID!) {
  player(id: $pid) {
    name
    dateOfBirth
    yearOfBirth
    position
    detailedPosition
    height { imperial metrics }
    weight { imperial metrics }
    shoots
    nationality { name slug }
    draftSelection {
      year round overall
      team { name }
      draftType { name }
    }
  }
}
"""

CAREER_STATS_QUERY = """
query PlayerCareerStats($pid: ID!) {
  playerStats(player: $pid) {
    edges {
      season { slug }
      team { name }
      league { name slug }
      regularStats { GP G A PTS PPG PIM PM TOI }
      postseasonStats { GP G A PTS PPG PIM PM TOI }
    }
  }
}
"""


def fetch_player_bio(player_id: int) -> dict:
    """Fetch bio + draft info for a single player."""
    result = gql(BIO_QUERY, {"pid": str(player_id)})
    return result.get("data", {}).get("player", {})


def fetch_career_stats(player_id: int) -> list[dict]:
    """Fetch all season stat lines for a single player."""
    result = gql(CAREER_STATS_QUERY, {"pid": str(player_id)})
    return result.get("data", {}).get("playerStats", {}).get("edges", [])


# ---------------------------------------------------------------------------
# 3. Determine draft-1 season filter
# ---------------------------------------------------------------------------

def draft_minus_one_season(draft_year: int | None, birth_year: int | None = None) -> str | None:
    """
    Given draft year (e.g. 2024), return the D-1 season slug: '2023-2024'.
    For undrafted players, use birth_year + 17 as a proxy draft year.
    """
    year = draft_year
    if year is None and birth_year is not None:
        year = birth_year + 18  # proxy: eligible at 18, so D-1 = 17
    if year is None:
        return None
    return f"{year - 1}-{year}"


def _is_veteran(stats: list[dict], max_nhl_seasons: int = 3) -> bool:
    """
    A player is a veteran (not a prospect) if they have played more than
    `max_nhl_seasons` NHL seasons with GP > 0.
    """
    nhl_seasons = {
        e["season"]["slug"]
        for e in stats
        if e["league"]["slug"] == "nhl"
        and e.get("regularStats")
        and e["regularStats"].get("GP", 0)
        and e["regularStats"]["GP"] > 0
    }
    return len(nhl_seasons) > max_nhl_seasons


def is_nhl_rookie(stats: list[dict]) -> bool:
    """
    A player is considered a rookie if their first NHL season is
    2024-2025 or later.
    """
    nhl_seasons = sorted(
        e["season"]["slug"]
        for e in stats
        if e["league"]["slug"] == "nhl"
        and e["regularStats"]["GP"] > 0
    )
    if not nhl_seasons:
        return False  # never played NHL
    first = nhl_seasons[0]
    return first >= "2024-2025"


# ---------------------------------------------------------------------------
# 4. Build the dataset
# ---------------------------------------------------------------------------

def build_prospect_dataset() -> pd.DataFrame:
    """
    Main pipeline:
      1. Get prospect list (system + rookie detection)
      2. Fetch bio + career stats via GraphQL
      3. Filter to D-1 onward
      4. Clean & calculate PPG
    """
    # --- Discover players ---
    print("Fetching 'In the System' prospects …")
    system_players = get_system_player_ids()
    print(f"  Found {len(system_players)} system prospects")

    print("Fetching NHL roster …")
    roster_players = get_nhl_roster_player_ids()
    print(f"  Found {len(roster_players)} roster entries")

    # Combine, dedup by ID (system players take priority)
    system_ids = {p["id"] for p in system_players}
    all_players = list(system_players)
    roster_only = [p for p in roster_players if p["id"] not in system_ids]
    # Pre-filter: only check players born 2000+ (skip retired legends)
    print(f"  {len(roster_only)} roster-only players — filtering to birth year ≥ 2000 …")
    roster_candidates = []
    for p in roster_only:
        bio = fetch_player_bio(p["id"])
        yob = bio.get("yearOfBirth")
        if yob and yob >= 2000:
            roster_candidates.append({**p, "_bio": bio})
        time.sleep(REQUEST_DELAY)
    print(f"  {len(roster_candidates)} candidates after age filter")

    # --- Fetch bio + stats for system players ---
    print(f"\nFetching bios & career stats for {len(all_players)} system prospects …")
    rows: list[dict] = []
    skipped_vets = 0
    for i, p in enumerate(all_players):
        if (i + 1) % 10 == 0:
            print(f"  … {i + 1}/{len(all_players)}")
        bio = fetch_player_bio(p["id"])
        stats = fetch_career_stats(p["id"])
        if _is_veteran(stats):
            skipped_vets += 1
            time.sleep(REQUEST_DELAY)
            continue
        _add_player_rows(rows, p["id"], bio, stats)
        time.sleep(REQUEST_DELAY)
    if skipped_vets:
        print(f"  Skipped {skipped_vets} veterans (>3 NHL seasons)")

    # --- Check roster candidates for rookie status ---
    print(f"\nChecking {len(roster_candidates)} NHL candidates for rookie status …")
    rookies_found = 0
    for i, p in enumerate(roster_candidates):
        bio = p["_bio"]
        stats = fetch_career_stats(p["id"])
        if is_nhl_rookie(stats):
            rookies_found += 1
            print(f"  ✓ Rookie: {bio.get('name', p['name'])}")
            _add_player_rows(rows, p["id"], bio, stats)
        time.sleep(REQUEST_DELAY)
    print(f"  Found {rookies_found} NHL rookies")

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    return df


def _add_player_rows(
    rows: list[dict],
    player_id: int,
    bio: dict,
    stats: list[dict],
) -> None:
    """
    Add one row per season to `rows` for all qualifying stat lines.
    Filters to D-1 season and later.
    """
    name = bio.get("name", "")
    dob = bio.get("dateOfBirth", "")
    birth_year = bio.get("yearOfBirth")
    position = bio.get("position", "")
    detailed = bio.get("detailedPosition", [])
    draft = bio.get("draftSelection") or {}
    draft_year = draft.get("year")
    draft_round = draft.get("round")
    draft_overall = draft.get("overall")
    draft_team = draft.get("team", {}).get("name", "")
    height = bio.get("height", {})
    weight = bio.get("weight", {})
    shoots = bio.get("shoots", "")
    nationality = bio.get("nationality", {}).get("name", "")

    # D-1 cutoff (use birth_year + 17 proxy for undrafted players)
    d1_season = draft_minus_one_season(draft_year, birth_year)

    for entry in stats:
        season = entry["season"]["slug"]
        league = entry["league"]["name"]
        league_slug = entry["league"]["slug"]
        team = entry["team"]["name"]
        rs = entry.get("regularStats")

        if not rs:
            continue

        # Filter: D-1 onward (if we know the draft year)
        if d1_season and season < d1_season:
            continue

        gp = rs.get("GP", 0) or 0
        if gp == 0:
            continue

        g = rs.get("G", 0) or 0
        a = rs.get("A", 0) or 0
        pts = rs.get("PTS", 0) or 0
        pim = rs.get("PIM", 0) or 0
        plus_minus = rs.get("PM", 0) or 0

        # Parse TOI: "284:35" → total minutes as float
        toi_raw = rs.get("TOI", "") or ""
        toi_minutes = 0.0
        if toi_raw and ":" in str(toi_raw):
            parts = str(toi_raw).split(":")
            toi_minutes = int(parts[0]) + int(parts[1]) / 60.0
        atoi = round(toi_minutes / gp, 2) if gp > 0 and toi_minutes > 0 else 0.0

        ppg = round(pts / gp, 2) if gp > 0 else 0.0

        rows.append({
            "PlayerID": player_id,
            "Player": clean_name(name),
            "DOB": dob,
            "BirthYear": birth_year,
            "Nationality": nationality,
            "Position": position,
            "DetailedPos": "/".join(detailed) if detailed else position,
            "Height": height.get("imperial", ""),
            "HeightCM": height.get("metrics", ""),
            "Weight": weight.get("imperial", ""),
            "WeightKG": weight.get("metrics", ""),
            "Shoots": shoots,
            "DraftYear": draft_year,
            "DraftRound": draft_round,
            "DraftOverall": draft_overall,
            "DraftTeam": draft_team,
            "Season": season,
            "League": league,
            "LeagueSlug": league_slug,
            "Team": team,
            "GP": gp,
            "G": g,
            "A": a,
            "PTS": pts,
            "PIM": pim,
            "+/-": plus_minus,
            "TOI": round(toi_minutes, 2),
            "ATOI": atoi,
            "PPG": ppg,
        })


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    print("=" * 60)
    print("  Sharks Prospect & Rookie Scraper")
    print("  Data source: EliteProspects (GraphQL)")
    print("=" * 60)

    df = build_prospect_dataset()

    if df.empty:
        print("\nNo data collected.")
        return

    # --- Display summary ---
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 220)

    unique_players = df["PlayerID"].nunique()
    print(f"\n{'=' * 60}")
    print(f"  {unique_players} players, {len(df)} total season lines")
    print(f"{'=' * 60}")

    # Show current season leaders (latest season per player)
    current = df[df["Season"] == df["Season"].max()].copy()
    if not current.empty:
        current = current.sort_values("PPG", ascending=False)
        print(f"\n  Current Season ({current['Season'].iloc[0]}) Leaders:")
        print(
            current[["Player", "League", "Team", "GP", "G", "A", "PTS", "PPG"]]
            .head(20)
            .to_string(index=False)
        )

    # Show a sample player's trajectory
    sample = df.groupby("PlayerID").filter(lambda x: len(x) >= 3)
    if not sample.empty:
        sample_id = sample["PlayerID"].value_counts().idxmax()
        traj = df[df["PlayerID"] == sample_id].sort_values("Season")
        print(f"\n  Sample trajectory — {traj.iloc[0]['Player']}:")
        print(
            traj[["Season", "League", "Team", "GP", "G", "A", "PTS", "PPG"]]
            .to_string(index=False)
        )

    # --- Save ---
    out = "sharks_prospects.csv"
    df.to_csv(out, index=False)
    print(f"\n✔  Saved {len(df)} rows ({unique_players} players) to {out}")


if __name__ == "__main__":
    main()
