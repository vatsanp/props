"""nflverse datasets: game results, weekly player and team stats, injuries,
rosters, and first-quarter scores from play-by-play.

One CSV covers 1999 through the current season's full schedule — completed
games carry scores, future ones do not, so the same file answers "who plays
this week" and "what is the all-time record".

Dataset names have changed before (player_stats_<year>.csv now 404s in favour
of stats_player_week_<year>.csv), so every URL lives here and a miss fails the
build loudly rather than silently producing an empty payload.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import pathlib
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import http

GAMES_URL = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
RELEASE = "https://github.com/nflverse/nflverse-data/releases/download"
PLAYER_WEEK_URL = RELEASE + "/stats_player/stats_player_week_{season}.csv"
INJURIES_URL = RELEASE + "/injuries/injuries_{season}.csv"
ROSTERS_URL = RELEASE + "/weekly_rosters/roster_weekly_{season}.csv"
SNAP_COUNTS_URL = RELEASE + "/snap_counts/snap_counts_{season}.csv"
TEAM_WEEK_URL = RELEASE + "/stats_team/stats_team_week_{season}.csv"
#: 15-20 MB gzipped a season; only five columns are kept (see fetch_q1_scores).
PBP_URL = RELEASE + "/pbp/play_by_play_{season}.csv.gz"
#: ffverse's expected-points model, built on nflverse play-by-play: what each
#: player's carries and targets were worth given where they happened.
EXPECTED_POINTS_URL = (
    "https://github.com/ffverse/ffopportunity/releases/download/latest-data/"
    "ep_weekly_{season}.csv"
)


class DatasetError(RuntimeError):
    """A dataset was missing or did not have the expected columns."""


def _rows(text: str) -> List[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def _require_columns(rows: List[dict], required: Iterable[str], what: str) -> None:
    if not rows:
        raise DatasetError(f"{what}: no rows")
    missing = [column for column in required if column not in rows[0]]
    if missing:
        raise DatasetError(f"{what}: missing columns {missing} — the schema moved")


def fetch_games(cache_dir: Optional[str] = ".cache", sess=None) -> List[dict]:
    """Every game 1999-present, plus the current season's remaining schedule."""
    sess = sess or http.session()
    text = _fetch_cached(sess, GAMES_URL, cache_dir, "games.csv")
    rows = _rows(text)
    _require_columns(
        rows,
        ["game_id", "season", "game_type", "week", "gameday", "away_team",
         "home_team", "away_score", "home_score"],
        "games.csv",
    )
    return rows


def fetch_player_weeks(season: int, cache_dir: Optional[str] = ".cache", sess=None) -> List[dict]:
    """Per-player, per-week production, with the opponent on every row."""
    sess = sess or http.session()
    url = PLAYER_WEEK_URL.format(season=season)
    text = _fetch_cached(sess, url, cache_dir, f"player_week_{season}.csv")
    rows = _rows(text)
    _require_columns(
        rows,
        ["player_id", "player_display_name", "position", "team", "opponent_team",
         "season", "week", "season_type", "targets", "receptions",
         "receiving_yards", "rushing_yards", "passing_yards"],
        f"stats_player_week_{season}.csv",
    )
    return rows


def fetch_injuries(season: int, cache_dir: Optional[str] = ".cache", sess=None) -> List[dict]:
    """Weekly injury report. Missing early in a season, which is not an error."""
    sess = sess or http.session()
    url = INJURIES_URL.format(season=season)
    try:
        text = _fetch_cached(sess, url, cache_dir, f"injuries_{season}.csv")
    except http.FetchError:
        return []
    rows = _rows(text)
    if rows:
        _require_columns(
            rows, ["season", "week", "team", "full_name", "position", "report_status"],
            f"injuries_{season}.csv",
        )
    return rows


def fetch_rosters(season: int, cache_dir: Optional[str] = ".cache", sess=None) -> List[dict]:
    """Weekly rosters, with each player's roster status (ACT, RES for injured
    reserve and other reserve lists, CUT, DEV for the practice squad...).

    The injury report only covers players who might play this week: a man on
    season-ending IR drops off it, so this is the only place he shows up as
    out. Missing early in a season, which is not an error.
    """
    sess = sess or http.session()
    url = ROSTERS_URL.format(season=season)
    try:
        text = _fetch_cached(sess, url, cache_dir, f"roster_weekly_{season}.csv")
    except http.FetchError:
        return []
    rows = _rows(text)
    if rows:
        _require_columns(
            rows, ["season", "week", "team", "full_name", "gsis_id", "status"],
            f"roster_weekly_{season}.csv",
        )
    return rows


def fetch_snap_counts(season: int, cache_dir: Optional[str] = ".cache", sess=None) -> List[dict]:
    """Offensive snaps per player-game, keyed by Pro Football Reference ids
    (joined to gsis ids through the rosters' pfr_id). Raises on a failed fetch;
    the build treats that as "no snap shares this run"."""
    sess = sess or http.session()
    url = SNAP_COUNTS_URL.format(season=season)
    text = _fetch_cached(sess, url, cache_dir, f"snap_counts_{season}.csv")
    rows = _rows(text)
    _require_columns(
        rows, ["pfr_player_id", "player", "team", "week", "game_type", "offense_pct"],
        f"snap_counts_{season}.csv",
    )
    return rows


