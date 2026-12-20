"""Who actually gets the ball, per team and position.

Only the current season is used here, deliberately. A defense's identity
carries over year to year, which is why defense-vs-position blends with the
prior season — but a player's does not: he may have changed teams, lost a job,
or inherited one. Blending last year's target share into this year's depth
chart would recommend the wrong man. The cost is that week 1 usage is thin,
which the confidence score accounts for instead.

When a teammate who carries real weight is out, the season line is the wrong
picture of the men left behind, so it is replaced (see `_inherit`):

1. Depth is ranked among available players only, so the backup moves up.
2. If the team has already played at least two games without him, everyone's
   shares and per-game numbers come from those games: real evidence of the
   bigger role (`basis.kind == "without"`).
3. If he is out for the first time, his share is handed out in proportion to
   the shares that are left, and the stats tied to it scale with it, capped at
   double (`basis.kind == "estimated"`). The recommender trusts that less.

The season numbers are kept beside the adjusted ones so the app can show both.

Two more signals feed the recommender's projection, each kept only because a
walk-forward backtest of the 2026 season (weeks 5-13, each week predicted
from the ones before it) said it helps:

- `expected_per_game.receiving_yards`: what his targets and air yards are
  usually worth, from a per-position least-squares fit over this season
  (`expected_yards`). Blended with his average it cut the error for WRs
  30.1 -> 29.5, TEs 20.4 -> 20.0 and RBs 16.8 -> 16.6 yards: opportunity is
  steadier than what a receiver happened to do with it.
- `recent_per_game.carries`, backs only: carries weighted toward his latest
  games (half-life RECENT_HALF_LIFE). Recency helped carry volume (error
  4.90 -> 4.77) but hurt receptions, targets and receiving yards, where a hot
  stretch is mostly noise, so it is not applied anywhere else.

- `per_game.rush_td_exp` / `rec_td_exp` (RB/WR/TE): touchdowns his carries
  and targets were worth, from ffopportunity's expected-points model, which
  knows where on the field each one happened. The recommender leans anytime-TD
  projections toward these (props.py). A game the file does not cover yet uses
  the touchdowns he actually scored, so a lagging file never drags him to zero.

- `qb_change` ({starter, usual, starts}) on every non-QB entry of a team whose
  expected starter is a fresh backup: not the man who has thrown the most
  this season, with fewer than MIN_QB_STARTS starts. The recommender trims
  the markets where that showed (props.py QB_CHANGE_FACTOR).

- `prior` ({games, per_game, team}): his line over last season, any team. The
  one place last season enters: as part of the recommender's regression
  prior (props.py), never as a share or a role.

- `lineup` ({weights, effective_games, per_game, changes, ...}): his games
  weighted by how closely each one's lineup matches this week's. A game with
  a different main passer than this week's starter counts LINEUP_QB_WEIGHT;
  for backs, a game where a key backfield teammate's status (played or not)
  differs from now counts LINEUP_TEAMMATE_WEIGHT, scaled by that teammate's
  share. Fitted on 2025 (each week from the weeks before) and checked on
  2026: backs' carries error fell 1.0-1.2% and 3% on the cards it touched.
  The quarterback term did not help by itself (receivers' error rose up to
  0.2% on 2026) and is kept, mild, by choice. Not for
  quarterbacks, a fresh backup's first starts (qb_change trims those
  instead) or cards rebuilt around an injured teammate (`basis`).

- `snap_share` ({season, recent}): the share of his team's offensive snaps he
  was on the field for, over the season and weighted toward his latest games
  (half-life SNAP_HALF_LIFE). Snap share moves before targets and carries do,
  so a rising one is an early sign of a bigger role. From nflverse's snap
  counts, joined through the rosters' Pro Football Reference ids. Weeks the
  file does not cover are simply missing, not zero.

Each entry also carries a `log`: the per-game rows its `per_game` was averaged
from (the window's games, scaled the same way for an estimate). The
recommender turns it into a card's game log, which the app uses to see how
often he has cleared a sportsbook line. It is stripped from usage.json
(`public`), which has no use for it.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .. import teams as registry
from ..markets import (
    AIR_YARDS,
    AIR_YARDS_POSITIONS,
    EXPECTED_TD_COLUMNS,
    EXPECTED_TD_POSITIONS,
    MARKETS,
    POSITIONS,
    SCALES_WITH,
    SHARE_COLUMNS,
)
from ..sources import nflverse

#: Share of a team's position-group volume required to be more than a bit part.
#: Also the bar for an injured teammate to count as leaving work behind.
SECONDARY_SHARE = 0.15

#: Games without an injured teammate needed before they are trusted over an
#: estimate.
MIN_WITHOUT_GAMES = 2

#: The most an estimate may multiply a player's share and stats.
MAX_BOOST = 2.0

#: Positions whose share is never redistributed by estimate. A backup QB's
#: numbers are mop-up snaps; scaling them says nothing about him starting.
NO_ESTIMATE_POSITIONS = {"QB"}

OUT_STATUSES = {"Out", "Doubtful"}
# The one nflverse roster status that means he can play. Everything else --
# RES (injured reserve, PUP, suspension), DEV (practice squad), CUT, RET,
# TRD -- reads as Out.
ROSTER_ACTIVE = "ACT"
WARN_STATUSES = {"Questionable"}

#: Games over which a game's weight halves in `recent_per_game`.
RECENT_HALF_LIFE = 4.0

#: Player-games a position needs before its expected-yards fit is trusted.
MIN_FIT_ROWS = 100

#: Games over which a game's weight halves in `snap_share.recent`.
SNAP_HALF_LIFE = 2.0

#: Games of snap counts a player needs before his snap share is published.
MIN_SNAP_GAMES = 3

#: Starts (games as his team's main passer) below which the quarterback
#: taking over is a fresh backup, whose pass catchers the recommender trims.
MIN_QB_STARTS = 2

#: Attempts a quarterback needs in a game to count as its main passer.
MAIN_PASSER_ATTEMPTS = 10

#: Lineup weighting (see the module docstring). A game whose main passer is
#: not this week's starter counts this much...
LINEUP_QB_WEIGHT = 0.75
#: ...and, per position, a game where a key teammate of the same position
#: played when he is out now (or the reverse) counts this much, raised to his
#: share / LINEUP_SHARE_SCALE, so a bigger teammate matters more.
LINEUP_TEAMMATE_WEIGHT = {"RB": 0.5}
LINEUP_SHARE_SCALE = 0.20
#: A teammate is key with this share of his team's targets or carries...
LINEUP_KEY_SHARE = 0.10
#: ...and played a game when he has a row for it and, where snap counts cover
#: it, was on the field for at least this share of snaps.
LINEUP_PLAYED_SNAPS = 0.25
#: Positions whose games are weighted.
LINEUP_POSITIONS = ("RB", "WR", "TE")


def _metric_columns() -> Dict[str, set]:
    """position -> every column any market for that position needs."""
    needed: Dict[str, set] = {}
    for market in MARKETS.values():
        needed.setdefault(market.position, set()).update(market.columns)
    for position in POSITIONS:
        needed.setdefault(position, set()).update(SHARE_COLUMNS[position])
    for position in AIR_YARDS_POSITIONS:
        needed[position].add(AIR_YARDS)
    for position in EXPECTED_TD_POSITIONS:
        needed[position].update(EXPECTED_TD_COLUMNS)
        needed[position].update(EXPECTED_TD_COLUMNS.values())
    return needed


def build(
    rows: List[dict],
    injuries: Optional[List[dict]] = None,
    season: Optional[int] = None,
    week: Optional[int] = None,
    rosters: Optional[List[dict]] = None,
    expected: Optional[Dict[tuple, tuple]] = None,
    snaps: Optional[List[dict]] = None,
    prior_rows: Optional[List[dict]] = None,
    prior_expected: Optional[Dict[tuple, tuple]] = None,
) -> dict:
    """`expected`: (player_id, week) -> (rush_td_exp, rec_td_exp), from
    nflverse.fetch_expected_points. `prior_rows` / `prior_expected`: the same
    for last season, used only for each player's `prior` line."""
    needed = _metric_columns()
    expected = expected or {}
    players: Dict[str, dict] = {}
    team_volume: Dict[str, Dict[str, float]] = {}
    # team -> "position:share_column" -> week -> volume, for windowed shares.
    team_week_volume: Dict[str, Dict[str, Dict[int, float]]] = {}
    team_weeks: Dict[str, set] = {}
    # team -> "targets"/"carries" -> total, over every position, for the
    # team-wide shares that decide who is a key teammate.
    team_touches: Dict[str, Dict[str, float]] = {}

    for row in rows:
        if row.get("season_type") != "REG":
            continue
        position = row.get("position") or ""
        if position not in POSITIONS:
            continue
        team_code = (row.get("team") or "").strip()
        if not team_code:
            continue
        team = registry.from_nflverse(team_code)

        key = row.get("player_id") or f"{team}:{row.get('player_display_name')}"
        player = players.setdefault(
            key,
            {
                "id": row.get("player_id") or None,
                "name": row.get("player_display_name") or row.get("player_name"),
                "team": team,
                "position": position,
                "games": 0,
                "totals": {column: 0.0 for column in needed[position]},
                "weeks": [],
                "touches": {},
            },
        )
        # A midseason trade: file him with his current team.
        player["team"] = team
        player["games"] += 1
        values = {column: nflverse.num(row.get(column, "")) for column in needed[position]}
        week_number = nflverse.as_int(row.get("week"))
        if position in EXPECTED_TD_POSITIONS:
            _expected_tds(values, expected.get((row.get("player_id"), week_number)))
        for column, value in values.items():
            player["totals"][column] += value
        if week_number is not None:
            player["weeks"].append((week_number, team, values))
            team_weeks.setdefault(team, set()).add(week_number)

        for column in ("targets", "carries"):
            amount = nflverse.num(row.get(column, ""))
            touches = team_touches.setdefault(team, {})
            touches[column] = touches.get(column, 0.0) + amount
            mine = player["touches"].setdefault(team, {})
            mine[column] = mine.get(column, 0.0) + amount

        volume = team_volume.setdefault(team, {})
        for share_column in SHARE_COLUMNS[position]:
            volume_key = f"{position}:{share_column}"
            amount = nflverse.num(row.get(share_column, ""))
            volume[volume_key] = volume.get(volume_key, 0.0) + amount
            if week_number is not None:
                by_week = team_week_volume.setdefault(team, {}).setdefault(volume_key, {})
                by_week[week_number] = by_week.get(week_number, 0.0) + amount

    priors = _prior_lines(prior_rows or [], prior_expected or {}, needed)
    if season is not None:
        for line in priors.values():
            line["season"] = season - 1
    status = _injury_index(injuries or [], week)
    roster = _Roster(rosters or [], week)
    snap_index = SnapIndex(snaps or [], rosters or [])

    out: Dict[str, Dict[str, list]] = {}
    weekly: Dict[int, list] = {}
    team_share: Dict[int, float] = {}
    for player in players.values():
        if not player["games"]:
            continue
        position = player["position"]
        shares = {}
        for share_column in SHARE_COLUMNS[position]:
            team_total = team_volume.get(player["team"], {}).get(
                f"{position}:{share_column}", 0.0
            )
            # Only his games for this team: after a trade, his old team's
            # targets are not a share of his new team's (that read 128%).
            mine = sum(
                values.get(share_column, 0.0)
                for _, team, values in player["weeks"]
                if team == player["team"]
            )
            shares[share_column] = round(mine / team_total, 4) if team_total else 0.0
        entry = {
            "id": player["id"],
            "name": player["name"],
            "team": player["team"],
            "position": position,
            "games": player["games"],
            "shares": shares,
            "per_game": {
                column: round(total / player["games"], 2)
                for column, total in sorted(player["totals"].items())
            },
            "status": _status(player, status, roster),
            "log": _log(player["weeks"]),
        }
        share = snap_share(snap_index.series(player))
        if share:
            entry["snap_share"] = share
        prior = priors.get(player["id"] or "")
        if prior:
            entry["prior"] = prior
        out.setdefault(player["team"], {}).setdefault(position, []).append(entry)
        weekly[id(entry)] = player["weeks"]
        touches = player["touches"].get(player["team"], {})
        totals = team_touches.get(player["team"], {})
        team_share[id(entry)] = max(
            (touches.get(c, 0.0) / totals[c] for c in ("targets", "carries") if totals.get(c)),
            default=0.0,
        )

    for team, positions in out.items():
        change = _qb_change(positions.get("QB", []), weekly)
        if change:
            for position, entries in positions.items():
                if position != "QB":
                    for entry in entries:
                        entry["qb_change"] = change

    for team, positions in out.items():
        for position, entries in positions.items():
            _inherit(
                entries, position, team, weekly,
                sorted(team_weeks.get(team, ())), team_week_volume.get(team, {}),
            )

    fits = fit_expected_yards(rows)
    for positions in out.values():
        for position, entries in positions.items():
            for entry in entries:
                _signals(entry, fits.get(position))

    for team, positions in out.items():
        quarterbacks = positions.get("QB", [])
        passers = _main_passers(quarterbacks, weekly, team)
        starter = _expected_starter(quarterbacks)
        for position in LINEUP_POSITIONS:
            for entry in positions.get(position, []):
                lineup = _lineup(
                    entry, positions.get(position, []), passers, starter,
                    weekly, team_share, snap_index, fits.get(position),
                )
                if lineup:
                    entry["lineup"] = lineup

    # Depth and role are per share column: a back can be RB2 in carries and
    # RB1 in targets, and each market asks about a different one of those.
    # Players who are out sort last, so the man taking his snaps moves up.
    for positions in out.values():
        for position, entries in positions.items():
            for share_column in SHARE_COLUMNS[position]:
                ranked = sorted(
                    entries,
                    key=lambda p: (
                        not available(p), -p["shares"][share_column], -p["games"], p["name"]
                    ),
                )
                for index, entry in enumerate(ranked):
                    entry.setdefault("depth", {})[share_column] = index + 1
                    entry.setdefault("roles", {})[share_column] = _role(
                        index, entry["shares"][share_column]
                    )
            entries.sort(
                key=lambda p: (not available(p), -max(p["shares"].values()), p["name"])
            )

    return {
        "season": season,
        "week": week,
        "expected_yards": fits,
        "teams": {team: out[team] for team in sorted(out)},
    }


