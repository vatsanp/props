"""Build every published payload into an output directory.

    python -m props build --out data/v1

Exits non-zero if any source fails, unless --allow-partial is passed. Both
scheduled refreshes pass it, so one failing source cannot block the rest: that
source keeps its last published file and is marked failed in the manifest. The
daily workflow then fails the run on any failed source after committing, so a
failure is still loud. This is the deliberate opposite of the original scraper,
which caught every exception and printed "I don't think the file saved, you
should double check."
"""

from __future__ import annotations

import pathlib
import traceback
from typing import Dict, List, Optional

from . import results as results_module
from . import season as season_module
from .emit import SCHEMA_VERSION, content_hash, now, stats_payload, write_json
from .sources import http, nflverse, weather as weather_source
from .transform import dvp as dvp_module
from .transform import gamelines as gamelines_module
from .transform import gamelog, headtohead, props as props_module, records, schedule
from .transform import teamstats
from .transform import usage as usage_module

ARTIFACTS = ("stats", "schedule", "records", "h2h", "dvp", "usage", "props")


class BuildError(RuntimeError):
    pass


def build(
    out_dir: str,
    only: Optional[List[str]] = None,
    allow_partial: bool = False,
    cache_dir: str = ".cache",
    team_stats: bool = True,
) -> dict:
    wanted = set(only or ARTIFACTS)
    unknown = wanted - set(ARTIFACTS)
    if unknown:
        raise BuildError(f"unknown artifact(s): {sorted(unknown)}")

    out = pathlib.Path(out_dir)
    written: Dict[str, bool] = {}
    sources: Dict[str, dict] = {}
    failures: List[str] = []

    def record_source(name: str, ok: bool, **extra) -> None:
        sources[name] = {"ok": ok, "fetched_at": now(), **extra}

    # Play-by-play summaries, read once: team stats and the game model share them.
    pbp: Dict[int, nflverse.PbpSummary] = {}

    def pbp_for(year: int) -> nflverse.PbpSummary:
        if year not in pbp:
            pbp[year] = nflverse.fetch_pbp(year, cache_dir=cache_dir)
        return pbp[year]

    # --- nflverse games: the schedule, records and head-to-head all hang off
    # this one file, so a failure here is fatal regardless of --allow-partial.
    games = nflverse.fetch_games(cache_dir=cache_dir)
    state = season_module.current(games)
    record_source("nflverse_games", True, games=len(games), season=state.season)

    # Built once: this week's games carry a forecast, fetched once per build.
    schedule_payload = schedule.build(games, state.season, state.week)
    _weather(schedule_payload, record_source)

    if "schedule" in wanted:
        payload = _wrap(schedule_payload)
        written["schedule.json"] = write_json(out / "schedule.json", payload)

    if "records" in wanted:
        payload = _wrap(records.build(games, state.season))
        written["records.json"] = write_json(out / "records.json", payload)

    if "h2h" in wanted:
        built = headtohead.build(games)
        written["h2h.json"] = write_json(out / "h2h.json", _wrap(built["summary"]))
        # One file per team, fetched only when a matchup is opened: the full
        # detail for all 496 pairs is 100 KB gzipped, which is not something to
        # download on every cold start.
        for team, opponents in built["teams"].items():
            written[f"h2h/{team}.json"] = write_json(
                out / "h2h" / f"{team}.json",
                _wrap({"team": team, "since": built["summary"]["since"], "opponents": opponents}),
            )

    # --- team stats, from nflverse (TeamRankings until it went behind a bot
    # challenge): this season and last, so every table has its prior column.
    if "stats" in wanted and team_stats:
        try:
            stat_set, counts = team_stat_set(games, state.season, cache_dir, pbp_for)
            written["stats.json"] = write_json(out / "stats.json", stats_payload(stat_set))
            record_source(
                "nflverse_team_stats", True, stats=len(stat_set.tables),
                season=stat_set.season, **counts,
            )
        except Exception as exc:  # noqa: BLE001 - reported, then re-raised below
            record_source("nflverse_team_stats", False, error=f"{type(exc).__name__}: {exc}")
            failures.append(f"nflverse team stats: {exc}")
            traceback.print_exc()

    # --- player-level data for the props engine
    if wanted & {"dvp", "usage", "props"}:
        try:
            current_rows = nflverse.fetch_player_weeks(state.season, cache_dir=cache_dir)
            prior_rows = nflverse.fetch_player_weeks(state.season - 1, cache_dir=cache_dir)
            injuries = nflverse.fetch_injuries(state.season, cache_dir=cache_dir)
            rosters = nflverse.fetch_rosters(state.season, cache_dir=cache_dir)
            record_source(
                "nflverse_players",
                True,
                player_weeks=len(current_rows),
                prior_player_weeks=len(prior_rows),
                injuries=len(injuries),
                rosters=len(rosters),
            )

            expected = _expected_points(state.season, cache_dir, record_source)
            prior_expected = _expected_points(
                state.season - 1, cache_dir, record_source, name="ffopportunity_prior"
            )
            snaps = _snap_counts(state.season, cache_dir, record_source)

            dvp_payload = dvp_module.build(
                current_rows, prior_rows, season=state.season, prior_season=state.season - 1
            )
            usage_payload = usage_module.build(
                current_rows, injuries, season=state.season, week=state.week, rosters=rosters,
                expected=expected, snaps=snaps,
                prior_rows=prior_rows, prior_expected=prior_expected,
            )
            if "dvp" in wanted:
                written["dvp.json"] = write_json(out / "dvp.json", _wrap(dvp_payload))
            if "usage" in wanted:
                written["usage.json"] = write_json(
                    out / "usage.json", _wrap(usage_module.public(usage_payload))
                )
            # Every skill player's season, for the Explore tab and player
            # profiles. Written with props too, so game days refresh it once a
            # game is scored. Compact: it is the biggest payload by far.
            if wanted & {"usage", "props"}:
                written["players.json"] = write_json(
                    out / "players.json",
                    _wrap(gamelog.build(
                        usage_payload, current_rows, games, snaps, rosters, state.season
                    )),
                    compact=True,
                )
            if "props" in wanted:
                picks = props_module.build(
                    schedule_payload, dvp_payload, usage_payload, week=state.week
                )
                written["props.json"] = write_json(out / "props.json", _wrap(picks))
                # Which markets each game needs, read by the Worker's odds poller.
                written["lines.json"] = write_json(
                    out / "lines.json",
                    _wrap(props_module.lines_needed(schedule_payload, picks)),
                )
                _track_record(out, state.season, picks, current_rows, games, record_source, written)
        except Exception as exc:  # noqa: BLE001
            record_source("nflverse_players", False, error=f"{type(exc).__name__}: {exc}")
            failures.append(f"nflverse players: {exc}")
            traceback.print_exc()

    # --- game lines: this week's market with the vig removed, teaser legs and
    # the model's own line. Rewritten whenever lines or injuries can move.
    if wanted & {"schedule", "props"}:
        try:
            payload = _game_lines(games, state, schedule_payload, cache_dir, pbp_for)
            written["gamelines.json"] = write_json(out / "gamelines.json", _wrap(payload))
            record_source("game_model", True, games=len(payload["games"]))
        except Exception as exc:  # noqa: BLE001
            record_source("game_model", False, error=f"{type(exc).__name__}: {exc}")
            failures.append(f"game model: {exc}")
            traceback.print_exc()

    manifest = _manifest(out, state, sources, written)
    write_json(out / "manifest.json", manifest)

    if failures and not allow_partial:
        raise BuildError("; ".join(failures))
    return {"state": state, "written": written, "failures": failures}