def fetch_expected_points(
    season: int, cache_dir: Optional[str] = ".cache", sess=None
) -> Dict[tuple, tuple]:
    """(player_id, week) -> (rush_touchdown_exp, rec_touchdown_exp).

    Raises on a failed fetch or a moved schema; the build treats that as "no
    expected touchdowns this run", not as a failure.
    """
    sess = sess or http.session()
    url = EXPECTED_POINTS_URL.format(season=season)
    text = _fetch_cached(sess, url, cache_dir, f"ep_weekly_{season}.csv")
    rows = _rows(text)
    _require_columns(
        rows, ["player_id", "week", "rush_touchdown_exp", "rec_touchdown_exp"],
        f"ep_weekly_{season}.csv",
    )
    out: Dict[tuple, tuple] = {}
    for row in rows:
        week = as_int(row.get("week"))
        if not row.get("player_id") or week is None:
            continue
        out[(row["player_id"], week)] = (
            num(row.get("rush_touchdown_exp", "")),
            num(row.get("rec_touchdown_exp", "")),
        )
    return out


TEAM_WEEK_COLUMNS = [
    "game_id", "team", "opponent_team", "season_type", "week",
    "passing_yards", "sack_yards_lost", "passing_tds", "passing_interceptions",
    "sacks_suffered", "rushing_yards", "rushing_tds", "def_tds",
    "fumble_recovery_tds", "fg_made", "fg_att",
]


def fetch_team_weeks(season: int, cache_dir: Optional[str] = ".cache", sess=None) -> List[dict]:
    """Per-team, per-game totals (REG and POST), one row per team per game."""
    sess = sess or http.session()
    url = TEAM_WEEK_URL.format(season=season)
    text = _fetch_cached(sess, url, cache_dir, f"team_week_{season}.csv")
    rows = _rows(text)
    _require_columns(rows, TEAM_WEEK_COLUMNS, f"stats_team_week_{season}.csv")
    return rows


PBP_COLUMNS = ["game_id", "qtr", "home_team", "total_home_score", "total_away_score"]
#: Read when present, for the game model's team and QB aggregates.
PBP_PLAY_COLUMNS = [
    "posteam", "defteam", "epa", "success", "pass", "rush", "qb_dropback",
    "passer_id", "rusher_id", "qb_epa", "wp",
]


@dataclass
class PbpSummary:
    """One season of play-by-play, reduced to what the build uses.

    q1:         game_id -> (home, away) points at the end of the first quarter.
    team_games: (game_id, offense) -> sums over its scrimmage plays (pass or
                rush, EPA known): plays, epa, success, pass_plays, pass_epa,
                rush_plays, rush_epa, and the same three restricted to plays
                with win probability 10-90% (wp_plays, wp_epa, wp_success).
    qbs:        (game_id, qb id) -> {"team", "dropbacks", "epa"}: qb_epa on his
                dropbacks (passes, sacks, scrambles).
    """

    q1: Dict[str, Tuple[float, float]] = field(default_factory=dict)
    team_games: Dict[Tuple[str, str], Dict[str, float]] = field(default_factory=dict)
    qbs: Dict[Tuple[str, str], Dict[str, Any]] = field(default_factory=dict)


def fetch_pbp(season: int, cache_dir: Optional[str] = ".cache", sess=None) -> PbpSummary:
    sess = sess or http.session()
    url = PBP_URL.format(season=season)
    raw = _fetch_cached_bytes(sess, url, cache_dir, f"pbp_{season}.csv.gz")
    return parse_pbp(raw, f"play_by_play_{season}.csv.gz")


def fetch_q1_scores(
    season: int, cache_dir: Optional[str] = ".cache", sess=None
) -> Dict[str, Tuple[float, float]]:
    """game_id -> (home, away) points at the end of the first quarter."""
    return fetch_pbp(season, cache_dir=cache_dir, sess=sess).q1


def parse_q1_scores(raw: bytes, what: str = "play-by-play") -> Dict[str, Tuple[float, float]]:
    return parse_pbp(raw, what).q1


_TEAM_KEYS = ("plays", "epa", "success", "pass_plays", "pass_epa", "rush_plays",
              "rush_epa", "wp_plays", "wp_epa", "wp_success")