def fit_expected_yards(rows: List[dict]) -> Dict[str, dict]:
    """Per position: receiving_yards ~ b * targets + c * air_yards, by least
    squares through the origin, over this season's regular-season games with a
    target. No intercept: no targets, no yards."""
    sums: Dict[str, List[float]] = {}
    for row in rows:
        position = row.get("position") or ""
        if row.get("season_type") != "REG" or position not in AIR_YARDS_POSITIONS:
            continue
        t = nflverse.num(row.get("targets", ""))
        if t <= 0:
            continue
        a = nflverse.num(row.get(AIR_YARDS, ""))
        y = nflverse.num(row.get("receiving_yards", ""))
        acc = sums.setdefault(position, [0.0] * 6)  # tt, aa, ta, ty, ay, n
        acc[0] += t * t
        acc[1] += a * a
        acc[2] += t * a
        acc[3] += t * y
        acc[4] += a * y
        acc[5] += 1
    fits: Dict[str, dict] = {}
    for position, (tt, aa, ta, ty, ay, n) in sorted(sums.items()):
        det = tt * aa - ta * ta
        if n < MIN_FIT_ROWS or det <= 0:
            continue
        fits[position] = {
            "targets": round((ty * aa - ay * ta) / det, 4),
            "air_yards": round((ay * tt - ty * ta) / det, 4),
            "rows": int(n),
        }
    return fits


