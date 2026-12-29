"""Sanity gates on a built data directory.

Every check here is one the original pipeline lacked, and each corresponds to a
way the data has actually been wrong or could silently become wrong: a stat
table missing teams, a season that did not roll over, ranks outside 1-32, a
schedule that lost games, head-to-head totals that do not reconcile.

Exits non-zero so a cron job fails loudly instead of committing bad data.
"""

from __future__ import annotations

import json
import pathlib
from typing import List

from . import teams as registry
from .config import STAT_ORDER
from .markets import MARKETS, POSITIONS
from .transform.gamelog import SIGNED_COLUMNS as GAME_LOG_SIGNED
from .transform.props import STATUS_FACTOR

REG_SEASON_GAMES = 272


class ValidationError(RuntimeError):
    pass


#: The lineup factor's sane range: a quarter to four times his plain base.
LINEUP_FACTOR_RANGE = (0.25, 4.0)

def validate(out_dir: str, allow_failed_sources: bool = False) -> List[str]:
    """Returns a list of problems; empty means the build is publishable.

    A source the manifest marks failed is a problem unless allow_failed_sources:
    a partial build (--allow-partial) keeps that source's last published file,
    and the payload checks above still vouch for every file on disk.
    """
    out = pathlib.Path(out_dir)
    problems: List[str] = []

    manifest = _load(out / "manifest.json", problems)
    if manifest is None:
        return problems

    season = manifest.get("season")
    if not isinstance(season, int) or not (2000 < season < 2100):
        problems.append(f"manifest: implausible season {season!r}")

    _check_stats(out, season, problems)
    _check_schedule(out, season, problems)
    _check_h2h(out, problems)
    _check_dvp(out, problems)
    _check_props(out, problems)
    _check_players(out, problems)
    _check_lines(out, problems)
    _check_gamelines(out, problems)
    _check_results(out, problems)

    if not allow_failed_sources:
        problems.extend(failed_sources(manifest))

    return problems


def failed_sources(manifest: dict) -> List[str]:
    return [
        f"source {name} failed: {entry.get('error')}"
        for name, entry in (manifest.get("sources") or {}).items()
        if not entry.get("ok")
    ]


def _load(path: pathlib.Path, problems: List[str]):
    if not path.exists():
        problems.append(f"{path.name} is missing")
        return None
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        problems.append(f"{path.name} is not valid JSON: {exc}")
        return None


def _check_stats(out: pathlib.Path, season, problems: List[str]) -> None:
    payload = _load(out / "stats.json", problems)
    if payload is None:
        return

    if payload.get("season") != season:
        problems.append(
            f"stats.json season {payload.get('season')} != manifest season {season}"
        )

    ids = [stat["id"] for stat in payload.get("stats", [])]
    missing = set(STAT_ORDER) - set(ids)
    if missing:
        problems.append(f"stats.json missing stats: {sorted(missing)}")

    for stat in payload.get("stats", []):
        teams = stat.get("teams", {})
        if set(teams) != set(registry.TEAM_IDS):
            problems.append(
                f"{stat['id']}: team set is wrong "
                f"(missing {sorted(set(registry.TEAM_IDS) - set(teams))})"
            )
            continue
        ranks = [row["rank"] for row in teams.values()]
        if min(ranks) != 1:
            problems.append(f"{stat['id']}: no rank 1")
        if max(ranks) > 32:
            problems.append(f"{stat['id']}: rank above 32")
        if any(r < 1 for r in ranks):
            problems.append(f"{stat['id']}: rank below 1")


def _check_schedule(out: pathlib.Path, season, problems: List[str]) -> None:
    payload = _load(out / "schedule.json", problems)
    if payload is None:
        return

    games = payload.get("games", [])
    regular = [g for g in games if g.get("type") == "REG"]
    if len(regular) < REG_SEASON_GAMES:
        problems.append(
            f"schedule.json has {len(regular)} regular season games, expected "
            f"at least {REG_SEASON_GAMES}"
        )
    for game in games:
        for side in ("home", "away"):
            if game.get(side) not in registry.TEAM_IDS:
                problems.append(f"schedule: {game.get('id')} has bad {side} {game.get(side)!r}")
        if game.get("kickoff") and not game["kickoff"].endswith("Z"):
            problems.append(f"schedule: {game['id']} kickoff is not UTC")
        weather = game.get("weather")
        if weather is not None:
            if weather.get("roof") not in {"outdoor", "dome", "retractable"}:
                problems.append(f"schedule: {game['id']} weather roof {weather.get('roof')!r}")
            wind = weather.get("wind_mph")
            if wind is not None and not 0 <= wind <= 80:
                problems.append(f"schedule: {game['id']} wind {wind!r}")

    week = payload.get("current_week")
    if week is not None and not (1 <= week <= 22):
        problems.append(f"schedule: implausible current_week {week}")


