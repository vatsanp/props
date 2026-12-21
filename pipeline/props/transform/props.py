"""Turn a soft matchup plus a busy player into a recommendation.

The rule mirrors the team-level mismatch rule this project started with: only
surface the extremes. A defense has to be bottom-third against the position,
the player has to be someone who actually gets the ball, and he has to be
playing. Everything else is noise dressed up as a pick.

The score is a weighted sum of three published components rather than a fitted
model, because every card has to be explainable in one sentence:

    score = 0.45*softness + 0.35*usage + 0.20*confidence

Usage is the player's share as of now: when a teammate is out, usage.py swaps
in the games since he went down, or an estimate for a fresh injury, and the
card carries that `basis` and says so in its rationale. An estimate costs
confidence (ESTIMATE_CONFIDENCE).

The `projection` a line is judged against is his average, adjusted where a
walk-forward backtest of 2026 (weeks 5-13, each predicted from the weeks
before) showed it helps:

    projection = base x regression x matchup_factor x game_script.factor
                 x snap_factor x weather.factor x qb_change.factor
                 x status_factor

`base` is his average, except:

- receiving yards: halfway toward what his targets and air yards are usually
  worth (OPPORTUNITY_WEIGHT);
- a back's carries, and his rushing yards through them: his recent carries,
  times his season yards per carry;
- anytime TD: part of the way toward his expected touchdowns -- what his
  carries and targets are worth given where on the field they happened
  (ffopportunity, see usage.py). Receivers lean 70% (TD_EXPECTED_WEIGHT): log
  loss on their cards fell 9-12%, because the touchdowns a receiver happened
  to score are mostly noise and the red-zone targets behind them are not.
  Backs lean only 30%: for them it helped weeks 5-9 and hurt weeks 10-13, the
  model rating goal-line carries below what featured backs convert.

`regression` pulls a big average back toward the market's typical one. A
player qualifies for a card on a good average, and his next game regresses:
across 2025 the top quarter of averages came in 12-27% under, the bottom
quarter slightly over. His base is blended with a fraction of the mean base
of every qualifying player, as if that were a few extra games, and in most
markets with his own last season too (REGRESSION, PRIOR_GAMES): fitted on
2025 and kept where it also cut the 2026 error. Last season enters only
here, never as a share or a role. Receivers' catches also get a flat trim
(REGRESSION_SCALE).
Like snap_factor, never on a card whose role is rebuilt around an injured
teammate (`basis`): the games since measure the new role.

`matchup_factor` is the defense's allowed-per-game over the league average,
bounded, then raised to MATCHUP_STRENGTH. At full strength the stretch made 11
of 14 markets worse; half strength beat full in 12 of 14. Rushing yards are the
exception (full strength cut its error 3.5%) and keep it. Receivers' touchdown
markets get none: the stretch hurt them, and game script does the job better.
A back's touchdowns keep half: a run defense that gives up scores matters.

`game_script.factor` is the team's implied total this week (from the spread and
total) over its usual implied total, raised to GAME_SCRIPT_EXPONENT, bounded.
It helped anytime TD, passing TDs (-3.0% error) and passing yards (-1.9%); for
receiving, rushing, receptions and carries it was noise, so they get none.

`snap_factor` is his recent snap share over his season one, raised to
SNAP_EXPONENT, bounded, and never on a card whose role is already rebuilt
around an injured teammate (`basis`). It helped backs' carries (-2.0% error)
and rushing yards (-1.8%) only; for receivers and tight ends it made every
market worse, so there it is shown, not used.

`weather.factor` trims the passing game for wind at an outdoor stadium:
1 - slope x (forecast mph over WIND_THRESHOLD), floored. Fitted on 2019-2024
games against Open-Meteo's archived wind for each kickoff (the same source as
the forecast) and confirmed on 2025-26: in games at 12+ mph it cut the error
2-9% for passing yards and TDs and for receivers' and tight ends' yards and
catches. Backs' and rushing markets showed no effect and get none; neither do
touchdown props, where the fit was noise.

`qb_change.factor` trims a receiver's catches (x0.91) and yards (x0.89) when
a fresh backup starts at quarterback -- one with under two starts this season
in place of the man who has thrown the most. Fitted on 2019-2024 and
confirmed on 2025-26; tight ends and backs showed no effect.

`status_factor` trims a player listed Questionable on this week's injury
report (STATUS_FACTOR): backs' carries and catches x0.86, their yards x0.96
and touchdowns x0.90, receivers' and tight ends' markets x0.96. Fitted on
2025 (players who then played; those ruled out never get a card) and
confirmed on 2026, where it cut the error on those cards in every market
group, backs' carries and catches most (27%). Quarterbacks were too few to
fit. Not used: a first game back after missing games (2025 x0.5, 2026 x0.8,
and no gain on 2026) and the opponent's injured defenders (Out or Doubtful
starters at corner, safety, linebacker or the line moved nothing, and in
the wrong direction).

`lineup.factor` moves the base to his games weighted by lineup (usage.py
`lineup`): games with another main passer than this week's starter count
less, and for backs so do games where a key backfield teammate's status
differs from now. The regression then counts his effective games. Applied
to every RB, WR and TE market. Backs' markets gained (carries 1.0-1.2% less
error, rushing yards 0.5%, anytime TD log loss 0.5-0.8%); for receivers and
tight ends the quarterback term cost up to 0.2% on 2026 and is kept, mild,
by choice. LINEUP_SKIP_MARKETS turns a market off.

`outlier` flags one game that props up his average: the biggest game in his
log, when it sits more than OUTLIER_SPREADS typical spreads (the chance
model's yards_cv or count dispersion) above the median of the rest, at least
one spread clear of his next-best game, and dropping it lowers the average by
OUTLIER_NOTE_GAP or more. Not for touchdown markets, where a three-TD game is
an ordinary count. It is shown, not used: capping such games in the base was
backtested (2025 fit, 2026 confirm) and regression to the mean already
absorbs them -- no market gained more than 0.3%, QB passing and rushing yards
got worse, and capping the defenses' games did nothing. The hit-rate half of
the chance counts the game once, like any other over.

Sportsbook lines are not known here: they move every few minutes and arrive
through the Worker, not the pipeline. Instead each card carries a `projection`
(and, for touchdown markets, a `td_prob`) plus a `log` of his per-game values,
and the payload publishes `line_weight` and `line_model`. On-device the app
estimates his chance of clearing each book's line (how often he has, plus a
distribution around the projection), leans it toward the books' own number,
and prices it: expected value at that book's odds. EV moves the score by up to
`line_weight` and also caps it -- with no edge at the price a card tops out at
`fair_ceiling` -- see app/src/domain/chance.ts and score.ts. With no line the
score is exactly this one.
"""