class SnapIndex:
    """Offensive snap share per (gsis id, week), from nflverse snap counts.

    Snap counts carry Pro Football Reference ids; the weekly rosters map those
    to the gsis ids everything else uses. A player the rosters do not map is
    matched by team and name instead.
    """

    def __init__(self, snaps: List[dict], rosters: List[dict]):
        gsis_by_pfr = {
            row["pfr_id"]: row["gsis_id"]
            for row in rosters
            if row.get("pfr_id") and row.get("gsis_id")
        }
        self.by_id: Dict[tuple, float] = {}
        self.by_name: Dict[tuple, float] = {}
        for row in snaps:
            if (row.get("game_type") or "REG") != "REG":
                continue
            week = nflverse.as_int(row.get("week"))
            pct = nflverse.as_float(row.get("offense_pct"))
            if week is None or pct is None:
                continue
            gsis = gsis_by_pfr.get(row.get("pfr_player_id") or "")
            if gsis:
                self.by_id[(gsis, week)] = pct
            team = _team(row.get("team"))
            if team:
                self.by_name[(_status_key(team, row.get("player")), week)] = pct

    def pct(self, player_id: Optional[str], name: str, team: str, week: int) -> Optional[float]:
        """His snap share in one game, None where the file does not cover it."""
        pct = self.by_id.get((player_id, week)) if player_id else None
        if pct is None:
            pct = self.by_name.get((_status_key(team, name), week))
        return pct

    def series(self, player: dict) -> List[float]:
        """His snap share in each of his games the file covers, in week order."""
        out = []
        for week, team, _ in sorted(player["weeks"], key=lambda r: r[0]):
            pct = self.by_id.get((player["id"], week)) if player["id"] else None
            if pct is None:
                pct = self.by_name.get((_status_key(team, player["name"]), week))
            if pct is not None:
                out.append(pct)
        return out