def _check_h2h(out: pathlib.Path, problems: List[str]) -> None:
    payload = _load(out / "h2h.json", problems)
    schedule_payload = _load(out / "schedule.json", [])
    if payload is None:
        return

    pairs = payload.get("pairs", {})
    if len(pairs) < 400:
        problems.append(f"h2h.json has only {len(pairs)} pairs")

    for key, entry in pairs.items():
        total = sum(entry["wins"].values()) + entry["ties"]
        if total != entry["games"]:
            problems.append(
                f"h2h {key}: wins+ties {total} != games {entry['games']}"
            )
        if set(entry["wins"]) != set(entry["teams"]):
            problems.append(f"h2h {key}: wins keys {sorted(entry['wins'])} != teams")

    if schedule_payload:
        del schedule_payload  # only loaded to keep the check order stable


def _check_dvp(out: pathlib.Path, problems: List[str]) -> None:
    path = out / "dvp.json"
    if not path.exists():
        return
    payload = _load(path, problems)
    if payload is None:
        return

    defenses = payload.get("defenses", {})
    if set(defenses) - set(registry.TEAM_IDS):
        problems.append("dvp.json contains unknown defenses")
    if defenses and len(defenses) != 32:
        problems.append(f"dvp.json covers {len(defenses)} defenses, expected 32")

    for team, positions in defenses.items():
        for position in POSITIONS:
            if position not in positions:
                problems.append(f"dvp {team}: no {position} row")
        for position, metrics in positions.items():
            for metric, cell in metrics.items():
                rank = cell.get("softness_rank")
                if rank is None or not (1 <= rank <= 32):
                    problems.append(f"dvp {team}/{position}/{metric}: bad rank {rank}")
                if cell.get("allowed_per_game") is None:
                    problems.append(f"dvp {team}/{position}/{metric}: no value")