from __future__ import annotations

import math
import statistics
from typing import Dict, List, Optional, Tuple

from .. import chance as chance_module
from .. import teams as registry
from ..markets import EXPECTED_TD_COLUMNS, MARKETS, MARKET_ORDER, Market, share_column_for
from . import dvp as dvp_module
from . import usage as usage_module

#: A defense must be at least this soft (rank 1 = softest of 32).
MAX_SOFTNESS_RANK = 10

#: Games of evidence at which confidence saturates.
CONFIDENCE_GAMES = 6.0

#: Confidence multiplier when a player's bigger role is an estimate (a
#: teammate out for the first time) rather than games already played without
#: him. See usage.py.
ESTIMATE_CONFIDENCE = 0.75

WEIGHTS = {"softness": 0.45, "usage": 0.35, "confidence": 0.20}

#: The most a sportsbook line can move a score, either way (0.20 = 20 points
#: of 100). Applied on-device as an adjustment, not a re-weighting: a fair line
#: leaves the score alone, so a card does not drop just because a book posted.
LINE_WEIGHT = 0.20

#: Relative edge (projection vs line) at which `value` saturates at 0 or 1.
#: For touchdown markets the same number is read as probability points.
#: Superseded by LINE_MODEL; still published for app builds that predate it.
VALUE_SCALE = 0.25

#: How the app turns a line into a score adjustment (app/src/domain/score.ts)
#: and a projection into his chance of clearing it (chance.ts, mirrored in
#: props/chance.py). The chance settings were fitted on the 2025 season's
#: cards (weeks 5-18, each projected from the weeks before) scored at lines
#: around each projection, and confirmed on 2026 weeks 5-14: log loss fell
#: 2.5-6% in every over/under market and 2-7% for anytime TD.
LINE_MODEL = {
    # Expected value per unit staked at which the adjustment saturates and the
    # ceiling reaches 100.
    "ev_scale": 0.10,
    # The most a card can score when the bet has no edge at its price.
    "fair_ceiling": 0.80,
    # Weight on our chance of clearing the line; the rest is the books' no-vig
    # chance. Our model is crude: trusting it fully invents edges. Untested:
    # there are not yet enough real lines to fit it.
    "model_weight": 0.5,
    # Pseudo-games the distribution is worth when blended with his hit rate.
    # It was 4, which let a ten-game hit rate outweigh the projection 70/30;
    # how often he happened to clear a number is mostly noise, and the fit
    # wanted 16-64 in every market.
    "hit_prior_games": 32,
    # Pseudo-games the default spread is worth against his own game-to-game
    # spread (it used to share hit_prior_games).
    "spread_prior_games": 16,
    # Spread of a yardage game around its projection, relative to it. Looked
    # up by market, then metric (what older app builds read), then default.
    # Wider than the old 0.6 for receivers: a 60-yard receiver's next game
    # really is anywhere from 10 to 130.
    "yards_cv": {
        "qb_passing_yards": 0.35,
        "qb_rushing_yards": 0.7,
        "rb_rushing_yards": 0.6,
        "rb_receiving_yards": 1.2,
        "wr_receiving_yards": 1.1,
        "te_receiving_yards": 0.7,
        "passing_yards": 0.35,
        "rushing_yards": 0.6,
        "receiving_yards": 1.1,
        "default": 0.6,
    },
    # Count markets' variance over their mean: above 1 a negative binomial
    # (carries swing with game script), below 1 a binomial (passing TDs are
    # steadier than Poisson). Absent means Poisson.
    "count_dispersion": {
        "wr_receptions": 1.25,
        "te_receptions": 1.25,
        "rb_receptions": 2.0,
        "rb_carries": 2.0,
        "qb_passing_tds": 0.8,
    },
}

#: How far a receiving-yards projection leans from his average toward what his
#: targets and air yards are usually worth. 0.5 sat within 0.03 yards of each
#: position's best weight in the 2026 backtest; one season is too little to
#: tune per position.
OPPORTUNITY_WEIGHT = 0.5

#: Below this gap between the projection base and his average, the rationale
#: does not mention it.
BASE_NOTE_GAP = 0.08

#: How far a matchup may stretch a player's average, either way. Keeps one
#: freak early-season game from projecting a receiver to 200 yards.
MATCHUP_FACTOR_BOUNDS = (0.6, 1.6)

#: The exponent on the bounded matchup ratio: 0.5 moves a projection half as
#: far (in log terms) as the raw ratio would. See the module docstring.
MATCHUP_STRENGTH = 0.5
MATCHUP_STRENGTH_BY_MARKET = {
    "rb_rushing_yards": 1.0,
    "wr_anytime_td": 0.0,
    "te_anytime_td": 0.0,
}

#: Anytime TD: how far the projection leans from the touchdowns he scored per
#: game toward the touchdowns his touches were worth. See the module docstring.
TD_EXPECTED_WEIGHT = 0.7
TD_EXPECTED_WEIGHT_BY_MARKET = {"rb_anytime_td": 0.3}

#: Markets whose projection follows Vegas's implied team total, and how hard.
#: Every other market gets no game-script factor.
GAME_SCRIPT_EXPONENT = {
    "rb_anytime_td": 1.0,
    "wr_anytime_td": 1.0,
    "te_anytime_td": 1.0,
    "qb_passing_tds": 1.0,
    "qb_passing_yards": 0.5,
}
GAME_SCRIPT_BOUNDS = (0.75, 1.33)

#: Earlier games with a spread and total a team needs before its usual
#: implied total is trusted.
MIN_SCRIPT_GAMES = 2

#: Below this gap from 1, the rationale does not mention game script.
SCRIPT_NOTE_GAP = 0.05