def snap_share(series: List[float], half_life: Optional[float] = None) -> Optional[dict]:
    if len(series) < MIN_SNAP_GAMES:
        return None
    return {
        "season": round(sum(series) / len(series), 3),
        "recent": round(recent_average(series, half_life or SNAP_HALF_LIFE), 3),
        "games": len(series),
    }


def _prior_lines(
    rows: List[dict], expected: Dict[tuple, tuple], needed: Dict[str, set]
) -> Dict[str, dict]:
    """player_id -> {games, per_game, team} over last season's regular season,
    whatever team he played for (`team` is his last). Only the recommender's
    regression prior reads it; shares and roles never do."""
    acc: Dict[str, dict] = {}
    for row in sorted(rows, key=lambda r: nflverse.as_int(r.get("week")) or 0):
        position = row.get("position") or ""
        player_id = row.get("player_id")
        if row.get("season_type") != "REG" or position not in POSITIONS or not player_id:
            continue
        values = {column: nflverse.num(row.get(column, "")) for column in needed[position]}
        if position in EXPECTED_TD_POSITIONS:
            week = nflverse.as_int(row.get("week"))
            _expected_tds(values, expected.get((player_id, week)))
        line = acc.setdefault(player_id, {"games": 0, "totals": {}, "team": None})
        line["games"] += 1
        team = _team(row.get("team"))
        if team:
            line["team"] = team
        for column, value in values.items():
            line["totals"][column] = line["totals"].get(column, 0.0) + value
    return {
        player_id: {
            "games": line["games"],
            "per_game": {c: round(t / line["games"], 2) for c, t in sorted(line["totals"].items())},
            "team": line["team"],
        }
        for player_id, line in acc.items()
    }