def parse_pbp(raw: bytes, what: str = "play-by-play") -> PbpSummary:
    """Streamed: the file has ~370 columns and a dozen matter. The first-quarter
    score is the running score on a game's last first-quarter play."""
    out = PbpSummary()
    with gzip.open(io.BytesIO(raw), "rt", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if header is None:
            raise DatasetError(f"{what}: no rows")
        index = {column: i for i, column in enumerate(header)}
        missing = [column for column in PBP_COLUMNS if column not in index]
        if missing:
            raise DatasetError(f"{what}: missing columns {missing} — the schema moved")
        plays = all(column in index for column in PBP_PLAY_COLUMNS)
        game, qtr = index["game_id"], index["qtr"]
        home, away = index["total_home_score"], index["total_away_score"]
        if plays:
            pos, epa_i, succ = index["posteam"], index["epa"], index["success"]
            is_pass, is_rush, drop = index["pass"], index["rush"], index["qb_dropback"]
            passer, rusher, qb_epa, wp_i = index["passer_id"], index["rusher_id"], index["qb_epa"], index["wp"]
        for row in reader:
            if row[qtr] == "1":
                home_score, away_score = as_float(row[home]), as_float(row[away])
                if home_score is not None and away_score is not None:
                    out.q1[row[game]] = (home_score, away_score)
            if not plays:
                continue
            passing, rushing = row[is_pass] == "1", row[is_rush] == "1"
            if not (passing or rushing) or not row[pos]:
                continue
            epa = as_float(row[epa_i])
            if epa is None:
                continue
            success = as_float(row[succ]) or 0.0
            key = (row[game], row[pos])
            agg = out.team_games.get(key)
            if agg is None:
                agg = out.team_games[key] = dict.fromkeys(_TEAM_KEYS, 0.0)
            agg["plays"] += 1
            agg["epa"] += epa
            agg["success"] += success
            if passing:
                agg["pass_plays"] += 1
                agg["pass_epa"] += epa
            else:
                agg["rush_plays"] += 1
                agg["rush_epa"] += epa
            wp = as_float(row[wp_i])
            if wp is not None and 0.1 <= wp <= 0.9:
                agg["wp_plays"] += 1
                agg["wp_epa"] += epa
                agg["wp_success"] += success
            if row[drop] == "1":
                qb = row[passer] or row[rusher]
                if qb:
                    qkey = (row[game], qb)
                    entry = out.qbs.get(qkey)
                    if entry is None:
                        entry = out.qbs[qkey] = {"team": row[pos], "dropbacks": 0, "epa": 0.0}
                    entry["dropbacks"] += 1
                    value = as_float(row[qb_epa])
                    entry["epa"] += epa if value is None else value
    return out


def _fetch_cached_bytes(sess, url: str, cache_dir: Optional[str], name: str) -> bytes:
    """_fetch_cached for binary files (the gzipped play-by-play)."""
    if not cache_dir:
        return http.get_bytes(sess, url)

    directory = pathlib.Path(cache_dir)
    directory.mkdir(parents=True, exist_ok=True)
    body = directory / name
    meta = directory / f"{name}.etag.json"

    headers = {}
    if body.exists() and meta.exists():
        try:
            etag = json.loads(meta.read_text()).get("etag")
            if etag:
                headers["If-None-Match"] = etag
        except json.JSONDecodeError:
            pass

    response = sess.get(url, headers=headers, timeout=http.TIMEOUT * 3)
    if response.status_code == 304 and body.exists():
        return body.read_bytes()
    if response.status_code != 200:
        raise http.FetchError(f"GET {url} returned {response.status_code}")

    body.write_bytes(response.content)
    if response.headers.get("ETag"):
        meta.write_text(json.dumps({"etag": response.headers["ETag"]}))
    return response.content


def _fetch_cached(sess, url: str, cache_dir: Optional[str], name: str) -> str:
    """Conditional GET: nflverse serves ETags, so most runs cost a 304."""
    if not cache_dir:
        return http.get_text(sess, url)

    directory = pathlib.Path(cache_dir)
    directory.mkdir(parents=True, exist_ok=True)
    body = directory / name
    meta = directory / f"{name}.etag.json"

    headers = {}
    if body.exists() and meta.exists():
        try:
            etag = json.loads(meta.read_text()).get("etag")
            if etag:
                headers["If-None-Match"] = etag
        except json.JSONDecodeError:
            pass

    response = sess.get(url, headers=headers, timeout=http.TIMEOUT)
    if response.status_code == 304 and body.exists():
        return body.read_text()
    if response.status_code != 200:
        raise http.FetchError(f"GET {url} returned {response.status_code}")

    body.write_text(response.text)
    if response.headers.get("ETag"):
        meta.write_text(json.dumps({"etag": response.headers["ETag"]}))
    return response.text


def completed(games: Iterable[dict]) -> List[dict]:
    return [g for g in games if g.get("home_score") not in (None, "")]


def by_season(games: Iterable[dict], season: int) -> List[dict]:
    return [g for g in games if int(g["season"]) == season]


def latest_season(games: Iterable[dict]) -> int:
    return max(int(g["season"]) for g in games)


def as_int(value: str) -> Optional[int]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def as_float(value: str) -> Optional[float]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def num(value: str) -> float:
    """A missing stat means the player did not do that thing: zero, not null."""
    return as_float(value) or 0.0


def counts(rows: Iterable[dict], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for row in rows:
        out[row[key]] = out.get(row[key], 0) + 1
    return out