#: Markets whose projection follows his recent snap share against his season
#: one, and how hard. Every other market shows it but does not use it.
SNAP_EXPONENT: Dict[str, float] = {"rb_carries": 1.0, "rb_rushing_yards": 1.0}
SNAP_FACTOR_BOUNDS = (0.8, 1.25)

#: Recent and season snap shares this far apart get a sentence on the card.
SNAP_NOTE_GAP = 0.08

#: Wind: projection lost per mph of forecast wind above WIND_THRESHOLD.
WIND_EFFECTS = {
    "qb_passing_yards": 0.012,
    "qb_passing_tds": 0.024,
    "wr_receiving_yards": 0.014,
    "te_receiving_yards": 0.014,
    "wr_receptions": 0.009,
    "te_receptions": 0.012,
}
WIND_THRESHOLD = 8.0
WIND_FLOOR = 0.7

#: A weather factor at or below this gets a sentence on the card.
WEATHER_NOTE_FACTOR = 0.97

#: Regression to the mean: market -> (pseudo-games, prior fraction). His base
#: is blended with `fraction` x the market's typical base (the mean over every
#: player in the league who qualifies for the market this week) and, where
#: PRIOR_GAMES has the market, his own last season:
#:
#:     base' = (n x base + p x last season + g x fraction x typical) / (n + p + g)
#:
#: Fitted jointly on the 2025 season (weeks 2-18, each predicted from the
#: weeks before) and kept per market only where it also cut the 2026 error
#: (weeks 2-14) without costing weeks 5+ more than 0.5%. The fraction sits
#: below 1 because a man who qualifies for a card was selected on a good
#: average, and the next game regresses past the group's mean. Tight ends'
#: yards and touchdowns get none (a personal prior helped their first weeks
#: but hurt the rest); backs' rushing yards and receivers' touchdowns keep the
#: typical prior alone (his own last season did not help them).
REGRESSION = {
    "qb_passing_yards": (4, 0.85),
    "qb_passing_tds": (12, 0.90),
    "qb_rushing_yards": (12, 0.75),
    "rb_carries": (1, 0.75),
    "rb_rushing_yards": (4, 0.75),
    "rb_receptions": (2, 0.60),
    "rb_receiving_yards": (1, 0.40),
    "te_receptions": (2, 0.80),
    "wr_receiving_yards": (1, 0.50),
    "rb_anytime_td": (1, 0.50),
    "wr_anytime_td": (8, 0.60),
}

#: Markets whose projection is trimmed flat: a receiver's catches ran 13% under
#: his average the next week across 2025 (8% in 2026), more than regressing
#: toward the group's mean explained.
REGRESSION_SCALE = {"wr_receptions": 0.85}

#: His own last season in the regression prior: market -> pseudo-games a full
#: prior season is worth (fewer games count proportionally, up to
#: PRIOR_FULL_GAMES). On 2026 it cut weeks 2-4 error 2-17% and the whole
#: season's 1-5%: a quarterback who ran for 40 yards a game last year is not
#: a typical quarterback. Markets absent use no personal prior.
PRIOR_GAMES: Dict[str, float] = {
    "qb_passing_yards": 6,
    "qb_passing_tds": 6,
    "qb_rushing_yards": 6,
    "rb_carries": 1,
    "rb_receptions": 1,
    "rb_receiving_yards": 2,
    "te_receptions": 3,
    "wr_receiving_yards": 6,
    "wr_receptions": 3,
    "rb_anytime_td": 2,
}
PRIOR_FULL_GAMES = 8
#: How much a prior season with another team counts (0.5 fitted best in both
#: seasons, though barely).
TEAM_CHANGE_WEIGHT = 0.5

#: A regression factor at or below this gets a sentence on the card.
REGRESSION_NOTE_FACTOR = 0.92

#: A single game is flagged as an outlier when it sits this many typical
#: spreads above the median of his other games, and OUTLIER_APART spreads
#: above the next-best one (two big games are a pattern, not an outlier)...
OUTLIER_SPREADS = 2.0
OUTLIER_APART = 1.0
#: ...dropping it lowers his average by at least this share...
OUTLIER_NOTE_GAP = 0.10
#: ...and he has at least this many games (fewer have no real median).
OUTLIER_MIN_GAMES = 4

#: Markets whose base ignores lineup weighting.
LINEUP_SKIP_MARKETS: set = set()
#: A lineup factor this far from 1 gets a sentence on the card.
LINEUP_NOTE_GAP = 0.04

#: The word for one of a market's units, as in "a 150-yard game".
UNIT_WORDS = {"yds": "yard", "rec": "catch", "att": "carry"}

#: A fresh backup quarterback (usage.py `qb_change`): what his receivers keep
#: of their usual numbers. Fitted on 2019-2024 (260 team-games where a
#: quarterback with under two starts took over), relative to the same
#: receivers' normal weeks, and confirmed on 2025-26 (89 team-games: 0.91
#: and 0.89 again). Tight ends' and backs' numbers held up, and receivers'
#: touchdowns, though lower, were not clear of noise, so they get none.
QB_CHANGE_FACTOR = {"wr_receptions": 0.91, "wr_receiving_yards": 0.89}

#: What a player listed with this injury status keeps of his projection, per
#: market. Fitted on 2025 cards for players who then played -- actual over
#: projection, against unlisted players' -- and confirmed on 2026, where the
#: listed came in lower still (backs x0.75, receivers x0.85 on catches).
#: Practice status (limited, full) did not separate them.
_RB_COUNTS, _RB_YARDS, _RB_TD, _RECEIVER = 0.86, 0.96, 0.90, 0.96
STATUS_FACTOR = {
    "Questionable": {
        "rb_carries": _RB_COUNTS, "rb_receptions": _RB_COUNTS,
        "rb_rushing_yards": _RB_YARDS, "rb_receiving_yards": _RB_YARDS,
        "rb_anytime_td": _RB_TD,
        **{
            f"{position}_{kind}": _RECEIVER
            for position in ("wr", "te")
            for kind in ("receptions", "receiving_yards", "anytime_td")
        },
    },
}


def status_factor(player: dict, market: Market) -> float:
    """His injury status's toll on this market (1 where the fit showed none)."""
    return STATUS_FACTOR.get(player.get("status"), {}).get(market.id, 1.0)