def _expected_tds(values: Dict[str, float], ep: Optional[tuple]) -> None:
    """Fill the expected-TD columns: ffopportunity's numbers when it has this
    game, else the touchdowns he scored."""
    for (actual, column), value in zip(EXPECTED_TD_COLUMNS.items(), ep or (None, None)):
        values[column] = value if value is not None else values.get(actual, 0.0)


def recent_average(values: List[float], half_life: float = RECENT_HALF_LIFE) -> float:
    """Mean with the latest game weighted 1, the one before 0.5^(1/half_life)..."""
    n = len(values)
    weights = [0.5 ** ((n - 1 - i) / half_life) for i in range(n)]
    return sum(w * v for w, v in zip(weights, values)) / sum(weights)


def _signals(entry: dict, fit: Optional[dict]) -> None:
    """expected_per_game from the fit, and recent carries for backs."""
    per_game = entry["per_game"]
    if fit and "targets" in per_game:
        expected = (
            fit["targets"] * per_game["targets"]
            + fit["air_yards"] * per_game.get(AIR_YARDS, 0.0)
        )
        entry["expected_per_game"] = {"receiving_yards": round(max(expected, 0.0), 2)}
    if entry["position"] == "RB":
        carries = [values.get("carries", 0.0) for _, values in entry.get("log", [])]
        if carries:
            entry["recent_per_game"] = {"carries": round(recent_average(carries), 2)}


def public(payload: dict) -> dict:
    """The payload as published: without the game logs, which only the
    recommender reads."""
    return {
        **payload,
        "teams": {
            team: {
                position: [
                    {k: v for k, v in entry.items() if k not in ("log", "prior", "lineup")}
                    for entry in entries
                ]
                for position, entries in positions.items()
            }
            for team, positions in payload["teams"].items()
        },
    }


def _log(rows) -> List[list]:
    """[[week, {column: value}]] in week order."""
    return [[week, dict(values)] for week, _, values in sorted(rows, key=lambda r: r[0])]