def team_stat_set(games: List[dict], season: int, cache_dir: Optional[str], pbp_for=None):
    """The 20 stat tables for `season`, with last season as the prior column.
    Returns (StatSet, counts for the manifest)."""
    weeks = {year: nflverse.fetch_team_weeks(year, cache_dir=cache_dir) for year in (season, season - 1)}
    if pbp_for is None:
        q1 = {year: nflverse.fetch_q1_scores(year, cache_dir=cache_dir) for year in (season, season - 1)}
    else:
        q1 = {year: pbp_for(year).q1 for year in (season, season - 1)}
    stat_set = teamstats.build(games, weeks[season], weeks[season - 1], q1[season], q1[season - 1], season)
    return stat_set, {"team_games": len(weeks[season]), "q1_games": len(q1[season])}


def _game_lines(games, state, schedule_payload, cache_dir, pbp_for) -> dict:
    """gamelines.json from this season's and last season's play-by-play, the
    injury report and snap counts (to tell who is a starter)."""
    summaries = {year: pbp_for(year) for year in (state.season, state.season - 1)}
    injuries = nflverse.fetch_injuries(state.season, cache_dir=cache_dir)
    try:
        snaps = nflverse.fetch_snap_counts(state.season, cache_dir=cache_dir)
    except Exception:  # noqa: BLE001 - without snaps no one counts as a starter out
        snaps = []
    return gamelines_module.build(
        games, summaries, injuries, snaps, schedule_payload, state.season, state.week
    )