def league_averages(dvp_payload: dict) -> Dict[Tuple[str, str], float]:
    """Mean allowed per game across every defense, per (position, metric)."""
    sums: Dict[Tuple[str, str], List[float]] = {}
    for positions in dvp_payload["defenses"].values():
        for position, metrics in positions.items():
            for metric, cell in metrics.items():
                value = cell.get("allowed_per_game")
                if value is not None:
                    sums.setdefault((position, metric), []).append(value)
    return {key: sum(values) / len(values) for key, values in sums.items() if values}


def matchup_factor(
    allowed: float, league_avg: Optional[float], strength: float = 1.0
) -> float:
    """How generous this defense is, bounded, at the given strength."""
    if not league_avg or league_avg <= 0:
        return 1.0
    low, high = MATCHUP_FACTOR_BOUNDS
    return min(max(allowed / league_avg, low), high) ** strength


def matchup_strength(market: Market) -> float:
    return MATCHUP_STRENGTH_BY_MARKET.get(market.id, MATCHUP_STRENGTH)


def projection(
    produced: float, allowed: float, league_avg: Optional[float], strength: float = 1.0
) -> float:
    """The player's average, stretched by how generous this defense is."""
    return round(produced * matchup_factor(allowed, league_avg, strength), 2)


def implied_totals(game: dict) -> Optional[Dict[str, float]]:
    """Points Vegas expects each team to score. nflverse's spread is positive
    when the home team is favored."""
    spread, total = game.get("spread"), game.get("total")
    if spread is None or total is None:
        return None
    return {game["home"]: total / 2 + spread / 2, game["away"]: total / 2 - spread / 2}


def usual_implied(games: List[dict], team: str, before_week: int) -> Optional[float]:
    """The team's mean implied total over its earlier regular-season games."""
    values = []
    for game in games:
        if game.get("type", "REG") != "REG" or game["week"] >= before_week:
            continue
        if team not in (game["home"], game["away"]):
            continue
        implied = implied_totals(game)
        if implied is not None:
            values.append(implied[team])
    return sum(values) / len(values) if len(values) >= MIN_SCRIPT_GAMES else None


def game_script(game: dict, team: str, games: List[dict]) -> Optional[dict]:
    """This week's implied total against his team's usual one, or None when
    either is unknown."""
    implied = implied_totals(game)
    usual = usual_implied(games, team, game["week"]) if implied else None
    if not implied or not usual or usual <= 0:
        return None
    return {"implied": implied[team], "usual": usual}


def snap_factor(player: dict, market: Market) -> Optional[float]:
    """Recent snap share against season, for the markets that use it; None
    when it does not apply."""
    k = SNAP_EXPONENT.get(market.id)
    share = player.get("snap_share")
    if not k or not share or player.get("basis") or share["season"] <= 0:
        return None
    low, high = SNAP_FACTOR_BOUNDS
    return min(max((share["recent"] / share["season"]) ** k, low), high)


def weather_factor(weather: Optional[dict], market: Market) -> float:
    """The forecast wind's toll on this market. 1 indoors or with no forecast."""
    slope = WIND_EFFECTS.get(market.id)
    wind = (weather or {}).get("wind_mph")
    if not slope or wind is None:
        return 1.0
    return max(1 - slope * max(0.0, wind - WIND_THRESHOLD), WIND_FLOOR)


def script_factor(script: Optional[dict], market: Market) -> float:
    k = GAME_SCRIPT_EXPONENT.get(market.id, 0.0)
    if not script or not k:
        return 1.0
    low, high = GAME_SCRIPT_BOUNDS
    return min(max((script["implied"] / script["usual"]) ** k, low), high)


def td_probability(expected_tds: float) -> float:
    """P(at least one touchdown), treating touchdowns as Poisson."""
    return round(1.0 - math.exp(-max(expected_tds, 0.0)), 4)


def confidence(defense_games: int, player_games: int) -> float:
    """Driven by whichever side has seen fewer games. Capped at 1."""
    games = min(defense_games, player_games)
    return round(min(games / CONFIDENCE_GAMES, 1.0), 4) if games > 0 else 0.0


def score(softness_pct: float, usage_pct: float, conf: float) -> float:
    return round(
        WEIGHTS["softness"] * softness_pct
        + WEIGHTS["usage"] * usage_pct
        + WEIGHTS["confidence"] * min(conf, 1.0),
        4,
    )


def build(
    schedule_payload: dict,
    dvp_payload: dict,
    usage_payload: dict,
    week: Optional[int] = None,
    max_rank: int = MAX_SOFTNESS_RANK,
) -> dict:
    week = week if week is not None else schedule_payload.get("current_week")
    games = [
        game
        for game in schedule_payload["games"]
        if week is not None and game["week"] == week
    ]

    # Expressed as "bottom `max_rank` of 32", but applied as a percentile so a
    # metric with fewer than 32 ranked defenses does not quietly let a stingy
    # defense through on a compressed scale.
    threshold = (32 - max_rank) / 31

    usage_pcts = _usage_percentiles(usage_payload)
    averages = league_averages(dvp_payload)
    typical = typical_bases(usage_payload)
    recommendations: List[dict] = []

    for game in games:
        for offense, defense in ((game["home"], game["away"]), (game["away"], game["home"])):
            script = game_script(game, offense, schedule_payload["games"])
            for market_id in MARKET_ORDER:
                market = MARKETS[market_id]
                cell = dvp_module.lookup(
                    dvp_payload, defense, market.position, market.metric
                )
                if cell is None or cell["softness_pct"] < threshold:
                    continue
                # A defense that has allowed none of this is not a soft
                # matchup. Early in a season most defenses are tied at zero for
                # the touchdown markets, and every one of them would otherwise
                # rank 1 and be sold as the league's weakest.
                if cell["allowed_per_game"] <= 0:
                    continue

                for player in usage_module.players_for(
                    usage_payload, offense, market.position
                ):
                    card = _card(
                        game, market, offense, defense, cell, player, usage_pcts,
                        averages.get((market.position, market.metric)), script,
                        typical.get(market.id),
                    )
                    if card is not None:
                        recommendations.append(card)

    recommendations.sort(key=lambda r: (-r["score"], r["player"]["name"], r["market"]))
    return {
        "week": week,
        "max_softness_rank": max_rank,
        "weights": WEIGHTS,
        "line_weight": LINE_WEIGHT,
        "value_scale": VALUE_SCALE,
        "line_model": LINE_MODEL,
        "note": (
            "informational: matchup and usage evidence; when a sportsbook line is"
            " available the app adds a value component on-device"
        ),
        "recommendations": recommendations,
    }


