"""Game lines: a fair spread, total, team totals and win probability per game.

Each game is described by features computed only from what was known before
it -- team ratings from play-by-play, the starting quarterbacks, the injury
report, rest, venue and weather -- and the features become points through
coefficients fitted by `pipeline/tools/backtest_games.py` (walk-forward on
2016-2023, chosen on 2024-25, confirmed on 2026). Which features exist here is
decided by that backtest; this module computes them, the tool fits them.

Everything is pure Python: the build has no numpy, it only applies the fit.

Team codes are canonical registry ids throughout (OAK, SD and STL fold into
LV, LAC and LAR), so last season's ratings carry over a relocation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .. import teams as registry
from ..sources.nflverse import PbpSummary, as_float, as_int

#: Per-play metrics a team is rated on, offense and defense (allowed).
METRICS = ("epa", "success", "pass", "rush", "wp", "plays")


# ---------------------------------------------------------------------------
# Team games


@dataclass
class TeamGame:
    """One team's side of one completed game."""

    season: int
    week: int
    game_id: str
    gameday: str
    team: str
    opp: str
    home: bool          # a true home game (not a neutral site)
    off: Dict[str, float]
    allowed: Dict[str, float]
    points: float
    points_against: float


def _team(code: str) -> Optional[str]:
    code = (code or "").strip()
    if not code:
        return None
    try:
        return registry.from_nflverse(code)
    except Exception:  # noqa: BLE001 - an unknown code is skipped, not fatal
        try:
            return registry.resolve(code)
        except Exception:  # noqa: BLE001
            return None


def _per_play(agg: Dict[str, float]) -> Optional[Dict[str, float]]:
    plays = agg.get("plays", 0.0)
    if plays < 20:  # a partial or broken game log
        return None
    return {
        "epa": agg["epa"] / plays,
        "success": agg["success"] / plays,
        "pass": agg["pass_epa"] / agg["pass_plays"] if agg["pass_plays"] else agg["epa"] / plays,
        "rush": agg["rush_epa"] / agg["rush_plays"] if agg["rush_plays"] else agg["epa"] / plays,
        "wp": agg["wp_epa"] / agg["wp_plays"] if agg["wp_plays"] >= 10 else agg["epa"] / plays,
        "plays": plays,
    }


def team_games(games: Iterable[dict], pbp: Dict[int, PbpSummary]) -> List[TeamGame]:
    """Both sides of every completed game whose season has play-by-play."""
    out: List[TeamGame] = []
    for game in games:
        season = as_int(game.get("season"))
        if season not in pbp:
            continue
        home_score, away_score = as_float(game.get("home_score")), as_float(game.get("away_score"))
        if home_score is None or away_score is None:
            continue
        summary = pbp[season]
        gid = game["game_id"]
        home_code, away_code = game["home_team"], game["away_team"]
        # Play-by-play uses the codes of its day, like games.csv.
        home_agg = summary.team_games.get((gid, home_code))
        away_agg = summary.team_games.get((gid, away_code))
        if home_agg is None or away_agg is None:
            continue
        home_pp, away_pp = _per_play(home_agg), _per_play(away_agg)
        home, away = _team(home_code), _team(away_code)
        if not (home_pp and away_pp and home and away):
            continue
        neutral = (game.get("location") or "Home").strip().lower() == "neutral"
        week = as_int(game.get("week")) or 0
        day = game.get("gameday", "")
        out.append(TeamGame(season, week, gid, day, home, away, not neutral,
                            home_pp, away_pp, home_score, away_score))
        out.append(TeamGame(season, week, gid, day, away, home, False,
                            away_pp, home_pp, away_score, home_score))
    out.sort(key=lambda g: (g.season, g.gameday, g.game_id, g.team))
    return out


# ---------------------------------------------------------------------------
# Ratings


@dataclass(frozen=True)
class RatingParams:
    decay: float = 0.9          # weight of a game per game further back
    prior_games: float = 4.0    # last season's rating counts as this many games
    regress: float = 0.6        # last season's rating keeps this share of its distance from average
    adjust_rounds: int = 3      # opponent-adjustment iterations (0 = raw)


Rating = Dict[str, Tuple[float, float]]   # metric -> (offense, allowed)


def _league_mean(ratings: Dict[str, Rating], metric: str) -> Tuple[float, float]:
    offs = [r[metric][0] for r in ratings.values()]
    alls = [r[metric][1] for r in ratings.values()]
    return sum(offs) / len(offs), sum(alls) / len(alls)