def _check_props(out: pathlib.Path, problems: List[str]) -> None:
    path = out / "props.json"
    if not path.exists():
        return
    payload = _load(path, problems)
    if payload is None:
        return

    line_weight = payload.get("line_weight")
    if line_weight is not None and not 0.0 < line_weight <= 0.5:
        problems.append(f"props: line_weight {line_weight} out of range")
    model = payload.get("line_model")
    if model is not None:
        for key, low, high in (
            ("ev_scale", 0.0, 1.0),
            ("fair_ceiling", 0.0, 1.0),
            ("model_weight", 0.0, 1.0),
        ):
            value = model.get(key)
            if not isinstance(value, (int, float)) or not low < value <= high:
                problems.append(f"props: line_model.{key} {value!r} out of range")
        if not isinstance(model.get("hit_prior_games"), (int, float)) or model["hit_prior_games"] < 0:
            problems.append(f"props: line_model.hit_prior_games {model.get('hit_prior_games')!r}")
        spread = model.get("spread_prior_games")
        if spread is not None and (not isinstance(spread, (int, float)) or spread < 0):
            problems.append(f"props: line_model.spread_prior_games {spread!r}")
        for key, value in (model.get("yards_cv") or {}).items():
            if not isinstance(value, (int, float)) or not 0.05 <= value <= 3.0:
                problems.append(f"props: line_model.yards_cv.{key} {value!r} out of range")
        for key, value in (model.get("count_dispersion") or {}).items():
            if not isinstance(value, (int, float)) or not 0.1 <= value <= 10.0:
                problems.append(f"props: line_model.count_dispersion.{key} {value!r} out of range")

    for card in payload.get("recommendations", []):
        player = card["player"]
        if card.get("projection") is None or card["projection"] < 0:
            problems.append(f"props: {player['name']} has no projection")
        td_prob = card.get("td_prob")
        if td_prob is not None and not 0.0 <= td_prob <= 1.0:
            problems.append(f"props: {player['name']} td_prob {td_prob} out of range")
        if player["status"] in {"Out", "Doubtful"}:
            problems.append(f"props: {player['name']} is {player['status']}")
        if player["role"] == "committee":
            problems.append(f"props: {player['name']} is a committee player")
        if not 0.0 <= card["score"] <= 1.0:
            problems.append(f"props: {player['name']} score {card['score']} out of range")
        if card["defense"]["allowed_per_game"] <= 0:
            problems.append(f"props: {player['name']} matchup allows nothing")
        if not card.get("rationale"):
            problems.append(f"props: {player['name']} has no rationale")
        if not 0.0 <= player["share"] <= 1.0:
            problems.append(f"props: {player['name']} share {player['share']} out of range")
        for key in ("expected_per_game", "recent_carries", "expected_tds"):
            if key in player and not (isinstance(player[key], (int, float)) and player[key] >= 0):
                problems.append(f"props: {player['name']} {key} {player[key]!r}")
        if card.get("projection_base") is not None and card["projection_base"] < 0:
            problems.append(f"props: {player['name']} projection_base {card['projection_base']}")
        if card.get("projection_basis") not in (
            None, "average", "opportunity", "recent", "expected_tds"
        ):
            problems.append(f"props: {player['name']} projection_basis {card['projection_basis']!r}")
        factor = card.get("matchup_factor")
        if factor is not None and not 0.5 <= factor <= 2.0:
            problems.append(f"props: {player['name']} matchup_factor {factor}")
        qb = card.get("qb_change")
        if qb is not None and (
            not 0.5 <= qb.get("factor", 0) <= 1.0 or not qb.get("starter") or not qb.get("usual")
        ):
            problems.append(f"props: {player['name']} qb_change {qb!r}")
        status = card.get("status_factor")
        if status is not None and (
            not 0.5 <= status < 1.0 or player.get("status") not in STATUS_FACTOR
        ):
            problems.append(f"props: {player['name']} status_factor {status} ({player.get('status')})")
        regression = card.get("regression")
        if regression is not None and (
            not 0.3 <= regression.get("factor", 0) <= 1.6
            or (regression.get("prior") or {}).get("per_game", 0) < 0
        ):
            problems.append(f"props: {player['name']} regression {regression!r}")
        lineup = card.get("lineup")
        # Not a mathematical limit: a backup whose output all came while the
        # starter was out can rightly lose more than half when he returns
        # (Emmett Johnson, Kenneth Walker III back: 0.49). Wide enough for
        # that, tight enough to catch a broken weighting.
        if lineup is not None and not (
            LINEUP_FACTOR_RANGE[0] <= lineup.get("factor", 0) <= LINEUP_FACTOR_RANGE[1]
            and 0 < lineup.get("effective_games", 0) <= len(card.get("log") or [])
            and lineup.get("changes")
            and all(
                c.get("role") in ("qb", "teammate") and c.get("games", 0) >= 1
                and 0 < c.get("weight", 0) <= 1 and c.get("name")
                for c in lineup["changes"]
            )
        ):
            problems.append(f"props: {player['name']} lineup {lineup!r}")
        outlier = card.get("outlier")
        if outlier is not None:
            log = card.get("log") or []
            index = outlier.get("index", -1)
            if not (
                0 <= index < len(log)
                and log[index] == outlier.get("value")
                and outlier["value"] >= outlier.get("average", -1) > outlier.get("without", -1) >= 0
            ):
                problems.append(f"props: {player['name']} outlier {outlier!r}")
        snap = card.get("snap_factor")
        if snap is not None and not 0.75 <= snap <= 1.3:
            problems.append(f"props: {player['name']} snap_factor {snap}")
        share = player.get("snap_share")
        if share is not None and not all(
            0.0 <= share.get(k, -1) <= 1.0 for k in ("season", "recent")
        ):
            problems.append(f"props: {player['name']} snap_share {share!r}")
        weather = card.get("weather")
        if weather is not None:
            if not 0.6 <= weather.get("factor", 0) <= 1.0:
                problems.append(f"props: {player['name']} weather factor {weather.get('factor')}")
            if not 0 <= weather.get("wind_mph", -1) <= 80:
                problems.append(f"props: {player['name']} wind {weather.get('wind_mph')!r}")
        script = card.get("game_script")
        if script is not None:
            if not 0.7 <= script.get("factor", 0) <= 1.4:
                problems.append(f"props: {player['name']} game_script factor {script.get('factor')}")
            if not (script.get("implied", 0) > 0 and script.get("usual", 0) > 0):
                problems.append(f"props: {player['name']} game_script totals {script!r}")
        basis = player.get("basis")
        log = card.get("log")
        if log is not None:
            games = basis["games"] if basis else player["games"]
            if len(log) > games:
                problems.append(f"props: {player['name']} log has {len(log)} games, more than {games}")
            # Yards can be negative (a QB's kneel-downs), so only the type is checked.
            if any(not isinstance(v, (int, float)) or v != v for v in log):
                problems.append(f"props: {player['name']} log has a bad value")
        if basis is not None:
            if basis.get("kind") not in {"without", "estimated"}:
                problems.append(f"props: {player['name']} basis kind {basis.get('kind')!r}")
            if not basis.get("games") or basis["games"] <= 0:
                problems.append(f"props: {player['name']} basis has no games")
            if not basis.get("without"):
                problems.append(f"props: {player['name']} basis names nobody out")
            elif player["name"] in basis["without"]:
                problems.append(f"props: {player['name']} is out in his own basis")


