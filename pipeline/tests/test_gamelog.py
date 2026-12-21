"""players.json: every skill player's season, for the Explore tab and profiles."""

from __future__ import annotations

import json

from props import emit, validate
from props.transform import gamelog

from test_props import week_row


def _game(week, home, away, home_score, away_score, season=2026, game_type="REG"):
    return {"season": str(season), "game_type": game_type, "week": str(week),
            "home_team": home, "away_team": away,
            "home_score": "" if home_score is None else str(home_score),
            "away_score": "" if away_score is None else str(away_score)}


def _usage(*entries):
    teams: dict = {}
    for entry in entries:
        teams.setdefault(entry["team"], {}).setdefault(entry["position"], []).append(entry)
    return {"teams": teams}


def _entry(pid="00-0000001", name="Test Player", team="KC", position="TE", status="active"):
    return {"id": pid, "name": name, "team": team, "position": position, "status": status,
            "snap_share": {"season": 0.8, "recent": 0.8, "games": 3}}


GAMES = [
    _game(1, "KC", "DEN", 27, 20),
    _game(2, "LV", "KC", 24, 17),
    _game(3, "KC", "LAC", 10, 10),
    _game(4, "KC", "BUF", None, None),  # not played yet
]


def _rows(weeks, **kw):
    # A teammate's rows keep each week's stats "published".
    out = [week_row(week=w, **kw) for w in weeks]
    out += [week_row(week=w, player_id="00-other", player_display_name="Teammate", targets=4)
            for w in (1, 2, 3)]
    return out


def _player(payload, pid="00-0000001"):
    return next(p for p in payload["players"] if p["id"] == pid)


def test_every_usage_player_with_columns_per_position():
    usage = _usage(_entry(), _entry(pid="00-0000002", name="Back", position="RB"))
    rows = _rows([1], targets=8, receptions=6, receiving_yards=71, receiving_tds=1)
    rows.append(week_row(week=1, player_id="00-0000002", position="RB", carries=15))
    payload = gamelog.build(usage, rows, GAMES, [], [], 2026)
    assert sorted(p["id"] for p in payload["players"]) == ["00-0000001", "00-0000002"]
    assert payload["columns"]["TE"] == list(gamelog.COLUMNS["TE"])
    assert _player(payload)["games"][0][5][:4] == [8.0, 6.0, 71.0, 1.0]
    assert _player(payload, "00-0000002")["games"][0][5][0] == 15.0
    te = _player(payload)
    assert (te["name"], te["team"], te["position"], te["status"]) == ("Test Player", "KC", "TE", "active")


def test_game_rows_carry_opponent_home_and_result():
    payload = gamelog.build(_usage(_entry()), _rows([1, 2, 3]), GAMES, [], [], 2026)
    assert [g[:4] for g in _player(payload)["games"]] == [
        [1, "DEN", True, "W 27-20"],
        [2, "LV", False, "L 17-24"],
        [3, "LAC", True, "T 10-10"],
    ]


def test_a_missed_game_has_null_stats_and_unfinished_games_are_left_out():
    games = gamelog.build(_usage(_entry()), _rows([1, 3]), GAMES, [], [], 2026)
    log = _player(games)["games"]
    assert log[1] == [2, "LV", False, "L 17-24", None, None, None]
    assert [g[0] for g in log] == [1, 2, 3], "sorted, and week 4 is not played yet"


def test_a_finished_game_without_published_stats_is_not_a_missed_one():
    payload = gamelog.build(_usage(_entry()), [week_row(week=1)], GAMES, [], [], 2026)
    assert [g[0] for g in _player(payload)["games"]] == [1]


def test_a_trade_marks_the_old_team_only():
    rows = [week_row(week=1, team="DEN", opponent_team="KC"), week_row(week=2, team="KC", opponent_team="LV")]
    rows.append(week_row(week=3, player_id="00-other"))
    log = _player(gamelog.build(_usage(_entry()), rows, GAMES, [], [], 2026))["games"]
    assert [(g[0], g[1], g[6]) for g in log[:2]] == [(1, "KC", "DEN"), (2, "LV", None)]
    assert log[2][5] is None, "week 3: KC played, he did not"


def test_only_this_seasons_regular_season():
    rows = _rows([1]) + [week_row(week=19, season_type="POST"), week_row(week=2, season=2025)]
    games = [*GAMES, _game(19, "KC", "BUF", 30, 20, game_type="DIV")]
    log = _player(gamelog.build(_usage(_entry()), rows, games, [], [], 2026))["games"]
    assert [g[0] for g in log if g[5] is not None] == [1]


def test_snap_share_or_null_without_snap_data():
    snaps = [{"game_type": "REG", "week": "1", "offense_pct": "0.82", "pfr_player_id": "TestPl00",
              "team": "KC", "player": "Test Player"}]
    rosters = [{"pfr_id": "TestPl00", "gsis_id": "00-0000001"}]
    log = _player(gamelog.build(_usage(_entry()), _rows([1, 3]), GAMES, snaps, rosters, 2026))["games"]
    assert log[0][4] == 0.82
    assert log[2][4] is None


def test_shares_are_of_the_whole_teams_targets_in_his_games():
    rows = _rows([1, 3], targets=6)  # teammate has 4 targets each week
    payload = gamelog.build(_usage(_entry()), rows, GAMES, [], [], 2026)
    assert _player(payload)["shares"] == {"targets": 0.6, "carries": 0.0}


def test_every_market_a_position_has_finds_its_columns_in_the_log():
    from props.markets import MARKETS

    for market in MARKETS.values():
        assert set(market.columns) <= set(gamelog.COLUMNS[market.position]), market.id


def test_compact_write_has_no_indentation(tmp_path):
    path = tmp_path / "players.json"
    assert emit.write_json(path, {"a": [1, 2]}, compact=True)
    assert path.read_text() == '{"a":[1,2]}\n'


def _validate(tmp_path, payload, cards=()):
    (tmp_path / "players.json").write_text(json.dumps(payload))
    if cards:
        (tmp_path / "props.json").write_text(json.dumps({"recommendations": list(cards)}))
    problems = []
    validate._check_players(tmp_path, problems, min_players=1)
    return problems


def _good():
    return gamelog.build(_usage(_entry()), _rows([1, 3]), GAMES, [], [], 2026)


def test_validation_passes_a_good_payload(tmp_path):
    card = {"player": {"id": "00-0000001", "name": "Test Player"}}
    assert _validate(tmp_path, _good(), [card]) == []


def test_validation_catches_a_carded_player_without_a_profile(tmp_path):
    card = {"player": {"id": "00-9999999", "name": "Nobody"}}
    assert any("no profile" in p for p in _validate(tmp_path, _good(), [card]))


def test_validation_catches_a_short_row_and_mismatched_stats(tmp_path):
    payload = _good()
    payload["players"][0]["games"][0] = payload["players"][0]["games"][0][:6]
    payload["players"][0]["games"][2][5] = [1.0]
    problems = _validate(tmp_path, payload)
    assert any("game row" in p for p in problems)
    assert any("1 stats for 7 columns" in p for p in problems)


def test_validation_catches_duplicate_ids_and_too_few_players(tmp_path):
    payload = _good()
    payload["players"].append(dict(payload["players"][0]))
    assert any("duplicate ids" in p for p in _validate(tmp_path, payload))
    (tmp_path / "players.json").write_text(json.dumps(_good()))
    problems = []
    validate._check_players(tmp_path, problems)
    assert any("only 1 players" in p for p in problems)