def rate(
    games: Sequence[TeamGame],
    prior: Optional[Dict[str, Rating]],
    params: RatingParams,
    teams: Iterable[str] = registry.TEAM_IDS,
) -> Dict[str, Rating]:
    """Each team's offense and defense on every metric from `games` (this
    season, all before the game being predicted), recency-weighted, blended
    with last season's ratings regressed toward average, and adjusted for the
    opponents faced."""
    teams = list(teams)
    by_team: Dict[str, List[TeamGame]] = {t: [] for t in teams}
    for g in games:
        if g.team in by_team:
            by_team[g.team].append(g)

    prior_means = {m: _league_mean(prior, m) for m in METRICS} if prior else None

    def prior_value(team: str, metric: str) -> Optional[Tuple[float, float]]:
        if not prior or team not in prior:
            return None
        off, allowed = prior[team][metric]
        mo, ma = prior_means[metric]
        return mo + params.regress * (off - mo), ma + params.regress * (allowed - ma)

    def combine(adjust: Optional[Dict[str, Rating]]) -> Dict[str, Rating]:
        out: Dict[str, Rating] = {}
        means = {m: _league_mean(adjust, m) for m in METRICS} if adjust else None
        for team in teams:
            played = by_team[team]
            n = len(played)
            rating: Rating = {}
            for metric in METRICS:
                off_sum = all_sum = weight = 0.0
                for i, g in enumerate(played):
                    w = params.decay ** (n - 1 - i)
                    off, allowed = g.off[metric], g.allowed[metric]
                    if adjust and metric != "plays" and g.opp in adjust:
                        # Credit the offense for a tough defense faced, and
                        # the defense for a strong offense faced.
                        off -= adjust[g.opp][metric][1] - means[metric][1]
                        allowed -= adjust[g.opp][metric][0] - means[metric][0]
                    off_sum += w * off
                    all_sum += w * allowed
                    weight += w
                base = prior_value(team, metric)
                if base is not None:
                    off_sum += params.prior_games * base[0]
                    all_sum += params.prior_games * base[1]
                    weight += params.prior_games
                if weight == 0:
                    rating[metric] = prior_means[metric] if prior_means else (0.0, 0.0)
                else:
                    rating[metric] = (off_sum / weight, all_sum / weight)
            out[team] = rating
        return out

    ratings = combine(None)
    if games:
        for _ in range(params.adjust_rounds):
            ratings = combine(ratings)
    return ratings


# ---------------------------------------------------------------------------
# Quarterbacks


@dataclass
class QbBook:
    """Every QB's dropbacks by game, and each team's dropbacks by QB."""

    by_qb: Dict[str, List[Tuple[int, int, int, float]]] = field(default_factory=dict)
    by_team_game: Dict[Tuple[str, str], Dict[str, int]] = field(default_factory=dict)
    week_of: Dict[str, Tuple[int, int]] = field(default_factory=dict)

    @classmethod
    def build(cls, games: Iterable[dict], pbp: Dict[int, PbpSummary]) -> "QbBook":
        book = cls()
        for game in games:
            season, week = as_int(game.get("season")), as_int(game.get("week"))
            if season is not None and week is not None:
                book.week_of[game["game_id"]] = (season, week)
        for season, summary in pbp.items():
            for (gid, qb), entry in summary.qbs.items():
                when = book.week_of.get(gid)
                team = _team(entry["team"])
                if when is None or team is None:
                    continue
                book.by_qb.setdefault(qb, []).append((when[0], when[1], entry["dropbacks"], entry["epa"]))
                book.by_team_game.setdefault((gid, team), {})[qb] = entry["dropbacks"]
        return book

    def value(self, qb: Optional[str], season: int, week: int, k: float, replacement: float) -> float:
        """EPA per dropback over this season before `week` and all of last
        season, shrunk toward `replacement` by k dropbacks."""
        dropbacks = epa = 0.0
        for s, w, n, e in self.by_qb.get(qb or "", ()):
            if (s == season and w < week) or s == season - 1:
                dropbacks += n
                epa += e
        return (epa + k * replacement) / (dropbacks + k)

    def dropbacks(self, qb: Optional[str], season: int, week: int) -> float:
        return sum(n for s, w, n, _ in self.by_qb.get(qb or "", ())
                   if (s == season and w < week) or s == season - 1)