def _card(
    game: dict,
    market: Market,
    offense: str,
    defense: str,
    cell: dict,
    player: dict,
    usage_pcts: Dict[str, Dict[str, float]],
    league_avg: Optional[float] = None,
    script: Optional[dict] = None,
    typical: Optional[float] = None,
) -> Optional[dict]:
    if not usage_module.available(player):
        return None

    # The share and depth chart that make this market's claim true: targets for
    # a receiving prop, carries for a rushing one.
    share_column = share_column_for(market)
    role = player["roles"][share_column]
    if role == "committee":
        return None

    produced = sum(player["per_game"].get(column, 0.0) for column in market.columns)
    base, how = projection_base(player, market, produced)
    # A touchdown role is judged on what his touches are worth too: an unlucky
    # goal-line back has not lost the job.
    gate = max(produced, base) if how == "expected_tds" else produced
    if gate < market.min_per_game:
        return None
    log = _game_log(player, market)
    lineup = lineup_factor(player, market, base)
    # Not on a card rebuilt around an injured teammate: its few games since
    # measure a new role, not a lucky stretch, and the backtest never saw one.
    prior = _prior(player, market, offense)
    regression = (
        None
        if player.get("basis")
        else regression_factor(
            base * (lineup or 1.0),
            player["lineup"]["effective_games"] if lineup else len(log),
            typical, market, prior,
        )
    )

    share = player["shares"][share_column]
    usage_pct = usage_pcts.get(market.position, {}).get(share_column, {}).get(
        _player_key(player), 0.0
    )
    # With a teammate out, the evidence is the games since (or an estimate).
    basis = player.get("basis")
    conf = confidence(cell["games"], basis["games"] if basis else player["games"])
    if basis and basis["kind"] == "estimated":
        conf = round(conf * ESTIMATE_CONFIDENCE, 4)
    total = score(cell["softness_pct"], usage_pct, conf)
    matchup = matchup_factor(cell["allowed_per_game"], league_avg, matchup_strength(market))
    vegas = script_factor(script, market)
    snaps = snap_factor(player, market)
    weather = game.get("weather")
    wind = weather_factor(weather, market)
    qb_change = player.get("qb_change")
    qb_factor = QB_CHANGE_FACTOR.get(market.id, 1.0) if qb_change else 1.0
    status = status_factor(player, market)
    projected = round(
        base * (lineup or 1.0) * (regression or 1.0) * matchup * vegas * (snaps or 1.0)
        * wind * qb_factor * status, 2
    )
    lineup_field = (
        {
            "factor": round(lineup, 3),
            "effective_games": player["lineup"]["effective_games"],
            "changes": player["lineup"]["changes"],
        }
        if lineup
        else None
    )
    signals = _market_signals(player, market)
    outlier = None if basis else outlier_game(log, produced, market)
    weather_field = (
        {"wind_mph": weather["wind_mph"], "temp_f": weather.get("temp_f"), "factor": round(wind, 3)}
        if weather and weather.get("wind_mph") is not None
        else None
    )
    script_field = (
        {
            "implied": round(script["implied"], 2),
            "usual": round(script["usual"], 2),
            "factor": round(vegas, 3),
        }
        if script and market.id in GAME_SCRIPT_EXPONENT
        else None
    )

    return {
        # Stable across rebuilds, so the app can link to one card and still
        # find it after the data refreshes.
        "id": card_id(game["id"], market.id, player),
        "game_id": game["id"],
        "week": game["week"],
        "kickoff": game["kickoff"],
        "market": market.id,
        "market_label": market.label,
        # The key this market occupies in dvp.json, so the app never has to
        # reconstruct it from a display label.
        "metric": market.metric,
        "position": market.position,
        "player": {
            "id": player["id"],
            "name": player["name"],
            "team": offense,
            "position": market.position,
            "role": role,
            "depth": player["depth"][share_column],
            "status": player["status"],
            "games": player["games"],
            "share": share,
            "share_of": share_column,
            "per_game": round(produced, 2),
            "unit": market.unit,
            **({"basis": _card_basis(basis, player, market, share_column)} if basis else {}),
            **({"snap_share": player["snap_share"]} if player.get("snap_share") else {}),
            **signals,
        },
        "defense": {
            "team": defense,
            "allowed_per_game": cell["allowed_per_game"],
            "softness_rank": cell["softness_rank"],
            "games": cell["games"],
            "blend_weight": cell["blend_weight"],
            "current": cell["current"],
            "prior": cell["prior"],
        },
        # His average before the matchup stretch, and what it was built from:
        # "average", "opportunity" (receiving yards), "recent" (carries) or
        # "expected_tds" (anytime TD).
        "projection_base": round(base, 2),
        "projection_basis": how,
        # His games weighted toward this week's lineup, where that moved the base.
        **({"lineup": lineup_field} if lineup_field else {}),
        # Pulled toward the market's typical base, where that is applied.
        **(
            {"regression": {
                "factor": round(regression, 3),
                "games": len(log),
                **(
                    {"typical": round(REGRESSION[market.id][1] * typical, 2)}
                    if market.id in REGRESSION and typical is not None
                    else {}
                ),
                **(
                    {"prior": {
                        "per_game": round(prior["base"], 2),
                        "games": prior["games"],
                        "season": prior["season"],
                    }}
                    if prior and prior["weight"] > 0
                    else {}
                ),
            }}
            if regression is not None
            else {}
        ),
        # The defense's stretch at this market's strength, then Vegas's.
        "matchup_factor": round(matchup, 3),
        **({"game_script": script_field} if script_field else {}),
        # His recent snap share against his season one, where it is applied.
        **({"snap_factor": round(snaps, 3)} if snaps is not None else {}),
        # The forecast at an outdoor stadium, and its toll on this market.
        **({"weather": weather_field} if weather_field else {}),
        # A fresh backup at quarterback, and his toll on this market (1 where
        # the fit showed none).
        **(
            {"qb_change": {
                "starter": qb_change["starter"],
                "usual": qb_change["usual"],
                "factor": qb_factor,
            }}
            if qb_change
            else {}
        ),
        # Listed questionable, and its toll on this market.
        **({"status_factor": status} if status != 1.0 else {}),
        # One game propping up his average; shown, not used.
        **({"outlier": outlier} if outlier else {}),
        "projection": projected,
        # This market's value in each game his per_game was averaged from, so
        # the app can count how often he cleared a line.
        "log": log,
        # Only the anytime-TD markets are priced as yes/no rather than a line.
        "td_prob": td_probability(projected) if market.odds_market == "player_anytime_td" else None,
        "score": total,
        "components": {
            "softness": cell["softness_pct"],
            "usage": usage_pct,
            "confidence": min(conf, 1.0),
        },
        "rationale": _rationale(
            market, defense, cell, player, produced, share, share_column
        ) + _base_sentence(market, produced, base, how, signals)
        + _lineup_sentence(lineup_field)
        + _regression_sentence(market, base, regression, typical, prior)
        + _outlier_sentence(market, outlier)
        + _snap_sentence(player.get("snap_share"))
        + _script_sentence(offense, script_field)
        + _weather_sentence(game, weather_field)
        + _qb_sentence(qb_change, qb_factor),
    }


