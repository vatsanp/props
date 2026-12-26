"""The 20 team stat tables, computed from nflverse.

Replaces the TeamRankings scrape (which went behind a bot challenge in December
2026) and reproduces its numbers exactly -- checked against TeamRankings' last
snapshot, every value and rank of all 20 stats matched. The definitions that
took matching:

- Passing yards are net: `passing_yards + sack_yards_lost` (sack yards are
  stored as negatives).
- A defense's sacks are the opponent's `sacks_suffered`, not `def_sacks`
  (which credits half sacks and differs slightly).
- Defensive TDs are `def_tds + fumble_recovery_tds`.
- Home means a true home game; every other game, neutral sites included, is
  away.
- A season includes its playoff games; that is how TeamRankings' previous-season
  column read, and it keeps the current season consistent in January.

Points come from games.csv, first-quarter points from play-by-play
(sources/nflverse.fetch_q1_scores), everything else from stats_team_week.
Every stat counts the same games: those with a team-week row for both teams and
a final score. A game play-by-play has not caught up on is left out of the two
first-quarter stats only.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from .. import teams as registry
from ..config import STATS
from ..models import StatSet, StatTable, TeamStat
from ..sources.nflverse import as_float, num
from .stats import _rank_by_value, from_tables

#: Decimal places kept; distinct per-game means over a season differ by more.
PLACES = 3

Extractor = Callable[["_Season", str, str], Optional[float]]


class _Season:
    """One season's team-games, indexed for the extractors."""

    def __init__(self, games: List[dict], weeks: List[dict], q1: Dict[str, Tuple[float, float]], season: int):
        finals = {
            g["game_id"]: g
            for g in games
            if g.get("season") == str(season)
            and as_float(g.get("home_score", "")) is not None
            and as_float(g.get("away_score", "")) is not None
        }
        rows = {(r["game_id"], r["team"]): r for r in weeks if r["game_id"] in finals}
        self.games = finals
        self.q1 = q1
        self.rows: Dict[Tuple[str, str], dict] = {}
        self.team_games: Dict[str, List[str]] = {}
        for (game_id, team), row in rows.items():
            # Opponent stats need the other side's row too.
            if (game_id, row["opponent_team"]) not in rows:
                continue
            self.rows[(game_id, team)] = row
            self.team_games.setdefault(team, []).append(game_id)
        for team, game_ids in self.team_games.items():
            game_ids.sort(key=lambda gid: (finals[gid].get("gameday", ""), gid))

    def own(self, game_id: str, team: str) -> dict:
        return self.rows[(game_id, team)]

    def opponent(self, game_id: str, team: str) -> dict:
        return self.rows[(game_id, self.rows[(game_id, team)]["opponent_team"])]

    def is_home(self, game_id: str, team: str) -> bool:
        game = self.games[game_id]
        neutral = (game.get("location") or "Home").strip().lower() == "neutral"
        return game["home_team"] == team and not neutral

    def score(self, game_id: str, team: str, against: bool) -> float:
        game = self.games[game_id]
        mine, theirs = float(game["home_score"]), float(game["away_score"])
        if game["home_team"] != team:
            mine, theirs = theirs, mine
        return theirs if against else mine

    def q1_score(self, game_id: str, team: str, against: bool) -> Optional[float]:
        if game_id not in self.q1:
            return None
        mine, theirs = self.q1[game_id]
        if self.games[game_id]["home_team"] != team:
            mine, theirs = theirs, mine
        return theirs if against else mine


def _own(*columns: str) -> Extractor:
    return lambda s, g, t: sum(num(s.own(g, t).get(c, "")) for c in columns)


def _opp(*columns: str) -> Extractor:
    return lambda s, g, t: sum(num(s.opponent(g, t).get(c, "")) for c in columns)