#: Fewer players than this in players.json means the build lost most of them.
MIN_PLAYERS = 300


def _check_players(out: pathlib.Path, problems: List[str], min_players: int = MIN_PLAYERS) -> None:
    """players.json: every skill player's game log, and every carded player in it."""
    path = out / "players.json"
    if not path.exists():
        return
    payload = _load(path, problems)
    if payload is None:
        return
    players = payload.get("players") or []
    columns = payload.get("columns") or {}
    if len(players) < min_players:
        problems.append(f"players: only {len(players)} players")
    ids = [p.get("id") for p in players]
    if len(ids) != len(set(ids)):
        problems.append("players: duplicate ids")
    for player in players:
        name = player.get("name")
        cols = columns.get(player.get("position"))
        if not cols:
            problems.append(f"players: {name} position {player.get('position')!r} has no columns")
            continue
        weeks = [game[0] if isinstance(game, list) and game else None for game in player.get("games", [])]
        if weeks != sorted(set(w for w in weeks if w is not None)):
            problems.append(f"players: {name} weeks {weeks}")
        for game in player.get("games", []):
            if not isinstance(game, list) or len(game) != 7:
                problems.append(f"players: {name} game row {game!r}")
                continue
            week, _, _, _, pct, stats, _ = game
            if pct is not None and not 0.0 <= pct <= 1.0:
                problems.append(f"players: {name} week {week} snap_pct {pct}")
            if stats is None:
                continue
            if len(stats) != len(cols):
                problems.append(f"players: {name} week {week} has {len(stats)} stats for {len(cols)} columns")
                continue
            bad = [c for c, v in zip(cols, stats) if v < 0 and c not in GAME_LOG_SIGNED]
            if bad:
                problems.append(f"players: {name} week {week} negative {bad}")
    props_path = out / "props.json"
    if props_path.exists():
        picks = json.loads(props_path.read_text())
        known = set(ids)
        for card in picks.get("recommendations", []):
            pid = card["player"].get("id")
            if pid and pid not in known:
                problems.append(f"players: {card['player']['name']} has a card but no profile")


def _check_lines(out: pathlib.Path, problems: List[str]) -> None:
    """The Worker fetches only these markets, so an unknown key would cost
    credits for nothing and a missing game would cost a fetch of everything."""
    path = out / "lines.json"
    if not path.exists():
        return
    payload = _load(path, problems)
    if payload is None:
        return
    known = {market.odds_market for market in MARKETS.values()}
    for game in payload.get("games", []):
        for side in ("home", "away"):
            if game.get(side) not in registry.TEAM_IDS:
                problems.append(f"lines: {game.get('id')} has bad {side} {game.get(side)!r}")
        markets = game.get("markets")
        if not isinstance(markets, list) or set(markets) - known:
            problems.append(f"lines: {game.get('id')} markets {markets!r}")
    props_payload = _load(out / "props.json", []) if (out / "props.json").exists() else None
    if props_payload:
        listed = {game.get("id") for game in payload.get("games", [])}
        for card in props_payload.get("recommendations", []):
            if card["game_id"] not in listed:
                problems.append(f"lines: no entry for {card['game_id']}, which has cards")
                break


