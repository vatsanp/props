"""The track record: snapshots at kickoff, grading after the game."""

from __future__ import annotations

import datetime as dt
import json

from props import results, validate

KICKOFF = "2026-12-13T18:00:00Z"
BEFORE = dt.datetime(2026, 12, 13, 17, 30, tzinfo=dt.timezone.utc)
AFTER = dt.datetime(2026, 12, 13, 18, 30, tzinfo=dt.timezone.utc)


def card(player="Travis Kelce", pid="te1", market="te_receiving_yards", game="2026_15_KC_DEN",
         kickoff=KICKOFF, per_game=60.0):
    return {
        "id": f"{game}~{market}~{pid}",
        "game_id": game,
        "week": 15,
        "kickoff": kickoff,
        "market": market,
        "player": {"id": pid, "name": player, "team": "KC", "per_game": per_game},
        "defense": {"team": "DEN"},
        "projection": 66.0,
        "score": 0.9,
        "rationale": "long text the record does not need",
    }


def picks(*cards):
    return {
        "weights": {"softness": 0.45, "usage": 0.35, "confidence": 0.2},
        "line_weight": 0.2,
        "line_model": {"fair_ceiling": 0.8},
        "recommendations": list(cards),
    }


def odds(quotes=None, fetched_at="2026-12-13T16:30:00Z"):
    return {
        "events": {
            "e1": {
                "home": "Denver Broncos",
                "away": "Kansas City Chiefs",
                "commence": KICKOFF,
                "fetched_at": fetched_at,
                "books": quotes if quotes is not None else {
                    "fanduel": {"player_reception_yds": {"Travis Kelce": [54.5, -115, -105]}},
                    "draftkings": {"player_reception_yds": {"T. Kelce": [55.5, -110, -110]}},
                },
            }
        }
    }


def fresh():
    return {"season": 2026, "weeks": {}}


def entries(record, week="15"):
    return record["weeks"][week]["cards"]


# --------------------------------------------------------------------------
# snapshot


def test_an_upcoming_card_is_frozen_with_every_books_quote():
    record = results.snapshot(fresh(), picks(card()), odds(), BEFORE)
    entry = entries(record)[card()["id"]]
    assert entry["quotes"] == {"draftkings": [55.5, -110, -110], "fanduel": [54.5, -115, -105]}
    assert entry["quotes_at"] == "2026-12-13T16:30:00Z"
    assert entry["result"] == {"status": "pending", "actual": None}
    assert "rationale" not in entry["card"]
    assert record["weeks"]["15"]["line_model"] == {"fair_ceiling": 0.8}


def test_the_last_snapshot_before_kickoff_wins():
    record = results.snapshot(fresh(), picks(card(per_game=50.0)), odds(), BEFORE)
    record = results.snapshot(record, picks(card(per_game=60.0)), odds(), BEFORE)
    assert entries(record)[card()["id"]]["card"]["player"]["per_game"] == 60.0


def test_a_game_under_way_is_never_touched():
    record = results.snapshot(fresh(), picks(card(per_game=50.0)), odds(), BEFORE)
    record = results.snapshot(record, picks(card(per_game=99.0)), None, AFTER)
    assert entries(record)[card()["id"]]["card"]["player"]["per_game"] == 50.0


def test_a_card_that_dropped_out_before_kickoff_goes():
    other = card(player="Rashee Rice", pid="wr1", market="wr_receiving_yards")
    record = results.snapshot(fresh(), picks(card(), other), odds(), BEFORE)
    record = results.snapshot(record, picks(card()), odds(), BEFORE)
    assert list(entries(record)) == [card()["id"]]


def test_quotes_are_kept_when_the_worker_has_nothing():
    record = results.snapshot(fresh(), picks(card()), odds(), BEFORE)
    record = results.snapshot(record, picks(card()), None, BEFORE)
    assert entries(record)[card()["id"]]["quotes"]["fanduel"] == [54.5, -115, -105]


def test_an_unchanged_snapshot_keeps_its_timestamp():
    record = results.snapshot(fresh(), picks(card()), odds(), BEFORE)
    first = entries(record)[card()["id"]]["snapshot_at"]
    record = results.snapshot(record, picks(card()), odds(), BEFORE + dt.timedelta(minutes=20))
    assert entries(record)[card()["id"]]["snapshot_at"] == first


