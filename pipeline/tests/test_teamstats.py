"""Team stat tables from nflverse (transform/teamstats.py, sources/nflverse.py)."""

import csv
import gzip
import io

import pytest

from props import teams as registry
from props import validate
from props.config import STAT_ORDER
from props.emit import stats_payload, write_json
from props.sources import nflverse
from props.transform import teamstats

CODES = [registry.get(t).nflverse_code for t in registry.TEAM_IDS]
COLUMNS = nflverse.TEAM_WEEK_COLUMNS


def game(gid, season, gameday, home, away, home_score, away_score, location="Home", game_type="REG"):
    return {
        "game_id": gid, "season": str(season), "game_type": game_type, "gameday": gameday,
        "home_team": home, "away_team": away, "location": location,
        "home_score": str(home_score), "away_score": str(away_score),
    }


def row(gid, team, opponent, season_type="REG", **stats):
    out = {column: "0" for column in COLUMNS}
    out.update(game_id=gid, team=team, opponent_team=opponent, season_type=season_type)
    out.update({k: str(v) for k, v in stats.items()})
    return out


def pairings(season, gameday, teams):
    """Scoreless, statless games pairing off `teams`."""
    games, weeks = [], []
    half = len(teams) // 2
    for home, away in zip(teams[:half], teams[half:]):
        gid = f"{season}_01_{away}_{home}"
        games.append(game(gid, season, gameday, home, away, 0, 0))
        weeks += [row(gid, home, away), row(gid, away, home)]
    return games, weeks


@pytest.fixture
def season_data():
    # 2025: everyone plays once, and KC adds a playoff game with 100 rush yards.
    prev_games, prev_weeks = pairings(2025, "2025-09-07", CODES)
    prev_games.append(game("2025_19_HOU_KC", 2025, "2026-01-10", "KC", "HOU", 21, 14, game_type="WC"))
    prev_weeks += [
        row("2025_19_HOU_KC", "KC", "HOU", "POST", rushing_yards=100),
        row("2025_19_HOU_KC", "HOU", "KC", "POST"),
    ]

    # 2026: the other 30 teams pair off in week 1; KC plays four games.
    others = [c for c in CODES if c not in ("KC", "DEN")]
    cur_games, cur_weeks = pairings(2026, "2026-09-13", others)
    cur_games += [
        game("2026_01_DEN_KC", 2026, "2026-09-10", "KC", "DEN", 24, 10),
        # Listed as KC's home game but at a neutral site: away for both.
        game("2026_03_LV_KC", 2026, "2026-09-24", "KC", "LV", 17, 20, location="Neutral"),
        game("2026_04_KC_LAC", 2026, "2026-10-01", "LAC", "KC", 27, 30),
        game("2026_05_BUF_KC", 2026, "2026-10-08", "KC", "BUF", 13, 20),
        # Not played yet: no score, so not counted even with a stray row.
        game("2026_06_KC_NYJ", 2026, "2026-10-15", "NYJ", "KC", "", ""),
    ]
    # Out of order on purpose: last3/last1 go by gameday.
    cur_weeks += [
        row("2026_05_BUF_KC", "KC", "BUF", passing_yards=150, sack_yards_lost=-5),
        row("2026_05_BUF_KC", "BUF", "KC"),
        row("2026_01_DEN_KC", "KC", "DEN", passing_yards=300, sack_yards_lost=-20,
            sacks_suffered=2, def_tds=0, fumble_recovery_tds=1),
        row("2026_01_DEN_KC", "DEN", "KC", sacks_suffered=3, def_tds=1, fumble_recovery_tds=1),
        row("2026_03_LV_KC", "KC", "LV", passing_yards=200, sack_yards_lost=-10),
        row("2026_03_LV_KC", "LV", "KC"),
        row("2026_04_KC_LAC", "KC", "LAC", passing_yards=250),
        row("2026_04_KC_LAC", "LAC", "KC"),
        row("2026_06_KC_NYJ", "KC", "NYJ", passing_yards=999),
        row("2026_06_KC_NYJ", "NYJ", "KC"),
    ]
    # (home, away) at the end of Q1; the neutral-site game is missing.
    cur_q1 = {g["game_id"]: (0.0, 0.0) for g in cur_games if g["game_id"].startswith("2026_01_")}
    cur_q1.update({"2026_01_DEN_KC": (7.0, 3.0), "2026_04_KC_LAC": (10.0, 0.0), "2026_05_BUF_KC": (3.0, 0.0)})
    return {
        "games": prev_games + cur_games,
        "cur_weeks": cur_weeks, "prev_weeks": prev_weeks,
        "cur_q1": cur_q1, "prev_q1": {g["game_id"]: (0.0, 0.0) for g in prev_games},
    }


def build(data, **overrides):
    args = {**data, **overrides}
    return teamstats.build(
        args["games"], args["cur_weeks"], args["prev_weeks"], args["cur_q1"], args["prev_q1"], 2026
    )