def _check_gamelines(out: pathlib.Path, problems: List[str]) -> None:
    """Every game this week, chances that are probabilities and add up per
    market, team totals that add to the total, teaser legs that are legs."""
    path = out / "gamelines.json"
    if not path.exists():
        return
    payload = _load(path, problems)
    if payload is None:
        return
    schedule = _load(out / "schedule.json", []) if (out / "schedule.json").exists() else None
    if schedule and payload.get("week") is not None:
        expected = {g["id"] for g in schedule.get("games", []) if g.get("week") == payload["week"]}
        missing = expected - {g.get("id") for g in payload.get("games", [])}
        if missing:
            problems.append(f"gamelines: missing {sorted(missing)}")
    for game in payload.get("games", []):
        where = f"gamelines {game.get('id')}"
        for side in ("home", "away"):
            if game.get(side) not in registry.TEAM_IDS:
                problems.append(f"{where}: bad {side} {game.get(side)!r}")
        chances = game.get("chances") or {}
        for a, b in (("home_win", "away_win"), ("home_cover", "away_cover"), ("over", "under")):
            pa, pb = chances.get(a), chances.get(b)
            if pa is None and pb is None:
                continue
            if not all(isinstance(p, (int, float)) and 0 <= p <= 1 for p in (pa, pb)) or abs(pa + pb - 1) > 0.01:
                problems.append(f"{where}: {a}/{b} chances {pa!r}/{pb!r}")
        market = game.get("market") or {}
        if market.get("total") is not None and market.get("home_team_total") is not None:
            if abs(market["home_team_total"] + market["away_team_total"] - market["total"]) > 0.11:
                problems.append(f"{where}: team totals do not add to {market['total']}")
        model = game.get("model") or {}
        for key in ("spread", "total", "home_points", "away_points"):
            if not isinstance(model.get(key), (int, float)):
                problems.append(f"{where}: model {key} {model.get(key)!r}")
        leg = game.get("teaser")
        if leg is not None and (leg.get("team") not in (game.get("home"), game.get("away"))
                                or not 1.5 <= abs(leg.get("line", 0)) <= 8.5):
            problems.append(f"{where}: teaser leg {leg!r}")


def _check_results(out: pathlib.Path, problems: List[str]) -> None:
    path = out / "results.json"
    if not path.exists():
        return
    payload = _load(path, problems)
    if payload is None:
        return

    seen: dict = {}
    for week_key, week in (payload.get("weeks") or {}).items():
        for card_id, entry in (week.get("cards") or {}).items():
            where = f"results week {week_key} {card_id}"
            if card_id in seen:
                problems.append(f"{where}: also in week {seen[card_id]}")
            seen[card_id] = week_key
            card = entry.get("card") or {}
            if str(card.get("week")) != str(week_key):
                problems.append(f"{where}: card says week {card.get('week')}")
            result = entry.get("result") or {}
            status = result.get("status")
            if status not in {"pending", "final", "void"}:
                problems.append(f"{where}: status {status!r}")
            elif status == "final" and not isinstance(result.get("actual"), (int, float)):
                problems.append(f"{where}: final with no actual")
            for key in ("quotes", "open_quotes", "close_quotes"):
                for book, quote in (entry.get(key) or {}).items():
                    if not isinstance(quote, list) or len(quote) != 3:
                        problems.append(f"{where}: {book} {key} {quote!r}")
            if entry.get("snapshot_at") and card.get("kickoff"):
                if entry["snapshot_at"] > card["kickoff"]:
                    problems.append(f"{where}: snapshot taken after kickoff")


def main(out_dir: str, allow_failed_sources: bool = False) -> int:
    problems = validate(out_dir, allow_failed_sources=allow_failed_sources)
    if allow_failed_sources:
        manifest_path = pathlib.Path(out_dir) / "manifest.json"
        if manifest_path.exists():
            for warning in failed_sources(json.loads(manifest_path.read_text())):
                print(f"warning: {warning} (kept its last published file)")
    if problems:
        print(f"{len(problems)} problem(s) in {out_dir}:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"{out_dir}: ok")
    return 0