def qb_adjustment(
    book: QbBook,
    team: str,
    starter: Optional[str],
    history: Sequence[TeamGame],
    prior_history: Sequence[TeamGame],
    season: int,
    week: int,
    params: RatingParams,
    k: float,
    replacement: float,
) -> float:
    """The starter's value minus the value behind the team's pass rating:
    the dropback mix of its rated games, weighted like the ratings. Positive
    when the starter is better than who the team has been playing."""
    if not starter:
        return 0.0
    games = [g for g in history if g.team == team]
    if not games:
        games = [g for g in prior_history if g.team == team]
    total = weight_sum = 0.0
    n = len(games)
    for i, g in enumerate(games):
        w = params.decay ** (n - 1 - i)
        for qb, drops in book.by_team_game.get((g.game_id, team), {}).items():
            total += w * drops * book.value(qb, season, week, k, replacement)
            weight_sum += w * drops
    if weight_sum == 0:
        return 0.0
    return book.value(starter, season, week, k, replacement) - total / weight_sum


# ---------------------------------------------------------------------------
# Injuries

OUT_STATUSES = {"Out", "Doubtful"}

UNITS = {
    "ol": {"T", "G", "C", "OT", "OG", "OL"},
    "skill": {"WR", "TE"},
    "front": {"DE", "DT", "NT", "DL", "OLB", "EDGE", "LB", "ILB", "MLB"},
    "secondary": {"CB", "S", "FS", "SS", "DB"},
}


def unit_of(position: str) -> Optional[str]:
    position = (position or "").strip().upper()
    for unit, positions in UNITS.items():
        if position in positions:
            return unit
    return None


def _name_key(team: str, name: str) -> Tuple[str, str]:
    return team, "".join(ch for ch in (name or "").lower() if ch.isalpha())


@dataclass
class InjuryBook:
    """Starters by snap share, and who the injury report rules out."""

    # (season, team) -> week -> {player key: snap pct}
    snaps: Dict[Tuple[int, str], Dict[int, Dict[Tuple[str, str], float]]] = field(default_factory=dict)
    # (season, week, team) -> [(player key, unit, name, position, status)]
    out: Dict[Tuple[int, int, str], List[Tuple[Tuple[str, str], str, str, str, str]]] = field(default_factory=dict)

    @classmethod
    def build(cls, snap_rows: Iterable[dict], injury_rows: Iterable[dict]) -> "InjuryBook":
        book = cls()
        for row in snap_rows:
            season, week, team = as_int(row.get("season")), as_int(row.get("week")), _team(row.get("team", ""))
            if season is None or week is None or team is None:
                continue
            pct = max(as_float(row.get("offense_pct")) or 0.0, as_float(row.get("defense_pct")) or 0.0)
            key = _name_key(team, row.get("player", ""))
            book.snaps.setdefault((season, team), {}).setdefault(week, {})[key] = pct
        for row in injury_rows:
            if (row.get("report_status") or "").strip() not in OUT_STATUSES:
                continue
            unit = unit_of(row.get("position", ""))
            season, week, team = as_int(row.get("season")), as_int(row.get("week")), _team(row.get("team", ""))
            if unit is None or season is None or week is None or team is None:
                continue
            name = (row.get("full_name") or "").strip()
            key = _name_key(team, name)
            book.out.setdefault((season, week, team), []).append(
                (key, unit, name, (row.get("position") or "").strip(), row["report_status"].strip())
            )
        return book

    def starters(self, season: int, week: int, team: str, threshold: float = 0.6) -> List[dict]:
        """Players ruled out this week who were starters: at least `threshold`
        of the snaps in two of the team's last three games."""
        weeks = self.snaps.get((season, team), {})
        recent = sorted(w for w in weeks if w < week)[-3:]
        out, seen = [], set()
        for key, unit, name, position, status in self.out.get((season, week, team), []):
            if key in seen:
                continue
            starts = sum(1 for w in recent if weeks[w].get(key, 0.0) >= threshold)
            if starts >= 2:
                seen.add(key)
                out.append({"name": name, "position": position, "unit": unit, "status": status})
        return out

    def starters_out(self, season: int, week: int, team: str, threshold: float = 0.6) -> Dict[str, int]:
        counts = dict.fromkeys(UNITS, 0)
        for player in self.starters(season, week, team, threshold):
            counts[player["unit"]] += 1
        return counts


# ---------------------------------------------------------------------------
# Features