def typical_bases(usage_payload: dict) -> Dict[str, float]:
    """Per market in REGRESSION: the mean base over every player in the league
    who qualifies for it (a real role and enough volume), whatever the
    matchup. The prior a projection regresses toward."""
    sums: Dict[str, List[float]] = {}
    for positions in usage_payload["teams"].values():
        for market_id in REGRESSION:
            market = MARKETS[market_id]
            for player in positions.get(market.position, []):
                share_column = share_column_for(market)
                if player["roles"][share_column] == "committee":
                    continue
                produced = sum(player["per_game"].get(c, 0.0) for c in market.columns)
                base, how = projection_base(player, market, produced)
                gate = max(produced, base) if how == "expected_tds" else produced
                if gate < market.min_per_game:
                    continue
                acc = sums.setdefault(market_id, [0.0, 0.0])
                acc[0] += base
                acc[1] += 1
    return {m: total / n for m, (total, n) in sums.items() if n}


def prior_base(player: dict, market: Market) -> Optional[float]:
    """His per-game number in this market over last season, None without one.
    Anytime TD leans toward his expected touchdowns as this season's base does.
    Never below zero: a quarterback's kneel-downs can leave his rushing yards
    negative, and no projection should be pulled toward that."""
    prior = player.get("prior")
    if not prior:
        return None
    per_game = prior["per_game"]
    produced = sum(per_game.get(column, 0.0) for column in market.columns)
    if market.odds_market == "player_anytime_td":
        columns = [c for c in EXPECTED_TD_COLUMNS.values() if c in per_game]
        if columns:
            w = TD_EXPECTED_WEIGHT_BY_MARKET.get(market.id, TD_EXPECTED_WEIGHT)
            return max(0.0, (1 - w) * produced + w * sum(per_game[c] for c in columns))
    return max(0.0, produced)


def _prior(player: dict, market: Market, team: str) -> Optional[dict]:
    """{base, games, season, weight}: his last season and the pseudo-games it
    is worth in this market's regression. None without one."""
    value = prior_base(player, market)
    if value is None:
        return None
    prior = player["prior"]
    weight = PRIOR_GAMES.get(market.id, 0.0) * min(prior["games"], PRIOR_FULL_GAMES) / PRIOR_FULL_GAMES
    if prior.get("team") and prior["team"] != team:
        weight *= TEAM_CHANGE_WEIGHT
    return {"base": value, "games": prior["games"], "season": prior.get("season"), "weight": weight}


def regression_factor(
    base: float,
    games: int,
    typical: Optional[float],
    market: Market,
    prior: Optional[dict] = None,
) -> Optional[float]:
    """base' / base, where base' blends his base with the market's typical one
    and, where it is fitted, his own last season. None where nothing applies.

        base' = (n x base + p x last season + g x fraction x typical) / (n + p + g)
    """
    scale = REGRESSION_SCALE.get(market.id)
    has_typical = market.id in REGRESSION and typical is not None
    p = prior["weight"] if prior else 0.0
    if base <= 0 or (scale is None and not has_typical and p <= 0):
        return None
    factor = scale if scale is not None else 1.0
    total, weight = games * base, float(games)
    if has_typical:
        pseudo, fraction = REGRESSION[market.id]
        total += pseudo * fraction * typical
        weight += pseudo
    if p > 0:
        total += p * prior["base"]
        weight += p
    if weight > games:
        factor *= total / weight / base
    return factor


def _regression_sentence(
    market: Market,
    base: float,
    factor: Optional[float],
    typical: Optional[float],
    prior: Optional[dict] = None,
) -> str:
    if factor is None or factor > REGRESSION_NOTE_FACTOR:
        return ""
    has_typical = market.id in REGRESSION and typical is not None
    own = prior if prior and prior["weight"] > 0 else None
    if own and has_typical:
        toward = (
            f"his {own['season']} ({_fmt(own['base'])}) and the typical"
            f" {_fmt(REGRESSION[market.id][1] * typical)} {market.noun} a game"
        )
    elif own:
        toward = f"his {own['season']} {_fmt(own['base'])} {market.noun} a game"
    elif has_typical:
        toward = f"{_fmt(REGRESSION[market.id][1] * typical)} {market.noun} a game"
    else:
        return ""
    return (
        f" Big averages tend to come back down: projection pulled"
        f" {round(100 * (1 - factor))}% toward {toward}."
    )


def lineup_factor(player: dict, market: Market, base: float) -> Optional[float]:
    """His base from games weighted by lineup over his plain base, None where
    no weighting applies or it moves the base under half a percent."""
    lineup = player.get("lineup")
    if not lineup or player.get("basis") or market.id in LINEUP_SKIP_MARKETS or base <= 0:
        return None
    view = {
        **player,
        "per_game": lineup["per_game"],
        "expected_per_game": lineup.get("expected_per_game", player.get("expected_per_game", {})),
        "recent_per_game": lineup.get("recent_per_game", player.get("recent_per_game", {})),
    }
    produced = sum(lineup["per_game"].get(column, 0.0) for column in market.columns)
    weighted, _ = projection_base(view, market, produced)
    factor = weighted / base
    return factor if abs(factor - 1) >= 0.005 else None


