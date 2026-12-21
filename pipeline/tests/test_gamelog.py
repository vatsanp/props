"""The per-player game logs props.json carries for the app's game-log screen."""

from __future__ import annotations

from props.transform import gamelog

from test_props import week_row


def _game(week, home, away, home_score, away_score, season=2026, game_type="REG"):
    return {"season": str(season), "game_type": game_type, "week": str(week),
            "home_team": home, "away_team": away,
            "home_score": "" if home_score is None else str(home_score),
            "away_score": "" if away_score is None else str(away_score)}


def _card(pid="00-0000001", name="Test Player", team="KC", position="TE"):
    return {"player": {"id": pid, "name": name, "team": team}, "position": position}


GAMES = [
    _game(1, "KC", "DEN", 27, 20),
    _game(2, "LV", "KC", 24, 17),
    _game(3, "KC", "LAC", 10, 10),
    _game(4, "KC", "BUF", None, None),  # not played yet
]


def _rows(weeks, **kw):
    # The opponent's own row keeps each week's stats "published".
    out = [week_row(week=w, **kw) for w in weeks]
    out += [week_row(week=w, player_id="00-other", player_display_name="Teammate") for w in (1, 2, 3)]
    return out


def test_columns_by_position_with_stats_aligned():
    rows = _rows([1], targets=8, receptions=6, receiving_yards=71, receiving_tds=1)
    logs = gamelog.build(rows, GAMES, [], [], [_card()], 2026)
    log = logs["00-0000001"]
    assert log["columns"] == list(gamelog.COLUMNS["TE"])
    assert log["games"][0]["stats"][:4] == [8.0, 6.0, 71.0, 1.0]
    assert log["name"] == "Test Player" and log["position"] == "TE" and log["team"] == "KC"


def test_opponent_home_and_result_from_the_schedule():
    rows = _rows([1, 2, 3])
    games = gamelog.build(rows, GAMES, [], [], [_card()], 2026)["00-0000001"]["games"]
    assert [(g["week"], g["opponent"], g["home"], g["result"]) for g in games] == [
        (1, "DEN", True, "W 27-20"),
        (2, "LV", False, "L 17-24"),
        (3, "LAC", True, "T 10-10"),
    ]


def test_a_missed_game_reads_as_did_not_play():
    games = gamelog.build(_rows([1, 3]), GAMES, [], [], [_card()], 2026)["00-0000001"]["games"]
    missed = games[1]
    assert missed == {"week": 2, "team": "KC", "opponent": "LV", "home": False,
                      "result": "L 17-24", "played": False}
    assert [g["week"] for g in games] == [1, 2, 3], "sorted, and week 4 is not played yet"


def test_a_finished_game_without_published_stats_is_not_a_missed_one():
    rows = [week_row(week=1)]  # nobody on KC has a week-2 or week-3 row yet
    games = gamelog.build(rows, GAMES, [], [], [_card()], 2026)["00-0000001"]["games"]
    assert [g["week"] for g in games] == [1]


def test_a_trade_keeps_each_rows_team():
    rows = [week_row(week=1, team="DEN", opponent_team="KC"), week_row(week=2, team="KC", opponent_team="LV")]
    rows.append(week_row(week=3, player_id="00-other"))
    games = gamelog.build(rows, GAMES, [], [], [_card()], 2026)["00-0000001"]["games"]
    assert [(g["week"], g["team"], g["opponent"]) for g in games[:2]] == [(1, "DEN", "KC"), (2, "KC", "LV")]
    assert games[2]["played"] is False


def test_only_this_seasons_regular_season():
    rows = _rows([1]) + [week_row(week=19, season_type="POST"), week_row(week=2, season=2025)]
    games = [*GAMES, _game(19, "KC", "BUF", 30, 20, game_type="DIV")]
    log = gamelog.build(rows, games, [], [], [_card()], 2026)["00-0000001"]["games"]
    played = [g["week"] for g in log if g.get("played") is not False]
    assert played == [1]


def test_snap_share_or_null_without_snap_data():
    snaps = [{"game_type": "REG", "week": "1", "offense_pct": "0.82", "pfr_player_id": "TestPl00",
              "team": "KC", "player": "Test Player"}]
    rosters = [{"pfr_id": "TestPl00", "gsis_id": "00-0000001"}]
    games = gamelog.build(_rows([1, 3]), GAMES, snaps, rosters, [_card()], 2026)["00-0000001"]["games"]
    assert games[0]["snap_pct"] == 0.82
    assert games[2]["snap_pct"] is None


def test_one_entry_per_carded_player():
    cards = [_card(), _card(), _card(pid="00-0000002", name="Back", position="RB")]
    rows = _rows([1]) + [week_row(week=1, player_id="00-0000002", position="RB", carries=15)]
    logs = gamelog.build(rows, GAMES, [], [], cards, 2026)
    assert sorted(logs) == ["00-0000001", "00-0000002"]
    assert logs["00-0000002"]["columns"][0] == "carries"
    assert logs["00-0000002"]["games"][0]["stats"][0] == 15.0


def test_every_market_a_position_has_finds_its_columns_in_the_log():
    from props.markets import MARKETS

    for market in MARKETS.values():
        assert set(market.columns) <= set(gamelog.COLUMNS[market.position]), market.id