def _inherit(
    entries: List[dict],
    position: str,
    team: str,
    weekly: Dict[int, list],
    team_weeks: List[int],
    week_volume: Dict[str, Dict[int, float]],
) -> None:
    """Rewrite the available players' shares and per-game numbers when a
    teammate who carried real weight is out. See the module docstring."""
    absent = [
        e for e in entries
        if not available(e) and max(e["shares"].values(), default=0.0) >= SECONDARY_SHARE
    ]
    if not absent:
        return

    def last_played(entry: dict) -> int:
        weeks = [w for w, t, _ in weekly[id(entry)] if t == team]
        return max(weeks) if weeks else 0

    # The latest point after which the team has played enough games: every
    # absentee gone by then is covered by real games without him.
    cutoff: Optional[int] = None
    for candidate in sorted({last_played(e) for e in absent}, reverse=True):
        if sum(1 for w in team_weeks if w > candidate) >= MIN_WITHOUT_GAMES:
            cutoff = candidate
            break
    old = [e for e in absent if cutoff is not None and last_played(e) <= cutoff]
    fresh = [e for e in absent if e not in old]
    if position in NO_ESTIMATE_POSITIONS:
        fresh = []
    if not old and not fresh:
        return
    window = [w for w in team_weeks if cutoff is not None and w > cutoff] if old else None

    def window_rows(entry: dict) -> list:
        if window is None:
            return list(weekly[id(entry)])
        return [r for r in weekly[id(entry)] if r[1] == team and r[0] in window]

    def window_line(entry: dict):
        """(games, shares, per_game) over the window; the season line if none."""
        if window is None:
            return entry["games"], dict(entry["shares"]), dict(entry["per_game"])
        rows = [v for _, _, v in window_rows(entry)]
        if not rows:
            return 0, None, None
        totals: Dict[str, float] = {}
        for values in rows:
            for column, value in values.items():
                totals[column] = totals.get(column, 0.0) + value
        shares = {}
        for share_column in entry["shares"]:
            volume = sum(
                week_volume.get(f"{position}:{share_column}", {}).get(w, 0.0) for w in window
            )
            shares[share_column] = totals.get(share_column, 0.0) / volume if volume else 0.0
        per_game = {column: total / len(rows) for column, total in totals.items()}
        return len(rows), shares, per_game

    # What the fresh absentees leave behind, per share column, measured over
    # the same games as everyone else.
    vacated: Dict[str, float] = {}
    for entry in fresh:
        _, shares, _ = window_line(entry)
        for share_column, share in (shares or {}).items():
            vacated[share_column] = vacated.get(share_column, 0.0) + share
    boost = {
        column: min(1.0 / (1.0 - v), MAX_BOOST) if v < 1.0 else MAX_BOOST
        for column, v in vacated.items()
        if v > 0
    }
    if not old and not boost:
        return

    names = sorted(e["name"] for e in old + fresh)
    for entry in entries:
        if not available(entry):
            continue
        games, shares, per_game = window_line(entry)
        if not games:
            continue  # no games in the window (hurt himself?): keep his season
        log = _log(window_rows(entry))
        for share_column, factor in boost.items():
            if share_column not in shares:
                continue
            shares[share_column] = min(shares[share_column] * factor, 1.0)
            for column in SCALES_WITH.get(share_column, ()):
                if column in per_game:
                    per_game[column] *= factor
                for _, values in log:
                    if column in values:
                        values[column] *= factor
        entry["season_shares"] = entry["shares"]
        entry["season_per_game"] = entry["per_game"]
        entry["shares"] = {k: round(v, 4) for k, v in shares.items()}
        entry["per_game"] = {k: round(v, 2) for k, v in sorted(per_game.items())}
        entry["log"] = log
        entry["basis"] = {
            "kind": "estimated" if boost else "without",
            "without": names,
            "since_week": window[0] if window else None,
            "games": games,
        }


