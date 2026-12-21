"""Every skill player's season, for the app's Explore tab and player profiles.

A card's own `log` holds only its market's number per game, with no week or
opponent, and usage.json drops logs before publishing. So players.json carries
every QB, RB, WR and TE who has played this season (each usage entry), written
compact and rebuilt on game days:

    {season, columns: {QB: [...], RB: [...], WR: [...], TE: [...]},
     players: [{id, name, team, position, status, shares, snap_share,
                games: [[week, opponent, home, result, snap_pct, stats, team], ...]}]}

`shares` are his share of his team's targets and carries, every position, in
the games he played. Each game is a 7-item list to keep the file small. `stats` lines up with the
position's `columns`; it is null for a game his team played, with stats
published for it, that he missed -- the injury stretches a projection is built
around. `team` is null unless it differs from his current team (a trade).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .. import teams as registry
from ..sources import nflverse
from .usage import SnapIndex

#: The stat columns each position's log shows, in order. Straight from the
#: nflverse weekly rows. The app hides a column that is zero in every game.
COLUMNS: Dict[str, Tuple[str, ...]] = {
    "QB": ("completions", "attempts", "passing_yards", "passing_tds",
           "passing_interceptions", "carries", "rushing_yards", "rushing_tds"),
    "RB": ("carries", "rushing_yards", "rushing_tds",
           "targets", "receptions", "receiving_yards", "receiving_tds"),
    "WR": ("targets", "receptions", "receiving_yards", "receiving_tds",
           "carries", "rushing_yards", "rushing_tds"),
    "TE": ("targets", "receptions", "receiving_yards", "receiving_tds",
           "carries", "rushing_yards", "rushing_tds"),
}

#: Columns that can go below zero: kneel-downs, a catch behind the line.
SIGNED_COLUMNS = {"rushing_yards", "passing_yards", "receiving_yards"}


def _team(code: Optional[str]) -> Optional[str]:
    code = (code or "").strip()
    if not code:
        return None
    try:
        return registry.from_nflverse(code)
    except Exception:  # noqa: BLE001 - an unknown code is skipped, not fatal
        return None


def _games_by_team(games: List[dict], season: int) -> Dict[Tuple[str, int], dict]:
    """(team, week) -> {opponent, home, result} for this season's finished
    regular-season games."""
    out: Dict[Tuple[str, int], dict] = {}
    for game in games:
        if nflverse.as_int(game.get("season")) != season or game.get("game_type") != "REG":
            continue
        week = nflverse.as_int(game.get("week"))
        home, away = _team(game.get("home_team")), _team(game.get("away_team"))
        home_score = nflverse.as_int(game.get("home_score"))
        away_score = nflverse.as_int(game.get("away_score"))
        if week is None or not home or not away or home_score is None or away_score is None:
            continue
        for team, opponent, mine, theirs, at_home in (
            (home, away, home_score, away_score, True),
            (away, home, away_score, home_score, False),
        ):
            outcome = "W" if mine > theirs else "L" if mine < theirs else "T"
            out[(team, week)] = {
                "opponent": opponent,
                "home": at_home,
                "result": f"{outcome} {mine}-{theirs}",
            }
    return out


def _shares(mine: Dict[int, dict], team_touches: Dict[Tuple[str, int], Dict[str, float]]) -> dict:
    """His share of his team's targets and carries (every position) over the
    games he played -- not usage.py's share within his position group."""
    out = {}
    for column in ("targets", "carries"):
        his = sum(nflverse.num(g["row"].get(column, "")) for g in mine.values())
        team = sum(team_touches.get((g["team"], w), {}).get(column, 0.0) for w, g in mine.items())
        out[column] = round(his / team, 4) if team else 0.0
    return out


def build(
    usage_payload: dict,
    rows: List[dict],
    games: List[dict],
    snaps: Optional[List[dict]],
    rosters: Optional[List[dict]],
    season: int,
) -> dict:
    """The players.json payload: every usage entry with his game log."""
    schedule = _games_by_team(games, season)
    snap_index = SnapIndex(snaps or [], rosters or [])
    entries = [
        entry
        for positions in usage_payload["teams"].values()
        for position, players in positions.items()
        if position in COLUMNS
        for entry in players
    ]
    by_id: Dict[str, Dict[int, dict]] = {e["id"]: {} for e in entries if e.get("id")}
    # (team, week) pairs whose stats are published: a finished game missing
    # from the weekly file yet is not a game he sat out.
    covered = set()
    # (team, week) -> the team's targets and carries, every position, for each
    # player's share of them in the games he played.
    team_touches: Dict[Tuple[str, int], Dict[str, float]] = {}
    for row in rows:
        if row.get("season_type") != "REG" or nflverse.as_int(row.get("season")) not in (None, season):
            continue
        week = nflverse.as_int(row.get("week"))
        team = _team(row.get("team"))
        if week is None or not team:
            continue
        covered.add((team, week))
        touches = team_touches.setdefault((team, week), {"targets": 0.0, "carries": 0.0})
        for column in touches:
            touches[column] += nflverse.num(row.get(column, ""))
        pid = row.get("player_id")
        if pid in by_id:
            by_id[pid][week] = {"row": row, "team": team}

    players = []
    for entry in entries:
        pid = entry.get("id")
        if not pid:
            continue
        columns = COLUMNS[entry["position"]]
        mine = by_id[pid]
        log = []
        for week, played in mine.items():
            row, team = played["row"], played["team"]
            game = schedule.get((team, week), {})
            pct = snap_index.pct(pid, entry["name"], team, week)
            log.append([
                week,
                game.get("opponent") or _team(row.get("opponent_team")),
                game.get("home"),
                game.get("result"),
                round(pct, 3) if pct is not None else None,
                [round(nflverse.num(row.get(column, "")), 1) for column in columns],
                team if team != entry["team"] else None,
            ])
        for (team, week), game in schedule.items():
            if team == entry["team"] and week not in mine and (team, week) in covered:
                log.append([week, game["opponent"], game["home"], game["result"], None, None, None])
        log.sort(key=lambda g: g[0])
        players.append({
            "id": pid,
            "name": entry["name"],
            "team": entry["team"],
            "position": entry["position"],
            "status": entry.get("status"),
            "shares": _shares(mine, team_touches),
            "snap_share": entry.get("snap_share"),
            "games": log,
        })
    players.sort(key=lambda p: (p["team"], p["position"], p["name"]))
    return {
        "season": season,
        "columns": {position: list(columns) for position, columns in COLUMNS.items()},
        "players": players,
    }