#: What the model's line is built from. Chosen by the backtest as context, not
#: as an edge: none of these beat the closing line (see tools/backtest_games.py).
MARGIN_FEATURES = ("e_pass", "e_rush", "e_success", "hfa", "qb_diff", "rest", "bye", "short")
TOTAL_FEATURES = ("s_pass", "s_rush", "s_plays", "s_success", "qb_sum", "wind", "cold", "dome")


def game_features(
    home_rating: Rating,
    away_rating: Rating,
    neutral: bool,
    home_rest: Optional[float],
    away_rest: Optional[float],
    div_game: bool,
    qb_home: float,
    qb_away: float,
    out_home: Dict[str, int],
    out_away: Dict[str, int],
    outdoor: bool,
    wind_mph: Optional[float],
    temp_f: Optional[float],
) -> Dict[str, float]:
    """Everything the model knows about one game, home team's point of view:
    e_* are home-minus-away matchup edges, s_* their sums (for the total)."""
    row: Dict[str, float] = {}
    for m in METRICS:
        home_side = home_rating[m][0] + away_rating[m][1]   # home offense vs away defense
        away_side = away_rating[m][0] + home_rating[m][1]
        row[f"e_{m}"] = home_side - away_side
        row[f"s_{m}"] = home_side + away_side
    row["hfa"] = 0.0 if neutral else 1.0
    hr, ar = home_rest or 7.0, away_rest or 7.0
    row["rest"] = max(-7.0, min(7.0, hr - ar))
    row["bye"] = float(hr >= 13) - float(ar >= 13)
    row["short"] = float(hr <= 4) - float(ar <= 4)
    row["div"] = float(div_game)
    row["qb_diff"], row["qb_sum"] = qb_home - qb_away, qb_home + qb_away
    for unit in UNITS:
        row[f"inj_{unit}_diff"] = out_home[unit] - out_away[unit]
        row[f"inj_{unit}_sum"] = out_home[unit] + out_away[unit]
    row["dome"] = 0.0 if outdoor else 1.0
    row["wind"] = max(0.0, (wind_mph or 0.0) - 10.0) if outdoor else 0.0
    row["cold"] = max(0.0, 40.0 - temp_f) if outdoor and temp_f is not None else 0.0
    return row


def teaser_leg(spread: Optional[float], points: float = 6.0) -> Optional[dict]:
    """The 6-point teaser leg that crosses both 3 and 7, if this game has one.
    `spread` is nflverse's home margin (positive: home favored). Favorites of
    7.5-8.5 tease down to 1.5-2.5; underdogs of 1.5-2.5 tease up to 7.5-8.5.
    Returns {"home": side is the home team, "line": the teased line for that
    side (negative = laying points), "from": its line before the tease}."""
    if spread is None:
        return None
    size = abs(spread)
    home_fav = spread > 0
    if 7.5 <= size <= 8.5:
        return {"home": home_fav, "line": -size + points, "from": -size}
    if 1.5 <= size <= 2.5:
        return {"home": not home_fav, "line": size + points, "from": size}
    return None


def apply(coefs: Dict[str, float], row: Dict[str, float]) -> float:
    return coefs["intercept"] + sum(coefs[name] * row[name] for name in coefs if name != "intercept")


# ---------------------------------------------------------------------------
# Probabilities


def ecdf_over(residuals: Sequence[float], threshold: float) -> float:
    """P(residual > threshold) with half weight on ties, from a sorted list."""
    import bisect

    lo = bisect.bisect_left(residuals, threshold)
    hi = bisect.bisect_right(residuals, threshold)
    n = len(residuals)
    return ((n - hi) + 0.5 * (hi - lo)) / n


def american_to_prob(price: float) -> float:
    """-150 -> 0.6, +150 -> 0.4 (the same as app/src/domain/chance.ts)."""
    return -price / (-price + 100) if price < 0 else 100 / (price + 100)


def american_to_decimal(price: float) -> float:
    return 1 + 100 / -price if price < 0 else 1 + price / 100


def no_vig(price: float, other: Optional[float]) -> float:
    """This side's chance with the book's margin removed, when both are posted."""
    p = american_to_prob(price)
    if other is None:
        return p
    q = american_to_prob(other)
    return p / (p + q)


def expected_value(p: float, price: float) -> float:
    return p * american_to_decimal(price) - 1


# ---------------------------------------------------------------------------
# The payload