def _lineup_sentence(lineup: Optional[dict]) -> str:
    if not lineup or abs(lineup["factor"] - 1) < LINEUP_NOTE_GAP:
        return ""
    parts = [lineup_phrase(change) for change in lineup["changes"]]
    direction = "up" if lineup["factor"] > 1 else "down"
    return (
        f" Weighted toward games like this week's lineup ({'; '.join(parts)}):"
        f" projection {direction} {round(100 * abs(lineup['factor'] - 1))}%."
    )


def lineup_phrase(change: dict) -> str:
    """"3 games with Wentz at QB count 75%"; "4 games without Hall count 50%"."""
    games = f"{change['games']} game{'s' if change['games'] != 1 else ''}"
    weight = f"count {round(100 * change['weight'])}%"
    if change["role"] == "qb":
        return f"{games} with {_names(change['others'][:2])} at QB {weight}"
    joined = "without" if change["now"] == "in" else "with"
    return f"{games} {joined} {change['name']} {weight}"


def typical_spread(market: Market, center: float) -> float:
    """How far one game usually strays from `center`, from the chance model's
    own shape: yards_cv x center for yards, sqrt(dispersion x center) for
    counts."""
    if market.unit == "yds":
        return chance_module.yards_cv(LINE_MODEL, {"market": market.id, "metric": market.metric}) * center
    dispersion = LINE_MODEL.get("count_dispersion", {}).get(market.id, 1.0)
    return math.sqrt(dispersion * max(center, 0.0))


def outlier_game(log: List[float], average: float, market: Market) -> Optional[dict]:
    """{value, index, average, without} for one game that props up his
    average, None when no game does. Not for touchdown markets: a three-TD
    game is an ordinary count."""
    if market.unit == "TD" or len(log) < OUTLIER_MIN_GAMES:
        return None
    if average <= 0:
        return None
    index = max(range(len(log)), key=lambda i: log[i])
    value = log[index]
    rest = log[:index] + log[index + 1:]
    middle = statistics.median(rest)
    spread = typical_spread(market, middle)
    if value <= middle + OUTLIER_SPREADS * spread or value < max(rest) + OUTLIER_APART * spread:
        return None
    without = max((average * len(log) - value) / len(rest), 0.0)
    if (average - without) / average < OUTLIER_NOTE_GAP:
        return None
    return {
        "value": value,
        "index": index,
        "average": round(average, 2),
        "without": round(without, 2),
    }


def _outlier_sentence(market: Market, outlier: Optional[dict]) -> str:
    if not outlier:
        return ""
    word = UNIT_WORDS.get(market.unit, market.unit)
    return (
        f" His {_fmt(outlier['average'])} {market.noun} a game include one"
        f" {outlier['value']:g}-{word} game; without it, {_fmt(outlier['without'])}."
    )


def _fmt(value: float) -> str:
    if value < 1:
        return f"{value:.2f}"
    return f"{value:.1f}" if value < 10 else f"{value:.0f}"


def _qb_sentence(change: Optional[dict], factor: float) -> str:
    if not change:
        return ""
    lead = f" Backup {change['starter']} starts for {change['usual']}"
    if factor < 1:
        return f"{lead}: projection trimmed {round(100 * (1 - factor))}%."
    return f"{lead}."


def _game_log(player: dict, market: Market) -> List[float]:
    return [
        round(sum(values.get(column, 0.0) for column in market.columns), 1)
        for _, values in player.get("log", [])
    ]


def projection_base(player: dict, market: Market, produced: float) -> Tuple[float, str]:
    """His per-game number before the matchup stretch, and what it came from."""
    per_game = player["per_game"]
    if market.columns == ("receiving_yards",):
        expected = player.get("expected_per_game", {}).get("receiving_yards")
        if expected is not None:
            w = OPPORTUNITY_WEIGHT
            return (1 - w) * produced + w * expected, "opportunity"
    if market.odds_market == "player_anytime_td":
        expected = expected_tds(player)
        if expected is not None:
            w = TD_EXPECTED_WEIGHT_BY_MARKET.get(market.id, TD_EXPECTED_WEIGHT)
            return (1 - w) * produced + w * expected, "expected_tds"
    recent = player.get("recent_per_game", {}).get("carries")
    if recent is not None and market.position == "RB":
        if market.columns == ("carries",):
            return recent, "recent"
        if market.columns == ("rushing_yards",) and per_game.get("carries", 0) > 0:
            return recent * per_game.get("rushing_yards", 0.0) / per_game["carries"], "recent"
    return produced, "average"


def expected_tds(player: dict) -> Optional[float]:
    """Touchdowns per game his carries and targets were worth, if known."""
    per_game = player["per_game"]
    columns = [c for c in EXPECTED_TD_COLUMNS.values() if c in per_game]
    return sum(per_game[c] for c in columns) if columns else None


def _market_signals(player: dict, market: Market) -> dict:
    """This market's expected / recent figure, for the card and the app."""
    out = {}
    if market.odds_market == "player_anytime_td":
        expected = expected_tds(player)
        if expected is not None:
            out["expected_tds"] = round(expected, 2)
    expected = player.get("expected_per_game", {}).get("receiving_yards")
    if expected is not None and market.columns == ("receiving_yards",):
        out["expected_per_game"] = expected
    recent = player.get("recent_per_game", {}).get("carries")
    if recent is not None and market.position == "RB" and market.columns in (
        ("carries",), ("rushing_yards",)
    ):
        out["recent_carries"] = recent
        out["season_carries"] = player["per_game"].get("carries", 0.0)
    return out


def _base_sentence(market: Market, produced: float, base: float, how: str, signals: dict) -> str:
    if how == "expected_tds":
        expected = signals["expected_tds"]
        if abs(expected - produced) < 0.05:
            return ""
        return (
            f" Where his carries and targets happen is worth {expected:.2f} TDs a game"
            f" (he has scored {produced:.2f}); the projection leans toward that."
        )
    if how == "average" or produced <= 0 or abs(base / produced - 1) < BASE_NOTE_GAP:
        return ""
    if how == "opportunity":
        return (
            f" His targets and air yards are worth {signals['expected_per_game']:.1f}"
            f" {market.unit} a game; the projection leans toward that."
        )
    return (
        f" Recent carries: {signals['recent_carries']:.1f} a game"
        f" (season {signals['season_carries']:.1f}), so the projection uses those."
    )