EXTRACT: Dict[str, Extractor] = {
    "passing_yards_per_game": _own("passing_yards", "sack_yards_lost"),
    "opponent_passing_yards_per_game": _opp("passing_yards", "sack_yards_lost"),
    "passing_tds_per_game": _own("passing_tds"),
    "opponent_passing_tds_per_game": _opp("passing_tds"),
    "rushing_yards_per_game": _own("rushing_yards"),
    "opponent_rushing_yards_per_game": _opp("rushing_yards"),
    "rushing_tds_per_game": _own("rushing_tds"),
    "opponent_rushing_tds_per_game": _opp("rushing_tds"),
    "points_per_game": lambda s, g, t: s.score(g, t, against=False),
    "opponent_points_per_game": lambda s, g, t: s.score(g, t, against=True),
    "q1_points_per_game": lambda s, g, t: s.q1_score(g, t, against=False),
    "opponent_q1_points_per_game": lambda s, g, t: s.q1_score(g, t, against=True),
    "fg_made_per_game": _own("fg_made"),
    "opponent_fg_attempts_per_game": _opp("fg_att"),
    "interceptions_thrown_per_game": _own("passing_interceptions"),
    "opponent_interceptions_thrown_per_game": _opp("passing_interceptions"),
    "sacks_per_game": _opp("sacks_suffered"),
    "opponent_sacks_per_game": _own("sacks_suffered"),
    "defensive_tds_per_game": _own("def_tds", "fumble_recovery_tds"),
    "opponent_defensive_tds_per_game": _opp("def_tds", "fumble_recovery_tds"),
}


def _mean(values: List[float]) -> Optional[float]:
    return round(sum(values) / len(values), PLACES) if values else None


def _splits(season: _Season, stat_id: str, team: str) -> Dict[str, Optional[float]]:
    """season / last3 / last1 / home / away for one team, None where no games."""
    extract = EXTRACT[stat_id]
    played = []
    for game_id in season.team_games.get(team, []):
        value = extract(season, game_id, team)
        if value is not None:
            played.append((game_id, value))
    values = [v for _, v in played]
    return {
        "season": _mean(values),
        "last3": _mean(values[-3:]),
        "last1": _mean(values[-1:]),
        "home": _mean([v for g, v in played if season.is_home(g, team)]),
        "away": _mean([v for g, v in played if not season.is_home(g, team)]),
    }


def build(
    games: List[dict],
    cur_weeks: List[dict],
    prev_weeks: List[dict],
    cur_q1: Dict[str, Tuple[float, float]],
    prev_q1: Dict[str, Tuple[float, float]],
    season: int,
) -> StatSet:
    current = _Season(games, cur_weeks, cur_q1, season)
    previous = _Season(games, prev_weeks, prev_q1, season - 1)

    # Canonical id -> that season's nflverse abbreviation (a relocated team
    # changes code between seasons). A team with no games yet is simply absent.
    codes = {registry.from_nflverse(code): code for code in current.team_games}
    prev_codes = {registry.from_nflverse(code): code for code in previous.team_games}
    missing = sorted(set(registry.TEAM_IDS) - set(prev_codes))
    if missing:
        raise ValueError(f"team stats: no {season - 1} games for {missing}")

    tables: Dict[str, StatTable] = {}
    for stat_id in STATS:
        better = STATS[stat_id].higher_is_better
        rows = {}
        for team_id in registry.TEAM_IDS:
            rows[team_id] = _splits(current, stat_id, codes.get(team_id, ""))
            rows[team_id]["prev_season"] = _splits(previous, stat_id, prev_codes[team_id])["season"]

        prev_ranks = _rank_by_value({t: r["prev_season"] for t, r in rows.items()}, better)
        ranks = _rank_by_value({t: r["season"] for t, r in rows.items()}, better)
        # Until every team has played this season, rank on last season so no
        # team is left unranked (week 1 starts on a Thursday).
        if len(ranks) < len(registry.TEAM_IDS):
            ranks = prev_ranks
        if len(ranks) < len(registry.TEAM_IDS):
            raise ValueError(f"{stat_id}: cannot rank all 32 teams")
        counts: Dict[int, int] = {}
        for rank in ranks.values():
            counts[rank] = counts.get(rank, 0) + 1

        tables[stat_id] = StatTable(
            stat_id=stat_id,
            season=season,
            prev_season_year=season - 1,
            teams={
                team_id: TeamStat(
                    team=team_id,
                    rank=ranks[team_id],
                    tied=counts[ranks[team_id]] > 1,
                    pct=round((32 - ranks[team_id]) / 31, 4),
                    season=row["season"],
                    last3=row["last3"],
                    last1=row["last1"],
                    home=row["home"],
                    away=row["away"],
                    prev_season=row["prev_season"],
                    prev_rank=prev_ranks.get(team_id),
                )
                for team_id, row in rows.items()
            },
        )
    return from_tables(tables)