def _qb_change(quarterbacks: List[dict], weekly: Dict[int, list]) -> Optional[dict]:
    """{starter, usual, starts} when the quarterback expected to start is not
    the one who has thrown the most this season and has started fewer than
    MIN_QB_STARTS of the team's games: a fresh backup. Otherwise None.

    A backup who has already started a few games gets nothing: across
    2019-2024 his receivers' numbers held up (catches 0.97, yards 1.00 of
    their usual), and rebuilding their averages from only his games made
    every market worse -- five or six games are noisier than a season."""
    if not quarterbacks:
        return None
    usual = max(quarterbacks, key=_passer_rank)
    starter = _expected_starter(quarterbacks)
    if starter is None or starter is usual:
        return None
    by_week = _main_passers(quarterbacks, weekly, usual["team"])
    starts = sum(1 for entry in by_week.values() if entry is starter)
    usual_starts = sum(1 for entry in by_week.values() if entry is usual)
    if starts >= MIN_QB_STARTS or usual_starts < MIN_QB_STARTS:
        return None
    return {"starter": starter["name"], "usual": usual["name"], "starts": starts}


def _passer_rank(entry: dict) -> tuple:
    return (entry["shares"].get("attempts", 0.0), entry["games"], entry["name"])


def _expected_starter(quarterbacks: List[dict]) -> Optional[dict]:
    """The available quarterback who has thrown the most, None if none is."""
    able = [e for e in quarterbacks if available(e)]
    return max(able, key=_passer_rank) if able else None


def _main_passers(quarterbacks: List[dict], weekly: Dict[int, list], team: str) -> Dict[int, dict]:
    """week -> the quarterback who threw the most for `team` that week, with
    at least MAIN_PASSER_ATTEMPTS attempts. Weeks with none are absent."""
    by_week: Dict[int, tuple] = {}
    for entry in quarterbacks:
        for week, played_for, values in weekly.get(id(entry), []):
            thrown = values.get("attempts", 0.0)
            if played_for == team and thrown >= MAIN_PASSER_ATTEMPTS:
                if week not in by_week or thrown > by_week[week][0]:
                    by_week[week] = (thrown, entry)
    return {week: entry for week, (_, entry) in by_week.items()}


def _played(entry: dict, week: int, team: str, weekly: Dict[int, list], snaps: "SnapIndex") -> bool:
    """He has a row for `team` that week and, where snap counts cover it, was
    on the field for at least LINEUP_PLAYED_SNAPS of the snaps."""
    if not any(w == week and t == team for w, t, _ in weekly.get(id(entry), [])):
        return False
    pct = snaps.pct(entry["id"], entry["name"], team, week)
    return pct is None or pct >= LINEUP_PLAYED_SNAPS


def _lineup(
    entry: dict,
    group: List[dict],
    passers: Dict[int, dict],
    starter: Optional[dict],
    weekly: Dict[int, list],
    team_share: Dict[int, float],
    snaps: "SnapIndex",
    fit: Optional[dict],
) -> Optional[dict]:
    """His games weighted by how closely each lineup matches this week's; see
    the module docstring. None when every game counts the same."""
    if entry.get("basis") or not entry.get("log"):
        return None
    team = entry["team"]
    weeks = [week for week, _ in entry["log"]]
    weights = [1.0] * len(weeks)
    changes: List[dict] = []

    if starter is not None and not entry.get("qb_change") and LINEUP_QB_WEIGHT < 1:
        others: Dict[str, int] = {}
        for i, week in enumerate(weeks):
            passer = passers.get(week)
            if passer is not None and passer is not starter:
                weights[i] *= LINEUP_QB_WEIGHT
                others[passer["name"]] = others.get(passer["name"], 0) + 1
        if others:
            changes.append({
                "role": "qb",
                "name": starter["name"],
                "others": sorted(others, key=lambda n: (-others[n], n)),
                "games": sum(others.values()),
                "weight": LINEUP_QB_WEIGHT,
            })

    base_weight = LINEUP_TEAMMATE_WEIGHT.get(entry["position"])
    if base_weight is not None and base_weight < 1:
        for mate in group:
            share = team_share.get(id(mate), 0.0)
            if mate is entry or share < LINEUP_KEY_SHARE:
                continue
            now = available(mate)
            weight = base_weight ** (share / LINEUP_SHARE_SCALE)
            missed = [i for i, week in enumerate(weeks) if _played(mate, week, team, weekly, snaps) != now]
            for i in missed:
                weights[i] *= weight
            if missed:
                changes.append({
                    "role": "teammate",
                    "name": mate["name"],
                    "now": "in" if now else "out",
                    "games": len(missed),
                    "weight": round(weight, 2),
                })

    if max(weights) - min(weights) < 1e-9:
        return None
    total = sum(weights)
    columns = sorted({c for _, values in entry["log"] for c in values})
    per_game = {
        c: round(sum(w * values.get(c, 0.0) for w, (_, values) in zip(weights, entry["log"])) / total, 2)
        for c in columns
    }
    lineup = {
        "weights": [round(w, 4) for w in weights],
        "effective_games": round(total ** 2 / sum(w * w for w in weights), 2),
        "per_game": per_game,
        "changes": changes,
    }
    if fit and "targets" in per_game:
        expected = fit["targets"] * per_game["targets"] + fit["air_yards"] * per_game.get(AIR_YARDS, 0.0)
        lineup["expected_per_game"] = {"receiving_yards": round(max(expected, 0.0), 2)}
    if entry["position"] == "RB":
        n = len(weeks)
        recency = [0.5 ** ((n - 1 - i) / RECENT_HALF_LIFE) * w for i, w in enumerate(weights)]
        carries = [values.get("carries", 0.0) for _, values in entry["log"]]
        lineup["recent_per_game"] = {
            "carries": round(sum(r * c for r, c in zip(recency, carries)) / sum(recency), 2)
        }
    return lineup