def test_no_quotes_for_another_game_or_a_player_no_book_lists():
    rematch = card(kickoff="2026-12-27T18:00:00Z", game="2026_17_KC_DEN")
    record = results.snapshot(fresh(), picks(rematch), odds(), BEFORE)
    assert record["weeks"]["15"]["cards"][rematch["id"]]["quotes"] == {}
    nobody = card(player="Noah Gray", pid="te2")
    record = results.snapshot(fresh(), picks(nobody), odds(), BEFORE)
    assert entries(record)[nobody["id"]]["quotes"] == {}


# --------------------------------------------------------------------------
# name matching: the same cases as app/src/domain/__tests__/odds.test.ts


def test_names_match_like_the_app():
    n = results.normalize_name
    assert n("A.J. Brown") == n("AJ Brown")
    assert n("Amon-Ra St. Brown") == n("Amon-Ra St Brown")
    assert n("Kenneth Walker III") == "kenneth walker"
    assert n("Marvin Harrison Jr.") == "marvin harrison"
    assert n("Ja’Marr Chase") == n("Ja'Marr Chase")
    two = {"Josh Downs": [50.5, -110, -110], "Jalen Downs": [10.5, -110, -110]}
    assert results.find_quote(two, "J. Downs") is None
    assert results.find_quote({"Josh Downs": [50.5, -110, -110]}, "J. Downs") == [50.5, -110, -110]
    assert results.find_quote({"Josh Downs": [50.5, -110, -110]}, "Tyler Downs") is None


# --------------------------------------------------------------------------
# grade


def game(final=True, game_id="2026_15_KC_DEN"):
    return {"game_id": game_id, "home_score": "24" if final else "", "away_score": "21" if final else ""}


def row(pid="te1", game_id="2026_15_KC_DEN", **stats):
    base = {"player_id": pid, "player_display_name": "Travis Kelce", "team": "KC",
            "game_id": game_id, "receiving_yards": "0", "rushing_tds": "0", "receiving_tds": "0"}
    base.update({k: str(v) for k, v in stats.items()})
    return base


def _snapshotted(*cards):
    return results.snapshot(fresh(), picks(*cards), odds(), BEFORE)


def test_a_final_game_is_graded_from_his_row():
    record = results.grade(_snapshotted(card()), [row(receiving_yards=63)], [game()])
    assert entries(record)[card()["id"]]["result"] == {"status": "final", "actual": 63.0}


def test_a_zero_stat_row_is_a_zero_not_a_void():
    record = results.grade(_snapshotted(card()), [row(), row(pid="other")], [game()])
    assert entries(record)[card()["id"]]["result"] == {"status": "final", "actual": 0.0}


def test_no_row_means_he_did_not_play():
    record = results.grade(_snapshotted(card()), [row(pid="someone else")], [game()])
    assert entries(record)[card()["id"]]["result"]["status"] == "void"


def test_unpublished_or_unfinished_games_stay_pending():
    record = results.grade(_snapshotted(card()), [], [game()])
    assert entries(record)[card()["id"]]["result"]["status"] == "pending"
    record = results.grade(_snapshotted(card()), [row(receiving_yards=63)], [game(final=False)])
    assert entries(record)[card()["id"]]["result"]["status"] == "pending"


def test_anytime_td_sums_rushing_and_receiving():
    td = card(market="te_anytime_td")
    record = results.grade(_snapshotted(td), [row(rushing_tds=1, receiving_tds=1)], [game()])
    assert entries(record)[td["id"]]["result"]["actual"] == 2.0


def test_matches_by_name_and_team_without_an_id():
    nameless = card(pid=None)
    nameless["id"] = "2026_15_KC_DEN~te_receiving_yards~Travis-Kelce"
    record = results.grade(_snapshotted(nameless), [row(pid="00-1", receiving_yards=40)], [game()])
    assert entries(record)[nameless["id"]]["result"]["actual"] == 40.0


def test_graded_cards_are_not_regraded():
    record = results.grade(_snapshotted(card()), [row(receiving_yards=63)], [game()])
    record = results.grade(record, [row(receiving_yards=1)], [game()])
    assert entries(record)[card()["id"]]["result"]["actual"] == 63.0


# --------------------------------------------------------------------------
# files


def test_a_new_season_archives_the_old_record(tmp_path):
    out = tmp_path / "v1"
    out.mkdir()
    old = {"season": 2025, "weeks": {"18": {"cards": {"x": {}}}}}
    (out / "results.json").write_text(json.dumps(old))
    record = results.load(out, 2026)
    assert record == {"season": 2026, "weeks": {}}
    assert json.loads((tmp_path / "archive" / "results-2025.json").read_text()) == old
    (out / "results.json").write_text(json.dumps({"season": 2026, "weeks": {"1": {"cards": {}}}}))
    assert results.load(out, 2026)["weeks"] == {"1": {"cards": {}}}