#: Printed by `python pipeline/tools/backtest_games.py --cache ... --emit`.
#: Coefficients are fitted on 2016-2025; `backtest` is what the app quotes.
GAME_MODEL = {
    "rating": {"decay": 0.9, "prior_games": 4.0, "regress": 0.6, "adjust_rounds": 3},
    "qb": {"k": 300.0, "replacement": -0.1},
    "margin": {"intercept": 0.4066, "e_pass": 23.6704, "e_rush": 15.7546, "e_success": 32.9959,
               "hfa": 1.5184, "qb_diff": 35.0027, "rest": 0.3216, "bye": -1.1945, "short": 3.5553},
    "total": {"intercept": 44.0835, "s_pass": 18.8857, "s_rush": 14.4773, "s_plays": 0.0645,
              "s_success": -9.2627, "qb_sum": 26.8663, "wind": -0.3546, "cold": -0.1542, "dome": 2.3565},
    "teaser": {
        "points": 6, "legs": 747, "hit_rate": 0.76,
        "by_period": {"2016-23": {"won": 392, "legs": 511, "hit_rate": 0.767},
                      "2024-25": {"won": 128, "legs": 174, "hit_rate": 0.736},
                      "2026": {"won": 48, "legs": 62, "hit_rate": 0.774}},
        # Per-leg breakeven for a two-team teaser at these prices.
        "breakeven": {"-110": 0.724, "-120": 0.739, "-130": 0.752},
    },
    "backtest": {
        "margin": {"games": 2989, "mae_market": 9.69, "mae_model": 10.13,
                   "mae_market_2026": 9.22, "mae_model_2026": 9.5,
                   "model_side_hit": {"2016-23": 0.465, "2024-25": 0.486, "2026": 0.483}},
        "total": {"games": 2989, "mae_market": 10.1, "mae_model": 10.18,
                  "mae_market_2026": 10.33, "mae_model_2026": 10.81,
                  "model_side_hit": {"2016-23": 0.501, "2024-25": 0.498, "2026": 0.5}},
    },
}

MARGIN_GROUPS = {
    "Team strength": ("intercept", "e_pass", "e_rush", "e_success"),
    "Home field": ("hfa",),
    "Quarterbacks": ("qb_diff",),
    "Rest": ("rest", "bye", "short"),
}
TOTAL_GROUPS = {
    "Offenses, defenses and pace": ("intercept", "s_pass", "s_rush", "s_success", "s_plays"),
    "Quarterbacks": ("qb_sum",),
    "Weather": ("wind", "cold"),
    "Indoors": ("dome",),
}


def _groups(coefs: Dict[str, float], row: Dict[str, float], groups) -> List[dict]:
    out = []
    for label, names in groups.items():
        points = sum(coefs[n] if n == "intercept" else coefs[n] * row[n] for n in names)
        out.append({"label": label, "points": round(points, 1)})
    return out


def _chance(price: Optional[float], other: Optional[float]) -> Optional[float]:
    return round(no_vig(price, other), 3) if price is not None and other is not None else None


def _market(row: dict) -> dict:
    spread, total = as_float(row.get("spread_line")), as_float(row.get("total_line"))
    prices = {k: as_float(row.get(k)) for k in (
        "home_moneyline", "away_moneyline", "home_spread_odds", "away_spread_odds", "over_odds", "under_odds")}
    market = {
        "spread": spread, "total": total,
        "home_ml": prices["home_moneyline"], "away_ml": prices["away_moneyline"],
        "home_spread_odds": prices["home_spread_odds"], "away_spread_odds": prices["away_spread_odds"],
        "over_odds": prices["over_odds"], "under_odds": prices["under_odds"],
        # Books post team totals too; nflverse does not carry them, so these
        # are what the spread and total imply.
        "home_team_total": round(total / 2 + spread / 2, 2) if spread is not None and total is not None else None,
        "away_team_total": round(total / 2 - spread / 2, 2) if spread is not None and total is not None else None,
    }
    chances = {
        "home_win": _chance(prices["home_moneyline"], prices["away_moneyline"]),
        "away_win": _chance(prices["away_moneyline"], prices["home_moneyline"]),
        "home_cover": _chance(prices["home_spread_odds"], prices["away_spread_odds"]),
        "away_cover": _chance(prices["away_spread_odds"], prices["home_spread_odds"]),
        "over": _chance(prices["over_odds"], prices["under_odds"]),
        "under": _chance(prices["under_odds"], prices["over_odds"]),
    }
    return market, chances


