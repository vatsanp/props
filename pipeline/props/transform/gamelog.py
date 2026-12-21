"""Each carded player's game log for the season, for the app's game-log screen.

A card's own `log` holds only its market's number per game, with no week or
opponent; usage.json drops logs before publishing and is not rebuilt on game
days. So props.json carries this alongside its cards, keyed by player id:

    {name, team, position, columns, games: [
        {week, team, opponent, home, result, snap_pct, stats: [..aligned to columns..]},
        {week, team, opponent, home, result, played: false},   # missed it
    ]}

`stats` is a list aligned to `columns` rather than a dict, to keep the file
small. A game his team played, with stats published for it, but no row for him
reads as `played: false`: the injury stretches a projection is built around.
A trade shows as the `team` on each row.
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


def build(
    rows: List[dict],
    games: List[dict],
    snaps: Optional[List[dict]],
    rosters: Optional[List[dict]],
    cards: List[dict],
    season: int,
) -> Dict[str, dict]:
    """player id -> his game log, for every player with a card."""
    wanted: Dict[str, dict] = {}
    for card in cards:
        player = card["player"]
        if player.get("id") and player["id"] not in wanted:
            wanted[player["id"]] = {
                "name": player["name"],
                "team": player["team"],
                "position": card["position"],
            }
    if not wanted:
        return {}

    schedule = _games_by_team(games, season)
    snap_index = SnapIndex(snaps or [], rosters or [])
    mine: Dict[str, Dict[int, dict]] = {pid: {} for pid in wanted}
    # (team, week) pairs whose stats are published: a finished game missing
    # from the weekly file yet is not a game he sat out.
    covered = set()
    for row in rows:
        if row.get("season_type") != "REG" or nflverse.as_int(row.get("season")) not in (None, season):
            continue
        week = nflverse.as_int(row.get("week"))
        team = _team(row.get("team"))
        if week is None or not team:
            continue
        covered.add((team, week))
        pid = row.get("player_id")
        if pid in mine:
            mine[pid][week] = {"row": row, "team": team}

    out: Dict[str, dict] = {}
    for pid, info in wanted.items():
        columns = COLUMNS[info["position"]]
        log = []
        for week, entry in mine[pid].items():
            row, team = entry["row"], entry["team"]
            game = schedule.get((team, week), {})
            opponent = game.get("opponent") or _team(row.get("opponent_team"))
            pct = snap_index.pct(pid, info["name"], team, week)
            log.append({
                "week": week,
                "team": team,
                "opponent": opponent,
                "home": game.get("home"),
                "result": game.get("result"),
                "snap_pct": round(pct, 3) if pct is not None else None,
                "stats": [round(nflverse.num(row.get(column, "")), 1) for column in columns],
            })
        played = set(mine[pid])
        for (team, week), game in schedule.items():
            if team == info["team"] and week not in played and (team, week) in covered:
                log.append({
                    "week": week,
                    "team": team,
                    "opponent": game["opponent"],
                    "home": game["home"],
                    "result": game["result"],
                    "played": False,
                })
        log.sort(key=lambda g: g["week"])
        out[pid] = {**info, "columns": list(columns), "games": log}
    return out