def test_validation_catches_a_bad_record(tmp_path):
    record = _snapshotted(card())
    entry = entries(record)[card()["id"]]
    entry["result"] = {"status": "final", "actual": None}
    entry["quotes"]["fanduel"] = [54.5, -115]
    (tmp_path / "results.json").write_text(json.dumps(results.publishable(record)))
    problems: list = []
    validate._check_results(tmp_path, problems)
    assert any("final with no actual" in p for p in problems)
    assert any("fanduel quote" in p for p in problems)
    assert len(problems) == 2


def test_opening_prices_are_frozen_beside_the_current_ones():
    feed = odds()
    feed["events"]["e1"]["open"] = {
        "fanduel": {"player_reception_yds": {"Travis Kelce": [52.5, -110, -110]}},
    }
    entry = entries(results.snapshot(fresh(), picks(card()), feed, BEFORE))[card()["id"]]
    assert entry["open_quotes"] == {"fanduel": [52.5, -110, -110]}
    plain = entries(results.snapshot(fresh(), picks(card()), odds(), BEFORE))[card()["id"]]
    assert "open_quotes" not in plain, "no opener seen, no field"


def test_openers_survive_a_run_without_odds():
    feed = odds()
    feed["events"]["e1"]["open"] = {
        "fanduel": {"player_reception_yds": {"Travis Kelce": [52.5, -110, -110]}},
    }
    record = results.snapshot(fresh(), picks(card()), feed, BEFORE)
    record = results.snapshot(record, picks(card()), None, BEFORE + dt.timedelta(minutes=10))
    assert entries(record)[card()["id"]]["open_quotes"] == {"fanduel": [52.5, -110, -110]}


# --------------------------------------------------------------------------
# closing lines


def closed(quotes=None, fetched_at="2026-12-13T16:30:00Z"):
    return odds(quotes, fetched_at)


def test_a_card_frozen_without_quotes_gets_the_closing_ones():
    record = results.snapshot(fresh(), picks(card()), None, BEFORE - dt.timedelta(hours=5))
    entry = entries(record)[card()["id"]]
    assert entry["quotes"] == {}
    results.attach_closing(record, closed())
    assert entry["quotes"] == {"draftkings": [55.5, -110, -110], "fanduel": [54.5, -115, -105]}
    assert entry["quotes_at"] == "2026-12-13T16:30:00Z"
    assert entry["close_quotes"] == entry["quotes"]
    assert entry["close_at"] == "2026-12-13T16:30:00Z"


def test_a_card_with_earlier_quotes_keeps_them_beside_the_close():
    early = odds({"fanduel": {"player_reception_yds": {"Travis Kelce": [52.5, -110, -110]}}},
                 fetched_at="2026-12-13T10:00:00Z")
    record = results.snapshot(fresh(), picks(card()), early, BEFORE - dt.timedelta(hours=6))
    results.attach_closing(record, closed())
    entry = entries(record)[card()["id"]]
    assert entry["quotes"] == {"fanduel": [52.5, -110, -110]}, "the price the card was shown at"
    assert entry["close_quotes"]["fanduel"] == [54.5, -115, -105]


def test_lines_fetched_after_kickoff_are_not_closing_lines():
    record = results.snapshot(fresh(), picks(card()), None, BEFORE)
    results.attach_closing(record, closed(fetched_at="2026-12-13T18:10:00Z"))
    entry = entries(record)[card()["id"]]
    assert entry["quotes"] == {} and "close_quotes" not in entry
    results.attach_closing(record, None)
    results.attach_closing(record, {"events": {}})


def test_graded_cards_still_get_their_closing_lines():
    record = results.snapshot(fresh(), picks(card()), None, BEFORE)
    entries(record)[card()["id"]]["result"] = {"status": "final", "actual": 61.0}
    results.attach_closing(record, closed())
    assert entries(record)[card()["id"]]["close_quotes"]


def test_validation_checks_closing_quotes(tmp_path):
    record = results.snapshot(fresh(), picks(card()), None, BEFORE)
    entries(record)[card()["id"]]["close_quotes"] = {"fanduel": [54.5]}
    (tmp_path / "results.json").write_text(json.dumps(results.publishable(record)))
    problems = []
    validate._check_results(tmp_path, problems)
    assert any("close_quotes" in p for p in problems)