def test_net_passing_yards_and_splits(season_data):
    kc = build(season_data).value("passing_yards_per_game", "KC")
    # 280, 190 (neutral), 250 (away), 145 -- net of sack yards.
    assert kc.season == 216.25
    assert kc.last3 == 195.0
    assert kc.last1 == 145.0
    assert kc.home == 212.5        # weeks 1 and 5; the neutral site is not home
    assert kc.away == 220.0        # the neutral site and LAC


def test_points_from_games(season_data):
    stats = build(season_data)
    assert stats.value("points_per_game", "KC").season == 21.0
    assert stats.value("opponent_points_per_game", "KC").season == 19.25


def test_first_quarter_skips_games_missing_from_play_by_play(season_data):
    stats = build(season_data)
    assert stats.value("q1_points_per_game", "KC").season == round(10 / 3, 3)
    assert stats.value("opponent_q1_points_per_game", "KC").season == round(13 / 3, 3)
    assert stats.value("q1_points_per_game", "KC").last1 == 3.0


def test_sacks_and_defensive_touchdowns(season_data):
    stats = build(season_data)
    assert stats.value("sacks_per_game", "KC").season == 0.75             # DEN's sacks suffered
    assert stats.value("opponent_sacks_per_game", "KC").season == 0.5     # KC's own
    assert stats.value("defensive_tds_per_game", "KC").season == 0.25     # incl. fumble return
    assert stats.value("opponent_defensive_tds_per_game", "KC").season == 0.5
    assert stats.value("defensive_tds_per_game", "DEN").season == 2.0


def test_prev_season_includes_playoffs(season_data):
    stats = build(season_data)
    kc = stats.value("rushing_yards_per_game", "KC")
    assert kc.prev_season == 50.0
    assert kc.prev_rank == 1
    assert stats.value("rushing_yards_per_game", "BUF").prev_rank == 2


def test_competition_ranks_with_ties(season_data):
    table = build(season_data).stat("passing_yards_per_game")
    assert (table["KC"].rank, table["KC"].tied, table["KC"].pct) == (1, False, 1.0)
    assert (table["BUF"].rank, table["BUF"].tied, table["BUF"].pct) == (2, True, round(30 / 31, 4))
    # Lower is better: DEN (3 in one game) is last, KC (2 in four) next.
    sacked = build(season_data).stat("opponent_sacks_per_game")
    assert (sacked["DEN"].rank, sacked["KC"].rank, sacked["BUF"].rank) == (32, 31, 1)


def test_ranks_use_last_season_until_every_team_has_played(season_data):
    kc_only = [r for r in season_data["cur_weeks"] if r["game_id"] == "2026_01_DEN_KC"]
    for weeks in ([], kc_only):
        table = build(season_data, cur_weeks=weeks).stat("rushing_yards_per_game")
        assert table["KC"].rank == 1 and table["BUF"].rank == 2
    preseason = build(season_data, cur_weeks=[]).value("passing_yards_per_game", "KC")
    assert preseason.season is None and preseason.home is None


def test_missing_team_last_season_raises(season_data):
    prev = [r for r in season_data["prev_weeks"] if r["team"] != "KC" and r["opponent_team"] != "KC"]
    with pytest.raises(ValueError, match="KC"):
        build(season_data, prev_weeks=prev)


def test_payload_has_every_stat_and_validates(season_data, tmp_path):
    payload = stats_payload(build(season_data))
    assert [s["id"] for s in payload["stats"]] == list(STAT_ORDER)
    assert {s["source"] for s in payload["stats"]} == {
        "nflverse stats_team_week", "nflverse games", "nflverse play-by-play",
    }
    write_json(tmp_path / "stats.json", payload)
    problems = []
    validate._check_stats(tmp_path, 2026, problems)
    assert problems == []


def _gzipped_csv(header, rows):
    buffer = io.BytesIO()
    with gzip.open(buffer, "wt", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    return buffer.getvalue()


def test_parse_q1_scores_takes_the_last_first_quarter_play():
    header = ["play_id", "game_id", "home_team", "qtr", "total_home_score", "total_away_score", "desc"]
    raw = _gzipped_csv(header, [
        [1, "g1", "KC", "1", "0", "0", "kickoff"],
        [2, "g1", "KC", "1", "7", "0", "TD"],
        [3, "g1", "KC", "1", "7", "3", "END QUARTER 1"],
        [4, "g1", "KC", "2", "14", "3", "TD"],
        [5, "g2", "BUF", "1", "", "", "no score yet"],
    ])
    assert nflverse.parse_q1_scores(raw) == {"g1": (7.0, 3.0)}


def test_parse_q1_scores_fails_loudly_on_a_moved_schema():
    raw = _gzipped_csv(["game_id", "qtr"], [["g1", "1"]])
    with pytest.raises(nflverse.DatasetError, match="total_home_score"):
        nflverse.parse_q1_scores(raw)