def _snap_sentence(share: Optional[dict]) -> str:
    if not share or abs(share["recent"] - share["season"]) < SNAP_NOTE_GAP:
        return ""
    return (
        f" On the field for {round(share['recent'] * 100)}% of snaps lately"
        f" (season {round(share['season'] * 100)}%)."
    )


def _weather_sentence(game: dict, weather: Optional[dict]) -> str:
    if not weather or weather["factor"] > WEATHER_NOTE_FACTOR:
        return ""
    where = f" at {game['venue']}" if game.get("venue") else ""
    return (
        f" Forecast {weather['wind_mph']:.0f} mph wind{where}: projection trimmed"
        f" {round((1 - weather['factor']) * 100)}%."
    )


def _script_sentence(offense: str, script: Optional[dict]) -> str:
    if not script or abs(script["factor"] - 1) < SCRIPT_NOTE_GAP:
        return ""
    side = "above" if script["implied"] > script["usual"] else "below"
    return (
        f" Vegas expects {registry.get(offense).location} to score"
        f" {script['implied']:.1f}, {side} their usual {script['usual']:.1f}."
    )


def lines_needed(schedule_payload: dict, picks: dict) -> dict:
    """Which odds markets each of this week's games has cards in, so the
    Worker fetches only those. `[]` means the game has none."""
    week = picks.get("week")
    wanted: Dict[str, set] = {}
    for card in picks["recommendations"]:
        wanted.setdefault(card["game_id"], set()).add(MARKETS[card["market"]].odds_market)
    return {
        "week": week,
        "games": [
            {
                "id": game["id"],
                "home": game["home"],
                "away": game["away"],
                "kickoff": game["kickoff"],
                "markets": sorted(wanted.get(game["id"], ())),
            }
            for game in schedule_payload["games"]
            if week is not None and game["week"] == week
        ],
    }


SHARE_NOUN = {
    "targets": "target share",
    "carries": "carry share",
    "attempts": "of the team's pass attempts",
}


def _card_basis(basis: dict, player: dict, market: Market, share_column: str) -> dict:
    """The usage basis, plus this market's season figures to compare against."""
    season_per_game = player.get("season_per_game", player["per_game"])
    return {
        **basis,
        "season_per_game": round(
            sum(season_per_game.get(column, 0.0) for column in market.columns), 2
        ),
        "season_share": player.get("season_shares", player["shares"]).get(share_column, 0.0),
    }


def _names(names: List[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _basis_sentence(market: Market, player: dict, produced: float, share_column: str) -> str:
    card_basis = _card_basis(player["basis"], player, market, share_column)
    who = _names(card_basis["without"])
    season = card_basis["season_per_game"]
    if card_basis["kind"] == "without":
        games = card_basis["games"]
        return (
            f" With {who} out: {produced:g} {market.unit} per game over his {games}"
            f" game{'s' if games != 1 else ''} since week {card_basis['since_week']}"
            f" (season {season:g})."
        )
    before = round(card_basis["season_share"] * 100)
    after = round(player["shares"][share_column] * 100)
    noun = SHARE_NOUN[share_column]
    return (
        f" With {who} out, his {noun} is estimated up from {before}% to {after}%"
        f" (season {season:g} {market.unit} per game)."
    )


def _rationale(
    market: Market,
    defense: str,
    cell: dict,
    player: dict,
    produced: float,
    share: float,
    share_column: str,
) -> str:
    defense_name = registry.get(defense).location
    ordinal = _ordinal(33 - cell["softness_rank"])
    share_text = (
        f", {round(share * 100)}% {SHARE_NOUN[share_column]}" if share else ""
    )
    sentence = (
        f"{defense_name} allows {cell['allowed_per_game']:g} {market.noun} per game "
        f"to {market.position}s ({ordinal} of 32). "
        f"{player['name']}: {produced:g} {market.unit} per game{share_text}."
    )
    if cell["blend_weight"] < 0.6 and cell["prior"] is not None:
        sentence += (
            f" Based on {cell['games']} game{'s' if cell['games'] != 1 else ''} this"
            " season, blended with last season."
        )
    if player.get("basis"):
        sentence += _basis_sentence(market, player, produced, share_column)
    if player["status"] in usage_module.WARN_STATUSES:
        trim = status_factor(player, market)
        sentence += f" Listed {player['status'].lower()}" + (
            f": projection trimmed {round(100 * (1 - trim))}%." if trim < 1 else "."
        )
    return sentence


def _ordinal(number: int) -> str:
    if 10 <= number % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _player_key(player: dict) -> str:
    return player["id"] or f"{player['team']}:{player['name']}"


def card_id(game_id: str, market_id: str, player: dict) -> str:
    """game~market~player, using a separator that survives a URL path."""
    who = player.get("id") or player.get("name", "").replace(" ", "-")
    return f"{game_id}~{market_id}~{who}"


def _usage_percentiles(usage_payload: dict) -> Dict[str, Dict[str, Dict[str, float]]]:
    """Where each player's share sits among everyone at his position.

    Keyed by position and then by share column, because a back's standing among
    receiving backs is a different number from his standing among ball carriers.
    """
    buckets: Dict[str, Dict[str, List[tuple]]] = {}
    for positions in usage_payload["teams"].values():
        for position, players in positions.items():
            for player in players:
                for share_column, share in player["shares"].items():
                    buckets.setdefault(position, {}).setdefault(share_column, []).append(
                        (_player_key(player), share)
                    )

    out: Dict[str, Dict[str, Dict[str, float]]] = {}
    for position, by_column in buckets.items():
        for share_column, entries in by_column.items():
            entries.sort(key=lambda kv: kv[1])
            total = len(entries)
            for index, (key, _share) in enumerate(entries):
                out.setdefault(position, {}).setdefault(share_column, {})[key] = (
                    round(index / (total - 1), 4) if total > 1 else 1.0
                )
    return out
