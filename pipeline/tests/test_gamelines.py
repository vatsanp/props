"""The game model's pieces, and the gamelines.json payload."""

import csv
import gzip
import io
import json

import pytest

from props import validate
from props.sources import nflverse
from props.transform import gamelines as gl


def _gzipped_csv(header, rows):
    buffer = io.BytesIO()
    with gzip.open(buffer, "wt", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    return buffer.getvalue()


PBP_HEADER = ["game_id", "home_team", "qtr", "total_home_score", "total_away_score", "posteam", "defteam",
              "epa", "success", "pass", "rush", "qb_dropback", "passer_id", "rusher_id", "qb_epa", "wp"]


def test_parse_pbp_aggregates_plays_and_quarterbacks():
    raw = _gzipped_csv(PBP_HEADER, [
        # pass, dropback by QB1, wp in range
        ["g1", "KC", "1", "0", "0", "KC", "BUF", "0.5", "1", "1", "0", "1", "QB1", "", "0.0", "0.5"],
        # scramble: a dropback credited to the rusher
        ["g1", "KC", "1", "0", "0", "KC", "BUF", "1.0", "1", "0", "1", "1", "", "QB1", "1.0", "0.95"],
        # designed run
        ["g1", "KC", "1", "7", "0", "KC", "BUF", "-0.5", "0", "0", "1", "0", "", "RB1", "", "0.6"],
        # no EPA: skipped; kickoff (neither pass nor rush): skipped
        ["g1", "KC", "2", "7", "0", "BUF", "KC", "", "0", "1", "0", "1", "QB2", "", "", "0.4"],
        ["g1", "KC", "2", "7", "0", "BUF", "KC", "0.3", "0", "0", "0", "0", "", "", "", "0.4"],
    ])
    summary = nflverse.parse_pbp(raw)
    assert summary.q1 == {"g1": (7.0, 0.0)}
    kc = summary.team_games[("g1", "KC")]
    assert kc["plays"] == 3 and kc["epa"] == pytest.approx(1.0)
    assert kc["pass_plays"] == 1 and kc["rush_plays"] == 2
    assert kc["wp_plays"] == 2 and kc["success"] == 2
    assert ("g1", "BUF") not in summary.team_games
    # qb_epa of exactly 0 is kept, not replaced by the play's EPA.
    assert summary.qbs[("g1", "QB1")] == {"team": "KC", "dropbacks": 2, "epa": pytest.approx(1.0)}


def _tg(week, team, opp, off_epa, allowed_epa, gid=None):
    stats = lambda e: {"epa": e, "success": 0.45, "pass": e, "rush": e, "wp": e, "plays": 60.0}  # noqa: E731
    return gl.TeamGame(2026, week, gid or f"2026_{week:02d}_{team}_{opp}", f"2026-09-{week:02d}",
                       team, opp, True, stats(off_epa), stats(allowed_epa), 20.0, 20.0)


def test_rate_credits_an_offense_for_the_defenses_it_faced():
    # KC and BUF post the same raw offense, but KC did it against DEN's
    # stingy defense and BUF against LV's leaky one.
    games = [
        _tg(1, "KC", "DEN", 0.1, 0.0), _tg(1, "DEN", "KC", 0.0, 0.1),
        _tg(1, "BUF", "LV", 0.1, 0.0), _tg(1, "LV", "BUF", 0.0, 0.1),
        _tg(2, "DEN", "LV", 0.0, -0.3), _tg(2, "LV", "DEN", -0.3, 0.0),
        _tg(2, "KC", "BUF", 0.0, 0.0), _tg(2, "BUF", "KC", 0.0, 0.0),
    ]
    teams = ["KC", "BUF", "DEN", "LV"]
    raw = gl.rate(games, None, gl.RatingParams(adjust_rounds=0), teams)
    adjusted = gl.rate(games, None, gl.RatingParams(adjust_rounds=3), teams)
    assert raw["KC"]["epa"][0] == pytest.approx(raw["BUF"]["epa"][0])
    assert adjusted["KC"]["epa"][0] > adjusted["BUF"]["epa"][0]


def test_rate_blends_last_season_regressed_toward_average():
    prior = {"KC": {m: (0.2, 0.0) for m in gl.METRICS}, "BUF": {m: (0.0, 0.0) for m in gl.METRICS}}
    params = gl.RatingParams(prior_games=4.0, regress=0.5, adjust_rounds=0)
    ratings = gl.rate([], prior, params, ["KC", "BUF"])
    # League mean 0.1; KC keeps half its 0.1 edge.
    assert ratings["KC"]["epa"][0] == pytest.approx(0.15)


def _qb_book():
    book = gl.QbBook()
    # QB1 has been great over 300 dropbacks; QB2 has 30, poor.
    book.by_qb = {"QB1": [(2026, w, 100, 20.0) for w in (1, 2, 3)],
                  "QB2": [(2026, 3, 30, -9.0)]}
    for w in (1, 2, 3):
        book.by_team_game[(f"2026_{w:02d}_KC_DEN", "KC")] = {"QB1": 100}
    return book


def test_qb_adjustment_is_negative_for_a_backup_and_zero_for_the_usual_starter():
    book = _qb_book()
    history = [_tg(w, "KC", "DEN", 0.1, 0.0, gid=f"2026_{w:02d}_KC_DEN") for w in (1, 2, 3)]
    params = gl.RatingParams()
    usual = gl.qb_adjustment(book, "KC", "QB1", history, [], 2026, 4, params, 300.0, -0.1)
    backup = gl.qb_adjustment(book, "KC", "QB2", history, [], 2026, 4, params, 300.0, -0.1)
    assert usual == pytest.approx(0.0)
    assert backup < -0.1
    assert gl.qb_adjustment(book, "KC", None, history, [], 2026, 4, params, 300.0, -0.1) == 0.0


def test_injury_starters_need_two_of_the_last_three_games():
    snaps = [{"season": "2026", "week": str(w), "team": "KC", "player": name,
              "offense_pct": str(pct), "defense_pct": "0"}
             for name, pcts in {"Joe Thuney": (0.9, 0.95, 1.0), "Spare Guard": (0.2, 0.7, 0.1),
                                "Hurt Receiver": (0.8, 0.0, 0.9)}.items()
             for w, pct in zip((13, 14, 15), pcts)]
    report = [{"season": "2026", "week": "16", "team": "KC", "full_name": name, "position": pos, "report_status": st}
              for name, pos, st in (("Joe Thuney", "G", "Out"), ("Spare Guard", "G", "Out"),
                                    ("Hurt Receiver", "WR", "Doubtful"), ("Kicker Guy", "K", "Out"))]
    report.append({"season": "2026", "week": "16", "team": "KC", "full_name": "Q Player",
                   "position": "WR", "report_status": "Questionable"})
    book = gl.InjuryBook.build(snaps, report)
    starters = book.starters(2026, 16, "KC")
    assert [p["name"] for p in starters] == ["Joe Thuney", "Hurt Receiver"]
    assert book.starters_out(2026, 16, "KC") == {"ol": 1, "skill": 1, "front": 0, "secondary": 0}


def _flat(value):
    return {m: (value, value) for m in gl.METRICS}


def test_game_features_weather_counts_only_outdoors():
    common = dict(home_rating=_flat(0.0), away_rating=_flat(0.0), neutral=False, home_rest=7, away_rest=14,
                  div_game=False, qb_home=0.0, qb_away=0.0,
                  out_home=dict.fromkeys(gl.UNITS, 0), out_away=dict.fromkeys(gl.UNITS, 0))
    outside = gl.game_features(**common, outdoor=True, wind_mph=18, temp_f=25)
    inside = gl.game_features(**common, outdoor=False, wind_mph=18, temp_f=25)
    assert (outside["wind"], outside["cold"], outside["dome"]) == (8.0, 15.0, 0.0)
    assert (inside["wind"], inside["cold"], inside["dome"]) == (0.0, 0.0, 1.0)
    assert outside["rest"] == -7.0 and outside["bye"] == -1.0 and outside["hfa"] == 1.0


@pytest.mark.parametrize("spread, expected", [
    (8.0, {"home": True, "line": -2.0, "from": -8.0}),     # home favored by 8: tease to -2
    (-7.5, {"home": False, "line": -1.5, "from": -7.5}),   # away favored by 7.5
    (2.5, {"home": False, "line": 8.5, "from": 2.5}),      # away dog +2.5 to +8.5
    (-1.5, {"home": True, "line": 7.5, "from": 1.5}),      # home dog +1.5 to +7.5
    (3.0, None), (7.0, None), (9.0, None), (None, None),
])
def test_teaser_leg_only_crosses_three_and_seven(spread, expected):
    assert gl.teaser_leg(spread) == expected


def test_no_vig_removes_the_margin():
    assert gl.no_vig(-110, -110) == pytest.approx(0.5)
    p, q = gl.no_vig(-200, 170), gl.no_vig(170, -200)
    assert p + q == pytest.approx(1.0) and 0.64 < p < 0.66
    assert gl.expected_value(0.5, 100) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# The payload

TEAMS = ["KC", "BUF", "DEN", "LV"]


def _game_row(gid, season, week, home, away, home_score="", away_score="", **extra):
    row = {"game_id": gid, "season": str(season), "week": str(week), "gameday": f"{season}-10-{week:02d}",
           "home_team": home, "away_team": away, "home_score": str(home_score), "away_score": str(away_score),
           "location": "Home", "home_rest": "7", "away_rest": "7", "roof": "outdoors", "wind": "", "temp": "",
           "home_qb_id": f"{home}_QB", "away_qb_id": f"{away}_QB",
           "home_qb_name": f"{home} Starter", "away_qb_name": f"{away} Starter"}
    row.update(extra)
    return row


@pytest.fixture()
def league():
    games, pbp = [], {2025: nflverse.PbpSummary(), 2026: nflverse.PbpSummary()}
    strength = {"KC": 0.15, "BUF": 0.1, "DEN": -0.05, "LV": -0.1}
    for season in (2025, 2026):
        for week, pairs in enumerate([(("KC", "BUF"), ("DEN", "LV")), (("BUF", "DEN"), ("LV", "KC")),
                                      (("KC", "DEN"), ("BUF", "LV"))], start=1):
            for home, away in pairs:
                gid = f"{season}_{week:02d}_{away}_{home}"
                games.append(_game_row(gid, season, week, home, away, 24, 20))
                for team, opp in ((home, away), (away, home)):
                    e = strength[team] - strength[opp] / 2
                    pbp[season].team_games[(gid, team)] = {
                        "plays": 60.0, "epa": 60 * e, "success": 27.0, "pass_plays": 35.0, "pass_epa": 35 * e,
                        "rush_plays": 25.0, "rush_epa": 25 * e, "wp_plays": 50.0, "wp_epa": 50 * e,
                        "wp_success": 22.0}
                    pbp[season].qbs[(gid, f"{team}_QB")] = {"team": team, "dropbacks": 38, "epa": 38 * e}
    games.append(_game_row("2026_04_BUF_KC", 2026, 4, "KC", "BUF", spread_line="8.0", total_line="48.5",
                           home_moneyline="-400", away_moneyline="310", home_spread_odds="-110",
                           away_spread_odds="-110", over_odds="-105", under_odds="-115",
                           home_qb_id="BACKUP", home_qb_name="Backup Guy"))
    games.append(_game_row("2026_04_LV_DEN", 2026, 4, "DEN", "LV", spread_line="3.0", total_line="41.5",
                           home_moneyline="-160", away_moneyline="135"))
    schedule = {"season": 2026, "current_week": 4, "games": [
        {"id": "2026_04_BUF_KC", "week": 4, "kickoff": "2026-10-04T17:00:00Z", "status": "scheduled",
         "home": "KC", "away": "BUF", "neutral": False, "div_game": False, "home_score": None, "away_score": None,
         "weather": {"wind_mph": 20.0, "temp_f": 30.0, "roof": "outdoor"}},
        {"id": "2026_04_LV_DEN", "week": 4, "kickoff": "2026-10-04T20:00:00Z", "status": "scheduled",
         "home": "DEN", "away": "LV", "neutral": False, "div_game": True, "home_score": None, "away_score": None,
         "weather": {"roof": "dome"}},
    ]}
    return games, pbp, schedule


def _build(league):
    games, pbp, schedule = league
    return gl.build(games, pbp, [], [], schedule, 2026, 4)


def test_payload_has_market_chances_and_teaser_legs(league):
    payload = _build(league)
    kc, den = payload["games"]
    assert kc["id"] == "2026_04_BUF_KC"
    assert kc["chances"]["home_win"] + kc["chances"]["away_win"] == pytest.approx(1.0, abs=0.002)
    assert kc["chances"]["home_cover"] == pytest.approx(0.5)
    assert (kc["market"]["home_team_total"], kc["market"]["away_team_total"]) == (28.25, 20.25)
    assert kc["teaser"] == {"team": "KC", "line": -2.0, "from": -8.0}
    assert den["teaser"] is None
    # No spread prices posted: no cover chances rather than invented ones.
    assert den["chances"]["home_cover"] is None and den["chances"]["home_win"] is not None
    assert payload["teaser"]["hit_rate"] == gl.GAME_MODEL["teaser"]["hit_rate"]


def test_model_explains_backup_qb_and_weather(league):
    kc, den = _build(league)["games"]
    assert kc["qbs"]["home"]["name"] == "Backup Guy" and kc["qbs"]["home"]["points"] < 0
    assert den["qbs"]["home"]["points"] == pytest.approx(0.0)
    weather = {f["label"]: f["points"] for f in kc["model"]["total_factors"]}
    assert weather["Weather"] < 0 and weather["Indoors"] == 0
    dome = {f["label"]: f["points"] for f in den["model"]["total_factors"]}
    assert dome["Weather"] == 0 and dome["Indoors"] > 0
    for game in (kc, den):
        spread_sum = sum(f["points"] for f in game["model"]["spread_factors"])
        assert spread_sum == pytest.approx(game["model"]["spread"], abs=0.3)
        assert game["model"]["home_points"] + game["model"]["away_points"] == pytest.approx(game["model"]["total"], abs=0.11)


def test_no_week_means_no_games(league):
    games, pbp, schedule = league
    assert gl.build(games, pbp, [], [], schedule, 2026, None)["games"] == []


def _write(tmp_path, payload, schedule):
    (tmp_path / "gamelines.json").write_text(json.dumps(payload))
    (tmp_path / "schedule.json").write_text(json.dumps(schedule))


def test_validation_accepts_the_payload_and_catches_problems(league, tmp_path):
    payload = _build(league)
    _write(tmp_path, payload, league[2])
    problems = []
    validate._check_gamelines(tmp_path, problems)
    assert problems == []

    payload["games"][0]["chances"]["away_win"] = 0.9
    payload["games"][0]["market"]["home_team_total"] = 40.0
    payload["games"][0]["teaser"] = {"team": "NYJ", "line": 2.0, "from": 8.0}
    payload["games"].pop()
    _write(tmp_path, payload, league[2])
    validate._check_gamelines(tmp_path, problems)
    text = "\n".join(problems)
    for expected in ("missing ['2026_04_LV_DEN']", "home_win/away_win", "team totals", "teaser leg"):
        assert expected in text