def _expected_points(season, cache_dir, record_source, name="ffopportunity") -> dict:
    """Expected touchdowns per player-game. Without them anytime-TD cards fall
    back to the touchdowns scored, so a failure costs accuracy, not the build."""
    try:
        expected = nflverse.fetch_expected_points(season, cache_dir=cache_dir)
        record_source(name, True, player_games=len(expected))
        return expected
    except Exception as exc:  # noqa: BLE001
        record_source(name, True, player_games=0, reachable=False,
                      note=f"{type(exc).__name__}: {exc}")
        return {}


def _snap_counts(season, cache_dir, record_source) -> list:
    """Snap counts per player-game. Without them cards simply carry no snap
    share, so a failure costs a signal, not the build."""
    try:
        rows = nflverse.fetch_snap_counts(season, cache_dir=cache_dir)
        record_source("nflverse_snaps", True, rows=len(rows))
        return rows
    except Exception as exc:  # noqa: BLE001
        record_source("nflverse_snaps", True, rows=0, reachable=False,
                      note=f"{type(exc).__name__}: {exc}")
        return []


def _weather(schedule_payload: dict, record_source) -> None:
    """Attach kickoff forecasts to this week's games. Without them nothing is
    trimmed for wind, so a failure costs accuracy, not the build."""
    week = schedule_payload.get("current_week")
    games = [g for g in schedule_payload["games"] if week is not None and g["week"] == week]
    try:
        forecasts = weather_source.forecast_games(games)
        record_source("open_meteo", True, games=sum("wind_mph" in f for f in forecasts.values()))
    except Exception as exc:  # noqa: BLE001
        record_source("open_meteo", True, games=0, reachable=False,
                      note=f"{type(exc).__name__}: {exc}")
        return
    for game in games:
        if game["id"] in forecasts:
            game["weather"] = forecasts[game["id"]]


def _track_record(out, season, picks, player_rows, games, record_source, written) -> None:
    """Freeze upcoming cards with their lines, grade finished ones. A missing
    odds.json costs only this run's quotes, never the build."""
    odds = results_module.fetch_odds(http.session())
    record_source("odds_snapshot", True, events=len(odds["events"]) if odds else 0,
                  reachable=odds is not None)
    results = results_module.load(out, season)
    results_module.snapshot(results, picks, odds, results_module.utcnow())
    closed = results_module.fetch_closed(http.session())
    record_source("odds_closed", True, events=len(closed["events"]) if closed else 0,
                  reachable=closed is not None)
    results_module.attach_closing(results, closed)
    results_module.grade(results, player_rows, games)
    written[results_module.RESULTS_FILE] = write_json(
        out / results_module.RESULTS_FILE, _wrap(results_module.publishable(results))
    )


def _wrap(payload: dict) -> dict:
    return {"schema_version": SCHEMA_VERSION, "generated_at": now(), **payload}


def _manifest(out: pathlib.Path, state, sources: dict, written: Dict[str, bool]) -> dict:
    import json

    files = {}
    for path in sorted(out.glob("*.json")):
        if path.name == "manifest.json":
            continue
        try:
            payload = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        files[path.name] = {
            "hash": content_hash(payload),
            "bytes": path.stat().st_size,
            "changed": written.get(path.name, False),
        }

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now(),
        "season": state.season,
        "current_week": state.week,
        "season_type": state.season_type,
        "in_season": state.in_season,
        "next_kickoff": state.next_kickoff,
        "files": files,
        "sources": sources,
    }