def _role(index: int, share: float) -> str:
    if share < SECONDARY_SHARE:
        return "committee"
    if index == 0:
        return "primary"
    if index == 1:
        return "secondary"
    return "committee"


def _status_key(team: str, name: Optional[str]) -> str:
    return f"{team}:{(name or '').strip().lower()}"


def _latest_week(rows: List[dict], week: Optional[int]) -> Optional[int]:
    """The most recent week in `rows`, not later than the week being built."""
    weeks = [nflverse.as_int(row.get("week")) for row in rows]
    weeks = [w for w in weeks if w is not None and (week is None or w <= week)]
    return max(weeks) if weeks else None


def _team(code: Optional[str]) -> Optional[str]:
    code = (code or "").strip()
    if not code:
        return None
    try:
        return registry.from_nflverse(code)
    except Exception:
        return None


def _injury_index(injuries: List[dict], week: Optional[int]) -> Dict[str, str]:
    """Game statuses from the most recent injury report only.

    Not each player's last-ever entry: a man listed Questionable in week 3 and
    never since is not still questionable in week 12, and one who has since
    gone on IR is not on the report at all (rosters cover him).
    """
    report_week = _latest_week(injuries, week)
    statuses: Dict[str, str] = {}
    for row in injuries:
        if nflverse.as_int(row.get("week")) != report_week:
            continue
        team = _team(row.get("team"))
        status = (row.get("report_status") or "").strip()
        if team and status:
            statuses[_status_key(team, row.get("full_name"))] = status
    return statuses


class _Roster:
    """Who is on an active roster in the most recent roster week."""

    def __init__(self, rosters: List[dict], week: Optional[int]):
        roster_week = _latest_week(rosters, week)
        self.by_id: Dict[str, str] = {}
        self.by_name: Dict[str, str] = {}
        self.teams: set = set()
        for row in rosters:
            if nflverse.as_int(row.get("week")) != roster_week:
                continue
            team = _team(row.get("team"))
            if not team:
                continue
            self.teams.add(team)
            status = (row.get("status") or "").strip().upper()
            if row.get("gsis_id"):
                self.by_id[row["gsis_id"]] = status
            self.by_name[_status_key(team, row.get("full_name"))] = status

    def active(self, player: dict) -> Optional[bool]:
        """False when he is on a reserve list, the practice squad, released...
        or missing from his team's roster; None when there is no roster to ask."""
        if player["team"] not in self.teams:
            return None
        status = self.by_id.get(player["id"] or "")
        if status is None:
            status = self.by_name.get(_status_key(player["team"], player["name"]))
        return status == ROSTER_ACTIVE


def _status(player: dict, injuries: Dict[str, str], roster: _Roster) -> str:
    if roster.active(player) is False:
        return "Out"
    return injuries.get(_status_key(player["team"], player["name"]), "active")


def players_for(payload: dict, team: str, position: str) -> List[dict]:
    return payload["teams"].get(team, {}).get(position, [])


def available(player: dict) -> bool:
    return player["status"] not in OUT_STATUSES