def build(
    games: List[dict],
    pbp: Dict[int, PbpSummary],
    injuries: List[dict],
    snaps: List[dict],
    schedule_payload: dict,
    season: int,
    week: Optional[int],
    model: dict = GAME_MODEL,
) -> dict:
    """gamelines.json: this week's games with the market's chances (vig
    removed), the 6-point teaser legs, the model's own line and what moves it,
    the starting QBs and the starters ruled out."""
    payload = {"season": season, "week": week, "teaser": model["teaser"],
               "backtest": model["backtest"], "games": []}
    if week is None:
        return payload

    params = RatingParams(**model["rating"])
    season_params = RatingParams(decay=1.0, prior_games=params.prior_games,
                                 regress=params.regress, adjust_rounds=params.adjust_rounds)
    tg = team_games(games, pbp)
    current = [g for g in tg if g.season == season and g.week < week]
    previous = [g for g in tg if g.season == season - 1]
    prior = rate(previous, None, season_params) if previous else None
    ratings = rate(current, prior, params)
    qbs = QbBook.build(games, pbp)
    inj = InjuryBook.build(snaps, injuries)
    k, replacement = model["qb"]["k"], model["qb"]["replacement"]
    rows = {g["game_id"]: g for g in games}

    for game in schedule_payload.get("games", []):
        if game.get("week") != week or game["id"] not in rows:
            continue
        row = rows[game["id"]]
        home, away = game["home"], game["away"]
        weather = game.get("weather") or {}
        if weather:
            outdoor = weather.get("roof") == "outdoor"
            wind, temp = weather.get("wind_mph"), weather.get("temp_f")
        else:
            outdoor = (row.get("roof") or "").strip() in ("outdoors", "open")
            wind, temp = as_float(row.get("wind")), as_float(row.get("temp"))

        starters = {}
        for side, team in (("home", home), ("away", away)):
            qb_id = (row.get(f"{side}_qb_id") or "").strip() or None
            adj = qb_adjustment(qbs, team, qb_id, current, previous, season, week, params, k, replacement)
            starters[side] = {"id": qb_id, "name": (row.get(f"{side}_qb_name") or "").strip() or None,
                              "vs_usual": round(adj, 3)}
        out = {"home": inj.starters(season, week, home), "away": inj.starters(season, week, away)}
        features = game_features(
            ratings[home], ratings[away], neutral=bool(game.get("neutral")),
            home_rest=as_float(row.get("home_rest")), away_rest=as_float(row.get("away_rest")),
            div_game=bool(game.get("div_game")),
            qb_home=starters["home"]["vs_usual"], qb_away=starters["away"]["vs_usual"],
            out_home={u: sum(p["unit"] == u for p in out["home"]) for u in UNITS},
            out_away={u: sum(p["unit"] == u for p in out["away"]) for u in UNITS},
            outdoor=outdoor, wind_mph=wind, temp_f=temp,
        )
        margin = apply(model["margin"], features)
        total = apply(model["total"], features)
        for side in ("home", "away"):
            # Points this QB adds to his own team's margin versus who it has been playing.
            starters[side]["points"] = round(model["margin"]["qb_diff"] * starters[side]["vs_usual"], 1)

        market, chances = _market(row)
        leg = teaser_leg(market["spread"], model["teaser"]["points"])
        payload["games"].append({
            "id": game["id"], "kickoff": game.get("kickoff"), "status": game.get("status"),
            "home": home, "away": away, "neutral": bool(game.get("neutral")),
            "home_score": game.get("home_score"), "away_score": game.get("away_score"),
            "market": market, "chances": chances,
            "teaser": None if leg is None else {
                "team": home if leg["home"] else away, "line": leg["line"], "from": leg["from"]},
            "model": {
                "spread": round(margin, 1), "total": round(total, 1),
                "home_points": round((total + margin) / 2, 1), "away_points": round((total - margin) / 2, 1),
                "spread_factors": _groups(model["margin"], features, MARGIN_GROUPS),
                "total_factors": _groups(model["total"], features, TOTAL_GROUPS),
            },
            "qbs": starters,
            "injuries": out,
            "weather": {"outdoor": outdoor, "wind_mph": wind, "temp_f": temp},
        })
    payload["games"].sort(key=lambda g: (g["kickoff"] or "", g["id"]))
    return payload
