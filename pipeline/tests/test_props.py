"""Defense-vs-position, usage, and the recommender.

The DvP figures are checked against numbers computed independently from the
2025 season: Cincinnati allowed the most receiving yards per game to tight
ends, Philadelphia among the least.
"""

from __future__ import annotations

import pytest

from props.markets import MARKETS, share_column_for
from props.transform import dvp, gamelog, props as recommender, usage


def week_row(**kw):
    """A player-week with every column the transforms read."""
    row = {
        "player_id": "00-0000001",
        "player_display_name": "Test Player",
        "position": "TE",
        "position_group": "TE",
        "team": "KC",
        "opponent_team": "DEN",
        "season": "2026",
        "week": "1",
        "season_type": "REG",
        "attempts": "0", "passing_yards": "0", "passing_tds": "0",
        "carries": "0", "rushing_yards": "0", "rushing_tds": "0",
        "targets": "0", "receptions": "0", "receiving_yards": "0",
        "receiving_tds": "0",
    }
    row.update({k: str(v) for k, v in kw.items()})
    return row


# --------------------------------------------------------------------------
# defense vs position


def test_blend_weight_grows_with_evidence():
    assert dvp.blend_weight(0) == 0.0
    assert dvp.blend_weight(2) == pytest.approx(0.333, abs=0.001)
    assert dvp.blend_weight(4) == pytest.approx(0.5)
    assert dvp.blend_weight(14) > 0.75
    assert dvp.blend_weight(100) > 0.95


def test_blend_leans_on_last_season_when_this_one_is_thin():
    current = [week_row(week=1, opponent_team="DEN", receiving_yards=100)]
    prior = [
        week_row(week=w, opponent_team="DEN", receiving_yards=0) for w in range(1, 18)
    ]
    payload = dvp.build(current, prior, season=2026, prior_season=2025)
    cell = dvp.lookup(payload, "DEN", "TE", "receiving_yards")
    # One game of 100 yards, seventeen of zero: nowhere near 100.
    assert cell["current"] == 100.0
    assert cell["prior"] == 0.0
    assert cell["allowed_per_game"] == pytest.approx(100 * dvp.blend_weight(1), abs=0.1)


def test_softness_rank_one_means_allows_the_most():
    rows = []
    for index, defense in enumerate(["DEN", "LV", "LAC"]):
        rows.append(
            week_row(week=1, opponent_team=defense, receiving_yards=100 - index * 10)
        )
    payload = dvp.build(rows, season=2026)
    assert dvp.lookup(payload, "DEN", "TE", "receiving_yards")["softness_rank"] == 1
    assert dvp.lookup(payload, "LAC", "TE", "receiving_yards")["softness_rank"] == 3


def test_only_regular_season_rows_count():
    rows = [
        week_row(week=1, receiving_yards=50),
        week_row(week=2, season_type="POST", receiving_yards=500),
    ]
    payload = dvp.build(rows, season=2026)
    assert dvp.lookup(payload, "DEN", "TE", "receiving_yards")["current"] == 50.0


def test_non_skill_positions_are_ignored():
    rows = [week_row(position="CB", receiving_yards=100)]
    payload = dvp.build(rows, season=2026)
    assert payload["defenses"] == {}


# --------------------------------------------------------------------------
# usage


def test_shares_are_computed_per_job_not_per_player():
    """A back can be second in carries and first in targets."""
    rows = [
        week_row(player_id="rb1", player_display_name="Bell Cow", position="RB",
                 carries=20, targets=1, rushing_yards=90),
        week_row(player_id="rb2", player_display_name="Third Down", position="RB",
                 carries=4, targets=9, receiving_yards=70, receptions=7),
    ]
    payload = usage.build(rows, season=2026, week=1)
    backs = {p["name"]: p for p in usage.players_for(payload, "KC", "RB")}

    assert backs["Bell Cow"]["shares"]["carries"] == pytest.approx(0.833, abs=0.01)
    assert backs["Third Down"]["shares"]["targets"] == pytest.approx(0.9)
    assert backs["Bell Cow"]["roles"]["carries"] == "primary"
    assert backs["Third Down"]["roles"]["targets"] == "primary"
    assert backs["Third Down"]["roles"]["carries"] != "primary"


def test_market_picks_the_matching_share():
    assert share_column_for(MARKETS["rb_receiving_yards"]) == "targets"
    assert share_column_for(MARKETS["rb_rushing_yards"]) == "carries"
    assert share_column_for(MARKETS["rb_anytime_td"]) == "carries"
    assert share_column_for(MARKETS["te_receptions"]) == "targets"
    assert share_column_for(MARKETS["qb_rushing_yards"]) == "attempts"


def test_injury_status_is_attached():
    rows = [week_row(player_display_name="Hurt Guy", targets=10, receiving_yards=90,
                     receptions=7)]
    injuries = [
        {"season": "2026", "week": "1", "team": "KC", "full_name": "Hurt Guy",
         "position": "TE", "report_status": "Out"}
    ]
    payload = usage.build(rows, injuries, season=2026, week=1)
    player = usage.players_for(payload, "KC", "TE")[0]
    assert player["status"] == "Out"
    assert usage.available(player) is False


def test_injury_reports_from_later_weeks_are_ignored():
    rows = [week_row(player_display_name="Fine Guy", targets=10, receiving_yards=90)]
    injuries = [
        {"season": "2026", "week": "5", "team": "KC", "full_name": "Fine Guy",
         "position": "TE", "report_status": "Out"}
    ]
    payload = usage.build(rows, injuries, season=2026, week=2)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "active"


def _injury(week, name, status):
    return {"season": "2026", "week": str(week), "team": "KC", "full_name": name,
            "position": "TE", "report_status": status}


def _roster(week, name, status, gsis_id="00-0000001", team="KC"):
    return {"season": "2026", "week": str(week), "team": team, "full_name": name,
            "gsis_id": gsis_id, "status": status}


def test_only_the_latest_injury_report_counts():
    rows = [week_row(player_display_name="Old News", targets=10, receiving_yards=90)]
    # Questionable in week 3, never listed since: not questionable in week 12.
    injuries = [_injury(3, "Old News", "Questionable"), _injury(11, "Someone Else", "Out")]
    payload = usage.build(rows, injuries, season=2026, week=12)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "active"
    # Listed on the latest report with no game status (a practice note only):
    # no designation.
    injuries = [_injury(11, "Old News", "")]
    payload = usage.build(rows, injuries, season=2026, week=12)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "active"


def test_injured_reserve_is_out_even_off_the_injury_report():
    """Season-ending IR drops a player off the weekly injury report entirely;
    only the roster says he is out."""
    rows = [week_row(player_display_name="On IR", targets=10, receiving_yards=90)]
    injuries = [_injury(10, "On IR", ""), _injury(12, "Someone Else", "Questionable")]
    rosters = [_roster(9, "On IR", "ACT"), _roster(12, "On IR", "RES")]
    payload = usage.build(rows, injuries, season=2026, week=12, rosters=rosters)
    player = usage.players_for(payload, "KC", "TE")[0]
    assert player["status"] == "Out"
    assert usage.available(player) is False


def test_back_from_ir_is_active_again():
    rows = [week_row(player_display_name="Healed", targets=10, receiving_yards=90)]
    rosters = [_roster(8, "Healed", "RES"), _roster(12, "Healed", "ACT")]
    payload = usage.build(rows, [], season=2026, week=12, rosters=rosters)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "active"


@pytest.mark.parametrize("status", ["CUT", "DEV", "RET", "TRD"])
def test_off_the_active_roster_is_out(status):
    rows = [week_row(player_display_name="Gone", targets=10, receiving_yards=90)]
    rosters = [_roster(12, "Gone", status)]
    payload = usage.build(rows, [], season=2026, week=12, rosters=rosters)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "Out"


def test_missing_from_his_teams_roster_is_out_but_no_roster_means_no_opinion():
    rows = [week_row(player_display_name="Released", targets=10, receiving_yards=90)]
    teammate = [_roster(12, "Teammate", "ACT", gsis_id="00-0000099")]
    payload = usage.build(rows, [], season=2026, week=12, rosters=teammate)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "Out"
    # No KC roster at all (early season, or the file is missing): trust the report.
    other_team = [_roster(12, "Someone", "ACT", gsis_id="00-0000099", team="DEN")]
    payload = usage.build(rows, [], season=2026, week=12, rosters=other_team)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "active"


def test_roster_matches_by_name_when_the_id_is_missing():
    rows = [week_row(player_display_name="No Id", targets=10, receiving_yards=90)]
    rosters = [_roster(12, "No Id", "RES", gsis_id="")]
    payload = usage.build(rows, [], season=2026, week=12, rosters=rosters)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "Out"


def test_rosters_from_later_weeks_are_ignored():
    rows = [week_row(player_display_name="Fine Now", targets=10, receiving_yards=90)]
    rosters = [_roster(5, "Fine Now", "ACT"), _roster(9, "Fine Now", "RES")]
    payload = usage.build(rows, [], season=2026, week=6, rosters=rosters)
    assert usage.players_for(payload, "KC", "TE")[0]["status"] == "active"


# --------------------------------------------------------------------------
# the recommender


def _fixture_payloads(status="active", softness_rank_target="DEN"):
    defense_rows = [
        week_row(week=w, opponent_team="DEN", player_id=f"x{w}",
                 receiving_yards=120, receptions=9, targets=11)
        for w in range(1, 7)
    ]
    defense_rows += [
        week_row(week=w, opponent_team="LV", player_id=f"y{w}", receiving_yards=5)
        for w in range(1, 7)
    ]
    dvp_payload = dvp.build(defense_rows, season=2026)

    offense_rows = [
        week_row(week=w, team="KC", opponent_team="LV",
                 player_display_name="Star Tight End", player_id="te1",
                 targets=10, receptions=7, receiving_yards=95, receiving_tds=1)
        for w in range(1, 7)
    ]
    offense_rows += [
        week_row(week=w, team="KC", opponent_team="LV",
                 player_display_name="Blocking Tight End", player_id="te2",
                 targets=1, receptions=0, receiving_yards=2)
        for w in range(1, 7)
    ]
    injuries = (
        [{"season": "2026", "week": "6", "team": "KC", "full_name": "Star Tight End",
          "position": "TE", "report_status": status}]
        if status != "active"
        else []
    )
    usage_payload = usage.build(offense_rows, injuries, season=2026, week=6)

    schedule_payload = {
        "season": 2026,
        "current_week": 7,
        "games": [
            {"id": "2026_07_KC_DEN", "week": 7, "kickoff": "2026-10-18T17:00:00Z",
             "home": "DEN", "away": "KC", "type": "REG"}
        ],
    }
    return schedule_payload, dvp_payload, usage_payload


def test_recommends_the_primary_player_into_a_soft_matchup():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    names = {r["player"]["name"] for r in result["recommendations"]}
    assert "Star Tight End" in names
    assert "Blocking Tight End" not in names, "a bit part is not a recommendation"


@pytest.mark.parametrize("status", ["Out", "Doubtful"])
def test_never_recommends_a_player_who_is_not_playing(status):
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads(status=status)
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    assert all(r["player"]["name"] != "Star Tight End" for r in result["recommendations"])


def test_questionable_players_are_surfaced_with_a_warning():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads(status="Questionable")
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    card = next(r for r in result["recommendations"] if r["player"]["name"] == "Star Tight End")
    assert card["player"]["status"] == "Questionable"
    assert "questionable" in card["rationale"].lower()


def test_tough_matchups_produce_nothing():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    # LV is the stingiest defense in the fixture; flip the game around.
    schedule_payload["games"][0]["home"] = "LV"
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    assert result["recommendations"] == []


def test_scores_stay_in_range_and_rank_correctly():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    scores = [r["score"] for r in result["recommendations"]]
    assert scores == sorted(scores, reverse=True)
    assert all(0.0 <= s <= 1.0 for s in scores)


def test_every_card_carries_its_evidence():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    for card in result["recommendations"]:
        assert card["defense"]["softness_rank"] >= 1
        assert card["player"]["games"] >= 1
        assert set(card["components"]) == {"softness", "usage", "confidence"}
        assert card["rationale"].endswith(".")
        assert f"{card['defense']['allowed_per_game']:g}" in card["rationale"]
        assert card["defense"]["allowed_per_game"] > 0


def test_confidence_reflects_the_smaller_sample():
    assert recommender.confidence(1, 10) < recommender.confidence(6, 10)
    assert recommender.confidence(10, 10) == 1.0
    assert recommender.confidence(0, 10) == 0.0


def test_a_defense_that_has_allowed_nothing_is_not_a_soft_matchup():
    """Early in a season every defense is tied at zero touchdowns allowed, so
    all 32 rank 1. Without a floor, the recommender would sell each of them as
    the league's most generous."""
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    cards = recommender.build(
        schedule_payload, dvp_payload, usage_payload, week=7
    )["recommendations"]
    assert cards, "fixture should still produce receiving cards"
    assert all(c["market"] != "te_anytime_td" for c in cards)


# --------------------------------------------------------------------------
# what the app needs to fold a sportsbook line in


def test_projection_stretches_the_average_by_the_matchup():
    assert recommender.projection(60.0, allowed=80.0, league_avg=40.0) == 96.0, "capped at 1.6x"
    assert recommender.projection(60.0, allowed=50.0, league_avg=40.0) == 75.0
    assert recommender.projection(60.0, allowed=10.0, league_avg=40.0) == 36.0, "floored at 0.6x"
    assert recommender.projection(60.0, allowed=50.0, league_avg=None) == 60.0


def test_td_probability_is_poisson():
    assert recommender.td_probability(0.0) == 0.0
    assert 0.39 < recommender.td_probability(0.5) < 0.40
    assert recommender.td_probability(-1.0) == 0.0


def test_cards_carry_a_projection_and_the_payload_carries_the_line_weight():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    assert 0 < result["line_weight"] <= 0.5
    assert result["value_scale"] > 0
    for card in result["recommendations"]:
        # DEN is the softest defense in the fixture, so the matchup can only help.
        assert card["projection"] >= card["player"]["per_game"]
        if card["market"].endswith("anytime_td"):
            assert 0.0 <= card["td_prob"] <= 1.0
        else:
            assert card["td_prob"] is None


# --------------------------------------------------------------------------
# a teammate out: who inherits his work


def _room(position, stints, team="KC"):
    """Player-weeks for a position room. `stints` maps a name to a list of
    (weeks, {column: value per game}) spells."""
    rows = []
    for index, (name, spells) in enumerate(stints.items()):
        for weeks, values in spells:
            for w in weeks:
                rows.append(week_row(
                    week=w, team=team, position=position, position_group=position,
                    player_display_name=name, player_id=f"{position}{index}",
                    **values,
                ))
    return rows


def _by_name(payload, position, team="KC"):
    return {p["name"]: p for p in usage.players_for(payload, team, position)}


RB_LINE = {"carries": 20, "rushing_yards": 90, "rushing_tds": 1, "targets": 2}
BACKUP_LINE = {"carries": 6, "rushing_yards": 30, "targets": 1}
THIRD_LINE = {"carries": 4, "rushing_yards": 14, "targets": 1}


def _fresh_injury_room(status="Out"):
    """RB1 played every game through week 6 and is out for week 7."""
    rows = _room("RB", {
        "Starter": [(range(1, 7), RB_LINE)],
        "Backup": [(range(1, 7), BACKUP_LINE)],
        "Third": [(range(1, 7), THIRD_LINE)],
    })
    injuries = [{"season": "2026", "week": "7", "team": "KC", "full_name": "Starter",
                 "position": "RB", "report_status": status}]
    return usage.build(rows, injuries, season=2026, week=7)


def test_out_players_give_up_their_depth_slot():
    backs = _by_name(_fresh_injury_room(), "RB")
    assert backs["Starter"]["depth"]["carries"] == 3
    assert backs["Backup"]["depth"]["carries"] == 1
    assert backs["Backup"]["roles"]["carries"] == "primary"
    assert backs["Third"]["depth"]["carries"] == 2
    assert backs["Third"]["roles"]["carries"] == "secondary"


def test_a_fresh_injury_is_handed_out_in_proportion_capped_at_double():
    backs = _by_name(_fresh_injury_room(), "RB")
    backup = backs["Backup"]
    # Starter had 20 of 30 carries: 1 / (1 - 2/3) = 3x, capped at 2x.
    assert backup["season_shares"]["carries"] == pytest.approx(0.2)
    assert backup["shares"]["carries"] == pytest.approx(0.4)
    assert backup["per_game"]["carries"] == pytest.approx(12)
    assert backup["per_game"]["rushing_yards"] == pytest.approx(60)
    assert backup["season_per_game"]["rushing_yards"] == pytest.approx(30)
    # His targets scale by the targets the starter left: 2 of 4 -> 2x.
    assert backup["per_game"]["targets"] == pytest.approx(2)
    assert backup["basis"] == {
        "kind": "estimated", "without": ["Starter"], "since_week": None, "games": 6,
    }
    assert backup["games"] == 6
    assert "basis" not in backs["Starter"], "the injured man keeps his own line"


def test_games_already_played_without_him_are_the_evidence():
    rows = _room("RB", {
        "Starter": [(range(1, 5), RB_LINE)],
        "Backup": [(range(1, 5), BACKUP_LINE),
                   (range(5, 8), {"carries": 18, "rushing_yards": 80, "targets": 3})],
        "Third": [(range(1, 5), THIRD_LINE),
                  (range(5, 8), {"carries": 8, "rushing_yards": 30, "targets": 1})],
    })
    rosters = [_roster(8, "Starter", "RES", gsis_id="RB0"),
               _roster(8, "Backup", "ACT", gsis_id="RB1"),
               _roster(8, "Third", "ACT", gsis_id="RB2")]
    backup = _by_name(usage.build(rows, [], season=2026, week=8, rosters=rosters), "RB")["Backup"]
    assert backup["basis"] == {
        "kind": "without", "without": ["Starter"], "since_week": 5, "games": 3,
    }
    assert backup["shares"]["carries"] == pytest.approx(18 / 26, abs=1e-4)
    assert backup["per_game"]["carries"] == pytest.approx(18)
    assert backup["per_game"]["rushing_yards"] == pytest.approx(80)
    assert backup["season_per_game"]["carries"] == pytest.approx((6 * 4 + 18 * 3) / 7, abs=0.01)


def test_one_game_without_him_is_not_enough_evidence():
    rows = _room("RB", {
        "Starter": [(range(1, 6), RB_LINE)],
        "Backup": [(range(1, 7), BACKUP_LINE)],
        "Third": [(range(1, 7), THIRD_LINE)],
    })
    rosters = [_roster(7, "Starter", "RES", gsis_id="RB0"),
               _roster(7, "Backup", "ACT", gsis_id="RB1"),
               _roster(7, "Third", "ACT", gsis_id="RB2")]
    backup = _by_name(usage.build(rows, [], season=2026, week=7, rosters=rosters), "RB")["Backup"]
    assert backup["basis"]["kind"] == "estimated"
    assert backup["basis"]["since_week"] is None


def test_an_old_and_a_fresh_injury_together():
    rows = _room("WR", {
        "Long Gone": [(range(1, 4), {"targets": 10, "receiving_yards": 100})],
        "Just Hurt": [(range(1, 8), {"targets": 6, "receiving_yards": 60})],
        "Slot": [(range(1, 4), {"targets": 4, "receiving_yards": 40}),
                 (range(4, 8), {"targets": 6, "receiving_yards": 55})],
        "Deep": [(range(1, 4), {"targets": 2, "receiving_yards": 30}),
                 (range(4, 8), {"targets": 4, "receiving_yards": 50})],
    })
    rosters = [_roster(8, "Long Gone", "RES", gsis_id="WR0"),
               _roster(8, "Just Hurt", "RES", gsis_id="WR1"),
               _roster(8, "Slot", "ACT", gsis_id="WR2"),
               _roster(8, "Deep", "ACT", gsis_id="WR3")]
    slot = _by_name(usage.build(rows, [], season=2026, week=8, rosters=rosters), "WR")["Slot"]
    # Weeks 4-7 are life without Long Gone; Just Hurt's 6 of 16 targets there
    # are handed out on top: 1 / (1 - 6/16) = 1.6x.
    assert slot["basis"]["kind"] == "estimated"
    assert slot["basis"]["since_week"] == 4
    assert slot["basis"]["without"] == ["Just Hurt", "Long Gone"]
    assert slot["shares"]["targets"] == pytest.approx(6 / 16 * 1.6, abs=1e-4)
    assert slot["per_game"]["receiving_yards"] == pytest.approx(55 * 1.6)


def test_backup_quarterbacks_are_not_estimated_but_do_use_real_starts():
    qb = {"attempts": 35, "passing_yards": 250}
    mop_up = {"attempts": 2, "passing_yards": 10}
    fresh = _room("QB", {"Starter": [(range(1, 7), qb)], "Backup": [(range(1, 7), mop_up)]})
    rosters = [_roster(7, "Starter", "RES", gsis_id="QB0"),
               _roster(7, "Backup", "ACT", gsis_id="QB1")]
    backup = _by_name(usage.build(fresh, [], season=2026, week=7, rosters=rosters), "QB")["Backup"]
    assert "basis" not in backup
    started = _room("QB", {"Starter": [(range(1, 4), qb)],
                           "Backup": [(range(1, 4), mop_up), (range(4, 7), qb)]})
    backup = _by_name(usage.build(started, [], season=2026, week=7, rosters=rosters), "QB")["Backup"]
    assert backup["basis"]["kind"] == "without"
    assert backup["per_game"]["passing_yards"] == pytest.approx(250)


def test_nothing_changes_for_questionable_bit_part_or_returning_players():
    assert "basis" not in _by_name(_fresh_injury_room("Questionable"), "RB")["Backup"]

    rows = _room("RB", {
        "Starter": [(range(1, 7), RB_LINE)],
        "Backup": [(range(1, 7), BACKUP_LINE)],
        "Scrub": [(range(1, 7), {"carries": 1, "rushing_yards": 3})],
    })
    def roster(week, scrub="ACT", starter="ACT"):
        return [_roster(week, "Starter", starter, gsis_id="RB0"),
                _roster(week, "Backup", "ACT", gsis_id="RB1"),
                _roster(week, "Scrub", scrub, gsis_id="RB2")]

    backs = _by_name(usage.build(rows, [], season=2026, week=7, rosters=roster(7, scrub="RES")), "RB")
    assert backs["Scrub"]["status"] == "Out"
    assert backs["Backup"]["status"] == "active" and "basis" not in backs["Backup"]

    rosters = roster(5, starter="RES") + roster(7)
    backs = _by_name(usage.build(rows, [], season=2026, week=7, rosters=rosters), "RB")
    assert backs["Starter"]["status"] == "active", "back from IR"
    assert "basis" not in backs["Backup"]


def _rb_recommendations(usage_payload):
    defense_rows = [
        week_row(week=w, opponent_team="DEN", position="RB", player_id=f"d{w}",
                 carries=25, rushing_yards=160, rushing_tds=2)
        for w in range(1, 7)
    ] + [
        week_row(week=w, opponent_team="LV", position="RB", player_id=f"l{w}",
                 carries=15, rushing_yards=40)
        for w in range(1, 7)
    ]
    schedule_payload = {
        "season": 2026, "current_week": 7,
        "games": [{"id": "2026_07_KC_DEN", "week": 7, "kickoff": "2026-10-18T17:00:00Z",
                   "home": "DEN", "away": "KC", "type": "REG"}],
    }
    result = recommender.build(schedule_payload, dvp.build(defense_rows, season=2026),
                               usage_payload, week=7)
    return result["recommendations"]


def test_cards_say_the_role_is_an_estimate_and_trust_it_less():
    cards = _rb_recommendations(_fresh_injury_room())
    card = next(c for c in cards
                if c["player"]["name"] == "Backup" and c["market"] == "rb_rushing_yards")
    player = card["player"]
    assert player["per_game"] == pytest.approx(60)
    assert player["games"] == 6, "games stays the season count (the app checks it)"
    assert player["basis"]["kind"] == "estimated"
    assert player["basis"]["season_per_game"] == pytest.approx(30)
    assert player["basis"]["season_share"] == pytest.approx(0.2)
    assert card["components"]["confidence"] == pytest.approx(
        recommender.confidence(6, 6) * recommender.ESTIMATE_CONFIDENCE
    )
    assert "With Starter out, his carry share is estimated up from 20% to 40%" in card["rationale"]
    assert not any(c["player"]["name"] == "Starter" for c in cards)


def test_cards_built_on_games_without_him_say_so():
    rows = _room("RB", {
        "Starter": [(range(1, 4), RB_LINE)],
        "Backup": [(range(1, 4), BACKUP_LINE),
                   (range(4, 7), {"carries": 18, "rushing_yards": 80, "targets": 3})],
    })
    rosters = [_roster(7, "Starter", "RES", gsis_id="RB0"),
               _roster(7, "Backup", "ACT", gsis_id="RB1")]
    cards = _rb_recommendations(usage.build(rows, [], season=2026, week=7, rosters=rosters))
    card = next(c for c in cards
                if c["player"]["name"] == "Backup" and c["market"] == "rb_rushing_yards")
    assert card["components"]["confidence"] == pytest.approx(recommender.confidence(6, 3))
    assert "With Starter out: 80 yds per game over his 3 games since week 4 (season 55)" in card["rationale"]


def test_a_traded_players_share_counts_only_his_new_team():
    rows = [week_row(week=w, team="ARI", player_display_name="Traded", player_id="t1",
                     position="QB", attempts=35, passing_yards=250) for w in range(1, 6)]
    rows += [week_row(week=w, team="BAL", player_display_name="Traded", player_id="t1",
                      position="QB", attempts=30, passing_yards=200) for w in range(6, 9)]
    rows += [week_row(week=w, team="BAL", player_display_name="Original", player_id="o1",
                      position="QB", attempts=30, passing_yards=200) for w in range(1, 6)]
    payload = usage.build(rows, season=2026, week=9)
    traded = _by_name(payload, "QB", team="BAL")["Traded"]
    assert traded["shares"]["attempts"] == pytest.approx(90 / 240)
    assert traded["games"] == 8, "his production line still counts every game"


# --------------------------------------------------------------------------
# game logs, for pricing a line on-device


def test_cards_carry_the_games_their_average_came_from():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    card = next(c for c in result["recommendations"] if c["market"] == "te_receiving_yards")
    assert card["log"] == [95.0] * 6
    assert sum(card["log"]) / len(card["log"]) == pytest.approx(card["player"]["per_game"])
    star = _by_name(usage_payload, "TE")["Star Tight End"]
    td_log = recommender._game_log(star, MARKETS["te_anytime_td"])
    assert td_log == [1.0] * 6, "anytime TD sums rushing and receiving"


def test_the_line_model_is_published_and_in_range():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    model = result["line_model"]
    assert 0 < model["fair_ceiling"] < 1
    assert 0 < model["model_weight"] <= 1
    assert model["ev_scale"] > 0 and model["hit_prior_games"] >= 0
    assert "default" in model["yards_cv"]


def test_a_window_log_holds_only_the_games_without_him():
    rows = _room("RB", {
        "Starter": [(range(1, 4), RB_LINE)],
        "Backup": [(range(1, 4), BACKUP_LINE),
                   (range(4, 7), {"carries": 18, "rushing_yards": 80, "targets": 3})],
    })
    rosters = [_roster(7, "Starter", "RES", gsis_id="RB0"),
               _roster(7, "Backup", "ACT", gsis_id="RB1")]
    cards = _rb_recommendations(usage.build(rows, [], season=2026, week=7, rosters=rosters))
    card = next(c for c in cards
                if c["player"]["name"] == "Backup" and c["market"] == "rb_rushing_yards")
    assert card["log"] == [80.0, 80.0, 80.0]


def test_an_estimated_log_is_scaled_like_his_average():
    cards = _rb_recommendations(_fresh_injury_room())
    card = next(c for c in cards
                if c["player"]["name"] == "Backup" and c["market"] == "rb_rushing_yards")
    assert card["log"] == [60.0] * 6, "30 a game, doubled like his per_game"
    backup = _by_name(_fresh_injury_room(), "RB")["Backup"]
    # The season rows themselves are untouched.
    assert backup["season_per_game"]["rushing_yards"] == pytest.approx(30)


def test_usage_json_does_not_publish_the_logs():
    payload = _fresh_injury_room()
    public = usage.public(payload)
    for positions in public["teams"].values():
        for entries in positions.values():
            assert all("log" not in e for e in entries)
    assert any("log" in e for e in usage.players_for(payload, "KC", "RB")), "the original keeps them"


def test_validation_catches_a_bad_log(tmp_path):
    import json
    from props import validate

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    result["recommendations"][0]["log"] = [10.0] * 99
    result["line_model"] = {**result["line_model"], "fair_ceiling": 1.5}
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    assert any("log has 99 games" in p for p in problems)
    assert any("fair_ceiling" in p for p in problems)


# --------------------------------------------------------------------------
# opportunity (targets + air yards) and recent carries


def _receiver_rows(n_players=30, weeks=range(1, 6), position="WR"):
    """Yards are exactly 5 per target plus 0.3 per air yard."""
    rows = []
    for p in range(n_players):
        for w in weeks:
            t = 3 + (p + w) % 7
            a = 20 + (p * 7 + w * 11) % 90
            rows.append(week_row(
                week=w, team="KC", position=position, position_group=position,
                player_display_name=f"R{p}", player_id=f"r{p}",
                targets=t, receiving_air_yards=a, receiving_yards=5 * t + 0.3 * a,
            ))
    return rows


def test_expected_yards_fit_recovers_the_relationship():
    fits = usage.fit_expected_yards(_receiver_rows())
    assert fits["WR"]["targets"] == pytest.approx(5, abs=1e-6)
    assert fits["WR"]["air_yards"] == pytest.approx(0.3, abs=1e-6)
    assert fits["WR"]["rows"] == 150
    assert "WR" not in usage.fit_expected_yards(_receiver_rows(n_players=10)), "under 100 games"


def test_every_receiver_carries_his_expected_yards():
    payload = usage.build(_receiver_rows(), season=2026, week=5)
    assert payload["expected_yards"]["WR"]["targets"] == pytest.approx(5)
    r0 = _by_name(payload, "WR")["R0"]
    assert r0["expected_per_game"]["receiving_yards"] == pytest.approx(
        5 * r0["per_game"]["targets"] + 0.3 * r0["per_game"]["receiving_air_yards"], abs=0.02
    )
    assert "recent_per_game" not in r0, "recency is for backs' carries only"
    assert all("log" not in e for e in usage.public(payload)["teams"]["KC"]["WR"])


def test_an_estimated_role_scales_air_yards_with_targets():
    rows = _room("WR", {
        "Star": [(range(1, 7), {"targets": 10, "receiving_air_yards": 120, "receiving_yards": 90})],
        "Slot": [(range(1, 7), {"targets": 5, "receiving_air_yards": 40, "receiving_yards": 45})],
    })
    rosters = [_roster(7, "Star", "RES", gsis_id="WR0"), _roster(7, "Slot", "ACT", gsis_id="WR1")]
    slot = _by_name(usage.build(rows, [], season=2026, week=7, rosters=rosters), "WR")["Slot"]
    assert slot["basis"]["kind"] == "estimated"
    assert slot["per_game"]["receiving_air_yards"] == pytest.approx(80), "doubled with his targets"


def test_recent_carries_lean_toward_his_latest_games():
    assert usage.recent_average([10, 10, 10, 10]) == pytest.approx(10)
    half = 0.5 ** (1 / usage.RECENT_HALF_LIFE)
    assert usage.recent_average([0, 10]) == pytest.approx(10 / (1 + half))
    rows = _room("RB", {"Rising": [(range(1, 5), {"carries": 10, "rushing_yards": 40}),
                                   (range(5, 9), {"carries": 20, "rushing_yards": 80})]})
    back = _by_name(usage.build(rows, season=2026, week=8), "RB")["Rising"]
    assert back["per_game"]["carries"] == pytest.approx(15)
    assert back["recent_per_game"]["carries"] > 16


def _signals_player(**over):
    player = {
        "per_game": {"receiving_yards": 60.0, "targets": 7.0, "carries": 15.0, "rushing_yards": 60.0,
                     "receptions": 5.0},
        "expected_per_game": {"receiving_yards": 80.0},
        "recent_per_game": {"carries": 20.0},
    }
    player.update(over)
    return player


def test_the_projection_base_per_market():
    p = _signals_player()
    base, how = recommender.projection_base(p, MARKETS["wr_receiving_yards"], 60.0)
    assert (base, how) == (pytest.approx(70.0), "opportunity")
    assert recommender.projection_base(p, MARKETS["rb_carries"], 15.0) == (20.0, "recent")
    base, how = recommender.projection_base(p, MARKETS["rb_rushing_yards"], 60.0)
    assert (base, how) == (pytest.approx(80.0), "recent"), "20 carries at 4.0 a carry"
    assert recommender.projection_base(p, MARKETS["wr_receptions"], 5.0) == (5.0, "average")
    assert recommender.projection_base(p, MARKETS["rb_anytime_td"], 0.6) == (0.6, "average")
    plain = _signals_player(expected_per_game={}, recent_per_game={})
    assert recommender.projection_base(plain, MARKETS["wr_receiving_yards"], 60.0) == (60.0, "average")


def test_cards_say_when_the_projection_leans_off_his_average():
    market = MARKETS["wr_receiving_yards"]
    signals = {"expected_per_game": 80.0}
    assert "targets and air yards are worth 80.0" in recommender._base_sentence(market, 60, 70, "opportunity", signals)
    assert recommender._base_sentence(market, 60, 62, "opportunity", signals) == "", "under the 8% gap"
    rb = MARKETS["rb_carries"]
    sentence = recommender._base_sentence(rb, 15, 20, "recent", {"recent_carries": 20, "season_carries": 15})
    assert "Recent carries: 20.0 a game (season 15.0)" in sentence


def test_receiving_cards_carry_the_opportunity_projection():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    card = next(c for c in result["recommendations"] if c["market"] == "te_receiving_yards")
    assert card["projection_basis"] in ("opportunity", "average")
    if card["projection_basis"] == "opportunity":
        assert "expected_per_game" in card["player"]
    assert card["projection_base"] >= 0


def test_validation_catches_a_negative_expected_figure(tmp_path):
    import json
    from props import validate

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    result["recommendations"][0]["player"]["expected_per_game"] = -3
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    assert any("expected_per_game" in p for p in problems)


# --------------------------------------------------------------------------
# expected touchdowns, game script, matchup strength, lines.json


def _td_rows(weeks=range(1, 5), **kw):
    return [
        week_row(week=w, position="WR", player_id="wr1", player_display_name="Red Zone",
                 targets=8, receptions=5, receiving_yards=60, receiving_tds=0, **kw)
        for w in weeks
    ]


def test_expected_tds_join_by_player_and_week_and_fall_back_to_scored():
    rows = _td_rows(weeks=range(1, 5))
    rows[3]["receiving_tds"] = "1"
    # ffopportunity covers weeks 1-3 only; week 4 falls back to the 1 TD scored.
    expected = {("wr1", w): (0.05, 0.4) for w in (1, 2, 3)}
    payload = usage.build(rows, season=2026, week=4, expected=expected)
    wr = _by_name(payload, "WR")["Red Zone"]
    assert wr["per_game"]["rec_td_exp"] == pytest.approx((0.4 * 3 + 1) / 4, abs=0.01)
    assert wr["per_game"]["rush_td_exp"] == pytest.approx(0.15 / 4, abs=0.01)
    plain = _by_name(usage.build(rows, season=2026, week=4), "WR")["Red Zone"]
    assert plain["per_game"]["rec_td_exp"] == plain["per_game"]["receiving_tds"], (
        "with no file at all, expected is what he scored"
    )


def test_an_estimated_role_scales_expected_tds_with_its_share():
    from props.markets import SCALES_WITH

    assert "rush_td_exp" in SCALES_WITH["carries"]
    assert "rec_td_exp" in SCALES_WITH["targets"]


def test_anytime_td_base_leans_toward_expected_and_backs_lean_less():
    player = _signals_player(per_game={"rushing_tds": 0.2, "receiving_tds": 0.0,
                                       "rush_td_exp": 0.1, "rec_td_exp": 0.5})
    base, how = recommender.projection_base(player, MARKETS["wr_anytime_td"], 0.2)
    assert how == "expected_tds"
    assert base == pytest.approx(0.3 * 0.2 + 0.7 * 0.6)
    rb_base, _ = recommender.projection_base(player, MARKETS["rb_anytime_td"], 0.2)
    assert rb_base == pytest.approx(0.7 * 0.2 + 0.3 * 0.6)
    assert recommender.projection_base(_signals_player(), MARKETS["wr_anytime_td"], 0.2) == (
        0.2, "average"
    ), "no expected columns: his average"


def test_the_td_card_gate_counts_expected_touchdowns():
    """0.1 scored a game is below the WR bar of 0.3, but a role worth 0.6 is not."""
    market = MARKETS["wr_anytime_td"]
    player = {
        "id": "wr1", "name": "Unlucky", "team": "KC", "status": "active", "games": 6,
        "roles": {"targets": "primary"}, "depth": {"targets": 1}, "shares": {"targets": 0.28},
        "per_game": {"rushing_tds": 0.0, "receiving_tds": 0.1, "rush_td_exp": 0.0,
                     "rec_td_exp": 0.6, "targets": 8.0},
        "log": [],
    }
    game = {"id": "g", "week": 7, "kickoff": "2026-10-18T17:00:00Z", "home": "DEN", "away": "KC"}
    cell = {"softness_pct": 0.9, "allowed_per_game": 0.5, "softness_rank": 2, "games": 6,
            "blend_weight": 1.0, "current": 0.5, "prior": None}
    card = recommender._card(game, market, "KC", "DEN", cell, player, {}, 0.4)
    assert card is not None
    assert card["projection_basis"] == "expected_tds"
    assert card["player"]["expected_tds"] == 0.6
    assert card["matchup_factor"] == 1.0, "receivers' TD markets take no defense stretch"
    assert "worth 0.60 TDs a game (he has scored 0.10)" in card["rationale"]
    player["per_game"]["rec_td_exp"] = 0.1
    assert recommender._card(game, market, "KC", "DEN", cell, player, {}, 0.4) is None


def _script_games():
    games = [
        # KC at home, favored by 3 in a 47 total: 25 implied; on the road +1 in 45: 22.
        {"id": "a", "week": 1, "type": "REG", "home": "KC", "away": "LV", "spread": 3.0, "total": 47.0},
        {"id": "b", "week": 2, "type": "REG", "home": "DEN", "away": "KC", "spread": 1.0, "total": 45.0},
        {"id": "pre", "week": 0, "type": "PRE", "home": "KC", "away": "DEN", "spread": -20.0, "total": 30.0},
        {"id": "c", "week": 3, "type": "REG", "home": "KC", "away": "BUF", "spread": 7.0, "total": 52.0},
        {"id": "d", "week": 4, "type": "REG", "home": "KC", "away": "NYJ", "spread": None, "total": 40.0},
    ]
    return games


def test_implied_totals_follow_the_spread_sign():
    implied = recommender.implied_totals(_script_games()[0])
    assert implied == {"KC": 25.0, "LV": 22.0}
    assert recommender.implied_totals(_script_games()[4]) is None


def test_usual_implied_uses_only_earlier_regular_season_games():
    games = _script_games()
    assert recommender.usual_implied(games, "KC", 3) == pytest.approx((25.0 + 22.0) / 2)
    assert recommender.usual_implied(games, "KC", 2) is None, "one game is not enough"
    script = recommender.game_script(games[3], "KC", games)
    assert script == {"implied": pytest.approx(29.5), "usual": pytest.approx(23.5)}
    assert recommender.game_script(games[4], "KC", games) is None, "no spread yet"


def test_game_script_factor_per_market_and_bounded():
    script = {"implied": 29.5, "usual": 23.5}
    assert recommender.script_factor(script, MARKETS["qb_passing_tds"]) == pytest.approx(29.5 / 23.5)
    assert recommender.script_factor(script, MARKETS["qb_passing_yards"]) == pytest.approx(
        (29.5 / 23.5) ** 0.5
    )
    assert recommender.script_factor(script, MARKETS["wr_receiving_yards"]) == 1.0
    assert recommender.script_factor({"implied": 40, "usual": 20}, MARKETS["rb_anytime_td"]) == 1.33
    assert recommender.script_factor({"implied": 10, "usual": 20}, MARKETS["rb_anytime_td"]) == 0.75
    assert recommender.script_factor(None, MARKETS["rb_anytime_td"]) == 1.0


def test_matchup_strength_is_half_except_rushing_yards_and_receiver_tds():
    assert recommender.matchup_strength(MARKETS["wr_receiving_yards"]) == 0.5
    assert recommender.matchup_strength(MARKETS["rb_rushing_yards"]) == 1.0
    assert recommender.matchup_strength(MARKETS["wr_anytime_td"]) == 0.0
    assert recommender.matchup_factor(64.0, 40.0, 0.5) == pytest.approx(1.6 ** 0.5)
    assert recommender.matchup_factor(64.0, 40.0, 0.0) == 1.0
    assert recommender.projection(60.0, allowed=50.0, league_avg=40.0, strength=0.5) == round(
        60 * 1.25 ** 0.5, 2
    )


def test_cards_carry_the_matchup_factor_and_game_script():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    schedule_payload["games"] = [
        {"id": f"2026_0{w}_KC_X", "week": w, "type": "REG", "home": "KC", "away": "LV",
         "kickoff": None, "spread": 0.0, "total": 44.0}
        for w in (1, 2, 3)
    ] + [dict(schedule_payload["games"][0], spread=-6.0, total=50.0)]
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    card = next(c for c in result["recommendations"] if c["market"] == "te_receiving_yards")
    assert card["projection"] == pytest.approx(
        card["projection_base"] * card["matchup_factor"], abs=0.01
    )
    assert "game_script" not in card, "receiving yards ignore game script"
    # KC on the road, favored by 6 in a 50 total: 28 implied against a usual 22.
    script = recommender.game_script(schedule_payload["games"][-1], "KC", schedule_payload["games"])
    assert script == {"implied": 28.0, "usual": 22.0}
    assert "above their usual 22.0" in recommender._script_sentence(
        "KC", {**script, "factor": 1.27}
    )
    assert recommender._script_sentence("KC", {**script, "factor": 1.02}) == ""


def test_lines_json_lists_each_games_markets():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    schedule_payload["games"].append(
        {"id": "2026_07_BUF_MIA", "week": 7, "kickoff": "2026-10-18T20:00:00Z",
         "home": "MIA", "away": "BUF", "type": "REG"}
    )
    picks = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    lines = recommender.lines_needed(schedule_payload, picks)
    by_id = {g["id"]: g for g in lines["games"]}
    assert by_id["2026_07_BUF_MIA"]["markets"] == [], "no cards, no fetch"
    kc = by_id["2026_07_KC_DEN"]
    assert kc["home"] == "DEN" and kc["away"] == "KC"
    assert kc["markets"] == sorted({MARKETS[c["market"]].odds_market for c in picks["recommendations"]})
    assert "player_reception_yds" in kc["markets"]


def test_validation_catches_bad_lines_and_script(tmp_path):
    import json
    from props import validate

    (tmp_path / "lines.json").write_text(json.dumps(
        {"games": [{"id": "g", "home": "KC", "away": "DEN", "markets": ["player_bogus"]}]}
    ))
    problems = []
    validate._check_lines(tmp_path, problems)
    assert any("player_bogus" in p for p in problems)

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    result["recommendations"][0]["game_script"] = {"implied": 30, "usual": 20, "factor": 1.5}
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    assert any("game_script factor" in p for p in problems)
    problems = []
    validate._check_lines(tmp_path, problems)
    assert any("no entry for" in p for p in problems)


def test_expected_points_are_read_by_player_and_week():
    from props.sources import nflverse

    class Response:
        status_code = 200
        headers = {}

        def raise_for_status(self):
            pass
        text = (
            "season,week,game_id,player_id,position,rush_touchdown_exp,rec_touchdown_exp\n"
            "2026,3,2026_03_KC_DEN,wr1,WR,0.02,0.41\n"
            "2026,4,2026_04_KC_LV,wr1,WR,,0.3\n"
            "2026,4,2026_04_KC_LV,,WR,1,1\n"
        )

    class Session:
        def get(self, url, **kw):
            assert url.endswith("ep_weekly_2026.csv")
            return Response()

    out = nflverse.fetch_expected_points(2026, cache_dir=None, sess=Session())
    assert out == {("wr1", 3): (0.02, 0.41), ("wr1", 4): (0.0, 0.3)}

    Response.text = "season,week,player_id\n2026,3,wr1\n"
    with pytest.raises(nflverse.DatasetError):
        nflverse.fetch_expected_points(2026, cache_dir=None, sess=Session())


# --------------------------------------------------------------------------
# snap share and weather


def _snap(week, pct, pfr="KelcTr00", name="Star Tight End", team="KC"):
    return {"pfr_player_id": pfr, "player": name, "team": team, "week": str(week),
            "game_type": "REG", "offense_pct": str(pct)}


def _snap_rows():
    return [
        week_row(week=w, player_id="te1", player_display_name="Star Tight End",
                 targets=8, receptions=6, receiving_yards=70)
        for w in range(1, 6)
    ]


def test_snap_share_joins_through_roster_pfr_ids_and_skips_missing_weeks():
    rosters = [_roster(5, "Star Tight End", "ACT", gsis_id="te1") | {"pfr_id": "KelcTr00"}]
    snaps = [_snap(w, pct) for w, pct in ((1, 0.6), (2, 0.6), (3, 0.6), (5, 0.9))]  # week 4 missing
    te = _by_name(usage.build(_snap_rows(), season=2026, week=5, rosters=rosters, snaps=snaps), "TE")[
        "Star Tight End"
    ]
    assert te["snap_share"]["games"] == 4
    assert te["snap_share"]["season"] == pytest.approx(0.675)
    assert te["snap_share"]["recent"] > te["snap_share"]["season"], "leans toward week 5"


def test_snap_share_falls_back_to_team_and_name_and_needs_three_games():
    snaps = [_snap(w, 0.7, pfr="Unmapped00") for w in (1, 2, 3)]
    te = _by_name(usage.build(_snap_rows(), season=2026, week=5, snaps=snaps), "TE")["Star Tight End"]
    assert te["snap_share"]["season"] == pytest.approx(0.7)
    few = _by_name(usage.build(_snap_rows(), season=2026, week=5, snaps=snaps[:2]), "TE")["Star Tight End"]
    assert "snap_share" not in few


def test_snap_factor_only_for_backs_volume_and_never_with_a_basis():
    player = {"snap_share": {"season": 0.5, "recent": 0.6, "games": 6}}
    assert recommender.snap_factor(player, MARKETS["rb_carries"]) == pytest.approx(1.2)
    assert recommender.snap_factor(player, MARKETS["rb_rushing_yards"]) == pytest.approx(1.2)
    assert recommender.snap_factor(player, MARKETS["wr_receptions"]) is None, "display only"
    assert recommender.snap_factor({**player, "basis": {"kind": "without"}}, MARKETS["rb_carries"]) is None
    big = {"snap_share": {"season": 0.3, "recent": 0.9, "games": 6}}
    assert recommender.snap_factor(big, MARKETS["rb_carries"]) == 1.25, "bounded"
    assert recommender.snap_factor({}, MARKETS["rb_carries"]) is None


def test_snap_sentence_only_when_the_share_moved():
    assert "81% of snaps lately (season 64%)" in recommender._snap_sentence(
        {"season": 0.64, "recent": 0.81}
    )
    assert recommender._snap_sentence({"season": 0.64, "recent": 0.69}) == ""


def test_wind_trims_the_passing_game_only():
    windy = {"wind_mph": 18.0}
    assert recommender.weather_factor(windy, MARKETS["qb_passing_yards"]) == pytest.approx(1 - 0.012 * 10)
    assert recommender.weather_factor(windy, MARKETS["wr_receiving_yards"]) == pytest.approx(1 - 0.014 * 10)
    assert recommender.weather_factor(windy, MARKETS["rb_rushing_yards"]) == 1.0
    assert recommender.weather_factor({"wind_mph": 6.0}, MARKETS["qb_passing_yards"]) == 1.0
    assert recommender.weather_factor({"wind_mph": 60.0}, MARKETS["qb_passing_tds"]) == 0.7, "floored"
    assert recommender.weather_factor({"roof": "dome"}, MARKETS["qb_passing_yards"]) == 1.0
    assert recommender.weather_factor(None, MARKETS["qb_passing_yards"]) == 1.0


def test_cards_carry_the_forecast_and_say_when_it_bites():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    schedule_payload["games"][0]["weather"] = {"wind_mph": 20.0, "temp_f": 30.0, "roof": "outdoor"}
    schedule_payload["games"][0]["venue"] = "Empower Field"
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    card = next(c for c in result["recommendations"] if c["market"] == "te_receiving_yards")
    assert card["weather"] == {"wind_mph": 20.0, "temp_f": 30.0, "factor": pytest.approx(0.832)}
    assert card["projection"] == pytest.approx(
        card["projection_base"] * card["matchup_factor"] * 0.832, abs=0.02
    )
    assert "Forecast 20 mph wind at Empower Field: projection trimmed 17%." in card["rationale"]


def test_every_recent_stadium_is_in_the_table():
    import csv
    import pathlib
    from props import stadiums

    games = pathlib.Path(__file__).resolve().parents[2] / ".cache" / "games.csv"
    if not games.exists():
        pytest.skip("no cached games.csv")
    ids = {r["stadium_id"] for r in csv.DictReader(games.open()) if r["season"] in ("2025", "2026")}
    assert ids - set(stadiums.STADIUMS) == set()
    assert stadiums.get("DET00").roof == "dome"
    assert stadiums.outdoor("GNB00") and not stadiums.outdoor("ATL97")


class _ForecastSession:
    def __init__(self, body):
        self.body = body
        self.params = None

    def get(self, url, params=None, **kw):
        self.params = params
        body = self.body

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                return body

        return Response()


def _hourly(start_hour=17, winds=(10, 14, 16, 18, 30)):
    return {"hourly": {
        "time": [f"2026-12-13T{h:02d}:00" for h in range(start_hour, start_hour + len(winds))],
        "wind_speed_10m": list(winds), "wind_gusts_10m": [w + 8 for w in winds],
        "temperature_2m": [30.0] * len(winds), "precipitation": [0.0, 0.1, 0.0, 0.0, 0.0],
    }}


def test_forecast_takes_three_hours_from_kickoff_and_skips_roofs():
    from props.sources import weather

    games = [
        {"id": "gb", "stadium_id": "GNB00", "kickoff": "2026-12-13T18:00:00Z"},
        {"id": "kc", "stadium_id": "KAN00", "kickoff": "2026-12-13T18:00:00Z"},
        {"id": "det", "stadium_id": "DET00", "kickoff": "2026-12-13T18:00:00Z"},
        {"id": "atl", "stadium_id": "ATL97", "kickoff": "2026-12-13T18:00:00Z"},
        {"id": "nowhere", "stadium_id": "XXX00", "kickoff": "2026-12-13T18:00:00Z"},
    ]
    sess = _ForecastSession([_hourly(), _hourly(winds=(1, 2, 3, 4, 5))])
    out = weather.forecast_games(games, sess=sess)
    assert out["gb"] == {"wind_mph": 16.0, "gust_mph": 24.0, "temp_f": 30.0, "precip_in": 0.1,
                         "roof": "outdoor"}
    assert out["kc"]["wind_mph"] == 3.0
    assert out["det"] == {"roof": "dome"} and out["atl"] == {"roof": "retractable"}
    assert "nowhere" not in out
    assert sess.params["latitude"].count(",") == 1, "one request, two outdoor stadiums"
    assert weather.at_kickoff(_hourly()["hourly"], "2026-12-20T18:00:00Z") is None, "beyond the forecast"


def test_validation_catches_bad_weather_and_snaps(tmp_path):
    import json
    from props import validate

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    result["recommendations"][0]["weather"] = {"wind_mph": 20, "temp_f": 30, "factor": 0.3}
    result["recommendations"][0]["player"]["snap_share"] = {"season": 1.4, "recent": 0.5}
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    assert any("weather factor" in p for p in problems)
    assert any("snap_share" in p for p in problems)


# -- regression to the mean --------------------------------------------------


def test_regression_blends_his_base_with_the_markets_typical_one():
    market = MARKETS["rb_carries"]
    games, fraction = recommender.REGRESSION["rb_carries"]
    # 20 carries over 6 games, against a typical 16: prior = fraction x 16.
    got = recommender.regression_factor(20.0, 6, 16.0, market)
    assert got == pytest.approx((6 * 20 + games * fraction * 16) / (6 + games) / 20)
    assert got < 1
    # A light average is pulled up, and more games mean less pull.
    assert recommender.regression_factor(8.0, 6, 16.0, market) > 1
    assert recommender.regression_factor(20.0, 14, 16.0, market) > got


def test_regression_only_where_it_was_fitted():
    assert recommender.regression_factor(60.0, 6, 50.0, MARKETS["te_receiving_yards"]) is None
    assert recommender.regression_factor(0.0, 6, 16.0, MARKETS["rb_carries"]) is None
    assert recommender.regression_factor(20.0, 6, None, MARKETS["rb_carries"]) is None
    # Receivers' catches: a flat trim, typical or not.
    assert recommender.regression_factor(5.0, 6, None, MARKETS["wr_receptions"]) == 0.85


def test_typical_base_is_the_mean_over_qualifying_players():
    _, _, usage_payload = _fixture_payloads()
    typical = recommender.typical_bases(usage_payload)
    # The blocking tight end is a committee role and does not count.
    assert typical["te_receptions"] == pytest.approx(7.0)
    assert "wr_receiving_yards" not in typical


def test_cards_carry_the_regression_and_say_when_it_bites():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    dvp_payload = dvp.build(
        [week_row(week=w, opponent_team="DEN", player_id=f"x{w}", receptions=9, targets=11,
                  receiving_yards=120) for w in range(1, 7)]
        + [week_row(week=w, opponent_team="LV", player_id=f"y{w}", receptions=1) for w in range(1, 7)],
        season=2026,
    )
    payload = recommender.build(schedule_payload, dvp_payload, usage_payload, max_rank=32)
    card = next(c for c in payload["recommendations"] if c["market"] == "te_receptions")
    games, fraction = recommender.REGRESSION["te_receptions"]
    factor = (6 * 7 + games * fraction * 7) / (6 + games) / 7
    assert card["regression"] == {
        "factor": round(factor, 3), "games": 6, "typical": round(fraction * 7, 2)
    }
    assert card["projection"] == pytest.approx(
        7 * factor * card["matchup_factor"], abs=0.02
    )
    yards = next(c for c in payload["recommendations"] if c["market"] == "te_receiving_yards")
    assert "regression" not in yards
    # 6.5% is under the note threshold; a bigger pull gets a sentence.
    assert "come back down" not in card["rationale"]
    sentence = recommender._regression_sentence(MARKETS["rb_carries"], 22.0, 0.85, 16.0)
    assert "pulled 15% toward 12 carries a game" in sentence


def test_validation_catches_a_wild_regression_and_line_model(tmp_path):
    import json
    from props import validate

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    result["recommendations"][0]["regression"] = {"factor": 0.1, "games": 6}
    result["line_model"] = {
        **result["line_model"],
        "yards_cv": {"default": 9.0},
        "count_dispersion": {"wr_receptions": 0.0},
        "spread_prior_games": -1,
    }
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    for needle in ("regression", "yards_cv.default", "count_dispersion.wr_receptions",
                   "spread_prior_games"):
        assert any(needle in p for p in problems), needle


# -- a fresh backup at quarterback ---------------------------------------------

QB_LINE = {"attempts": 35, "passing_yards": 250}
MOP_UP = {"attempts": 2, "passing_yards": 10}
WR_LINE = {"targets": 9, "receptions": 6, "receiving_yards": 80}


def _qb_room(starter_spells, backup_spells, status="Out", week=7):
    rows = _room("QB", {"Starter": starter_spells, "Backup": backup_spells})
    rows += _room("WR", {"Receiver": [(range(1, week), WR_LINE)]})
    rows += _room("TE", {"Tight End": [(range(1, week), {"targets": 6, "receptions": 4,
                                                          "receiving_yards": 45})]})
    injuries = (
        [{"season": "2026", "week": str(week), "team": "KC", "full_name": "Starter",
          "position": "QB", "report_status": status}]
        if status else []
    )
    return usage.build(rows, injuries, season=2026, week=week)


def test_a_fresh_backup_is_flagged_on_his_teams_pass_catchers():
    payload = _qb_room([(range(1, 7), QB_LINE)], [(range(1, 7), MOP_UP)])
    change = {"starter": "Backup", "usual": "Starter", "starts": 0}
    assert _by_name(payload, "WR")["Receiver"]["qb_change"] == change
    assert _by_name(payload, "TE")["Tight End"]["qb_change"] == change
    assert "qb_change" not in _by_name(payload, "QB")["Backup"]


@pytest.mark.parametrize("status", [None, "Questionable"])
def test_no_flag_while_the_usual_starter_plays(status):
    payload = _qb_room([(range(1, 7), QB_LINE)], [(range(1, 7), MOP_UP)], status=status)
    assert "qb_change" not in _by_name(payload, "WR")["Receiver"]


def test_no_flag_once_the_backup_has_started_twice():
    payload = _qb_room(
        [(range(1, 5), QB_LINE)], [(range(1, 5), MOP_UP), (range(5, 7), QB_LINE)]
    )
    assert "qb_change" not in _by_name(payload, "WR")["Receiver"]
    one = _qb_room(
        [(range(1, 6), QB_LINE), (range(6, 7), MOP_UP)],
        [(range(1, 6), MOP_UP), (range(6, 7), QB_LINE)],
    )
    assert one["teams"]["KC"]["WR"][0]["qb_change"]["starts"] == 1


def test_no_flag_before_the_usual_starter_has_two_starts():
    payload = _qb_room([(range(1, 2), QB_LINE)], [(range(1, 2), MOP_UP)], week=2)
    assert "qb_change" not in _by_name(payload, "WR")["Receiver"]


def test_cards_trim_receivers_for_a_fresh_backup_and_say_so():
    usage_payload = _qb_room([(range(1, 7), QB_LINE)], [(range(1, 7), MOP_UP)])
    dvp_payload = dvp.build(
        [week_row(week=w, opponent_team="DEN", player_id=f"x{w}", position=pos,
                  position_group=pos, targets=10, receptions=7, receiving_yards=90)
         for w in range(1, 7) for pos in ("WR", "TE")],
        season=2026,
    )
    schedule_payload = {
        "season": 2026, "current_week": 7,
        "games": [{"id": "2026_07_KC_DEN", "week": 7, "kickoff": "2026-10-18T17:00:00Z",
                   "home": "DEN", "away": "KC", "type": "REG"}],
    }
    cards = recommender.build(schedule_payload, dvp_payload, usage_payload, max_rank=32)
    by_market = {c["market"]: c for c in cards["recommendations"]}
    yards = by_market["wr_receiving_yards"]
    assert yards["qb_change"] == {"starter": "Backup", "usual": "Starter", "factor": 0.89}
    assert "Backup Backup starts for Starter: projection trimmed 11%." in yards["rationale"]
    assert yards["projection"] == pytest.approx(
        yards["projection_base"] * yards["regression"]["factor"] * yards["matchup_factor"] * 0.89,
        abs=0.05,
    )
    tight_end = by_market["te_receiving_yards"]
    assert tight_end["qb_change"]["factor"] == 1.0
    assert tight_end["rationale"].endswith("Backup Backup starts for Starter.")


def test_no_regression_on_a_card_rebuilt_around_an_injured_teammate():
    payload = _fresh_injury_room()
    cards = _rb_recommendations(payload)
    rebuilt = [c for c in cards if c["player"].get("basis") and c["market"] == "rb_carries"]
    assert rebuilt, "the backup's carries card exists"
    assert all("regression" not in c for c in rebuilt)


# -- last season in the regression prior ----------------------------------------


def _prior_room():
    rows = _room("QB", {"Runner": [(range(1, 4), {"attempts": 30, "passing_yards": 220,
                                                   "carries": 8, "rushing_yards": 30})]})
    prior = [
        week_row(week=w, season="2025", team="IND", position="QB", position_group="QB",
                 player_display_name="Runner", player_id="QB0", attempts=28,
                 passing_yards=200, carries=10, rushing_yards=55)
        for w in range(1, 11)
    ]
    return usage.build(rows, [], season=2026, week=3, prior_rows=prior)


def test_last_season_is_joined_by_id_with_his_team_then():
    payload = _prior_room()
    runner = _by_name(payload, "QB")["Runner"]
    assert runner["prior"]["games"] == 10
    assert runner["prior"]["team"] == "IND"
    assert runner["prior"]["season"] == 2025
    assert runner["prior"]["per_game"]["rushing_yards"] == pytest.approx(55)
    assert "prior" not in usage.public(payload)["teams"]["KC"]["QB"][0]
    rookie = usage.build(_room("QB", {"Rookie": [(range(1, 4), {"attempts": 30})]}), [],
                         season=2026, week=3, prior_rows=[])
    assert "prior" not in _by_name(rookie, "QB")["Rookie"]


def test_regression_with_his_own_last_season():
    market = MARKETS["qb_rushing_yards"]
    g, f = recommender.REGRESSION["qb_rushing_yards"]
    p = recommender.PRIOR_GAMES["qb_rushing_yards"]
    prior = {"base": 55.0, "games": 10, "season": 2025, "weight": p}
    got = recommender.regression_factor(30.0, 3, 20.0, market, prior)
    assert got == pytest.approx((3 * 30 + p * 55 + g * f * 20) / (3 + p + g) / 30)
    without = recommender.regression_factor(30.0, 3, 20.0, market)
    assert got > without, "a runner last season is pulled toward running, not the typical QB"


def test_prior_weight_scales_with_his_games_and_a_team_change():
    player = {"prior": {"games": 4, "per_game": {"rushing_yards": 55.0}, "team": "IND",
                        "season": 2025}}
    market = MARKETS["qb_rushing_yards"]
    p = recommender.PRIOR_GAMES["qb_rushing_yards"]
    same = recommender._prior(player, market, "IND")
    assert same["weight"] == pytest.approx(p * 4 / recommender.PRIOR_FULL_GAMES)
    moved = recommender._prior(player, market, "KC")
    assert moved["weight"] == pytest.approx(same["weight"] * recommender.TEAM_CHANGE_WEIGHT)
    assert recommender._prior(player, MARKETS["te_receiving_yards"], "IND")["weight"] == 0
    assert recommender._prior({}, market, "IND") is None


def test_cards_name_last_season_in_the_regression():
    sentence = recommender._regression_sentence(
        MARKETS["qb_rushing_yards"], 30.0, 0.8, 20.0,
        {"base": 55.0, "games": 10, "season": 2025, "weight": 6},
    )
    assert "toward his 2025 (55) and the typical 15 rushing yards a game" in sentence


# -- one game propping up his average -------------------------------------------


def test_one_big_game_is_flagged_with_his_average_without_it():
    market = MARKETS["rb_rushing_yards"]
    log = [50.0, 48.0, 52.0, 150.0, 51.0, 49.0]
    got = recommender.outlier_game(log, sum(log) / len(log), market)
    assert got == {"value": 150.0, "index": 3, "average": 66.67, "without": 50.0}
    sentence = recommender._outlier_sentence(market, got)
    assert sentence == " His 67 rushing yards a game include one 150-yard game; without it, 50."


def test_ordinary_games_are_not_outliers():
    rush = MARKETS["rb_rushing_yards"]
    steady = [50.0, 48.0, 52.0, 70.0, 51.0, 49.0]
    assert recommender.outlier_game(steady, sum(steady) / 6, rush) is None
    # Too few games for a median of the rest to mean anything.
    short = [50.0, 48.0, 150.0]
    assert recommender.outlier_game(short, sum(short) / 3, rush) is None
    # A receiver's yards swing this much routinely (the chance model's spread).
    wr = [50.0, 48.0, 52.0, 150.0, 51.0, 49.0]
    assert recommender.outlier_game(wr, sum(wr) / 6, MARKETS["wr_receiving_yards"]) is None
    # A big game among many barely moves the average.
    long = [50.0] * 16 + [120.0]
    assert recommender.outlier_game(long, sum(long) / 17, rush) is None
    # Two big games are a pattern, not one outlier.
    twice = [50.0, 48.0, 150.0, 52.0, 140.0, 49.0]
    assert recommender.outlier_game(twice, sum(twice) / 6, rush) is None
    # A three- or four-touchdown game is an ordinary count.
    tds = [0.0, 0.0, 0.0, 3.0, 0.0]
    assert recommender.outlier_game(tds, 0.6, MARKETS["rb_anytime_td"]) is None
    passing = [1.0, 1.0, 2.0, 1.0, 0.0, 4.0, 1.0]
    assert recommender.outlier_game(passing, sum(passing) / 7, MARKETS["qb_passing_tds"]) is None


def test_counts_use_their_dispersion_and_whole_units_read_whole():
    market = MARKETS["te_receptions"]
    log = [4.0, 3.0, 2.0, 13.0, 1.0]
    got = recommender.outlier_game(log, sum(log) / 5, market)
    assert got["value"] == 13.0 and got["without"] == 2.5
    assert "one 13-catch game; without it, 2.5." in recommender._outlier_sentence(market, got)


def test_cards_flag_the_outlier_but_do_not_use_it():
    defense_rows = [
        week_row(week=w, opponent_team="DEN", player_id=f"x{w}",
                 receiving_yards=120, receptions=9, targets=11)
        for w in range(1, 7)
    ] + [
        week_row(week=w, opponent_team="LV", player_id=f"y{w}", receptions=1)
        for w in range(1, 7)
    ]
    offense_rows = [
        week_row(week=w, team="KC", opponent_team="LV",
                 player_display_name="Star Tight End", player_id="te1",
                 targets=10 if w != 4 else 22, receptions=7 if w != 4 else 20,
                 receiving_yards=95)
        for w in range(1, 7)
    ]
    schedule_payload, _, _ = _fixture_payloads()
    payload = recommender.build(
        schedule_payload, dvp.build(defense_rows, season=2026),
        usage.build(offense_rows, [], season=2026, week=6), max_rank=32,
    )
    card = next(c for c in payload["recommendations"] if c["market"] == "te_receptions")
    assert card["outlier"] == {"value": 20.0, "index": 3, "average": 9.17, "without": 7.0}
    assert "one 20-catch game; without it, 7.0." in card["rationale"]
    # The projection is built exactly as without the flag.
    assert card["projection"] == pytest.approx(
        card["projection_base"] * card["regression"]["factor"] * card["matchup_factor"], abs=0.02
    )
    yards = next(c for c in payload["recommendations"] if c["market"] == "te_receiving_yards")
    assert "outlier" not in yards


def test_no_outlier_on_a_card_rebuilt_around_an_injured_teammate():
    cards = _rb_recommendations(_fresh_injury_room())
    assert all("outlier" not in c for c in cards if c["player"].get("basis"))


def test_validation_catches_a_bad_outlier(tmp_path):
    import json
    from props import validate

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    card = result["recommendations"][0]
    card["outlier"] = {"value": 999.0, "index": 0, "average": 10.0, "without": 12.0}
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    assert any("outlier" in p for p in problems)


# -- lineup: each game weighted by who played in it ------------------------------


def _qb_back_room():
    """The starter threw weeks 1-4, a backup started weeks 5-6, and the starter
    is healthy for week 7. The receiver caught more with the backup."""
    rows = _room("QB", {
        "Starter": [(range(1, 5), QB_LINE)],
        "Backup": [(range(1, 5), MOP_UP), (range(5, 7), QB_LINE)],
    })
    rows += _room("WR", {"Receiver": [(range(1, 5), WR_LINE),
                                      (range(5, 7), {"targets": 16, "receptions": 14,
                                                     "receiving_yards": 150})]})
    return usage.build(rows, [], season=2026, week=7)


def test_games_with_another_quarterback_count_less_once_the_starter_is_back():
    receiver = _by_name(_qb_back_room(), "WR")["Receiver"]
    lineup = receiver["lineup"]
    w = usage.LINEUP_QB_WEIGHT
    assert lineup["weights"] == [1.0, 1.0, 1.0, 1.0, w, w]
    assert lineup["changes"] == [
        {"role": "qb", "name": "Starter", "others": ["Backup"], "games": 2, "weight": w}
    ]
    total = 4 + 2 * w
    assert lineup["per_game"]["receptions"] == pytest.approx((4 * 6 + 2 * w * 14) / total, abs=0.01)
    assert lineup["effective_games"] == pytest.approx(total ** 2 / (4 + 2 * w * w), abs=0.01)
    assert receiver["per_game"]["receptions"] == pytest.approx(52 / 6, abs=0.01), "his average is untouched"
    assert "lineup" not in usage.public(_qb_back_room())["teams"]["KC"]["WR"][0]


def test_a_fresh_backup_keeps_the_trim_and_no_quarterback_weighting():
    payload = _qb_room([(range(1, 7), QB_LINE)], [(range(1, 7), MOP_UP)])
    receiver = _by_name(payload, "WR")["Receiver"]
    assert receiver["qb_change"]
    assert "lineup" not in receiver


def _backfield(starter_weeks, status=None, snaps=None):
    rows = _room("RB", {
        "Starter": [(starter_weeks, RB_LINE)],
        "Backup": [([w for w in range(1, 7) if w not in starter_weeks], RB_LINE),
                   (starter_weeks, BACKUP_LINE)],
    })
    injuries = ([{"season": "2026", "week": "7", "team": "KC", "full_name": "Starter",
                  "position": "RB", "report_status": status}] if status else [])
    return usage.build(rows, injuries, season=2026, week=7, snaps=snaps)


def test_a_backs_games_without_his_teammate_count_less_once_the_teammate_is_back():
    payload = _backfield([1, 2, 3, 6])
    backup = _by_name(payload, "RB")["Backup"]
    share = (4 * 20) / (4 * 20 + 4 * 6 + 2 * 20)
    weight = usage.LINEUP_TEAMMATE_WEIGHT["RB"] ** (share / usage.LINEUP_SHARE_SCALE)
    assert backup["lineup"]["weights"] == pytest.approx([1, 1, 1, weight, weight, 1], abs=1e-4)
    assert backup["lineup"]["changes"] == [
        {"role": "teammate", "name": "Starter", "now": "in", "games": 2, "weight": round(weight, 2)}
    ]
    assert backup["lineup"]["per_game"]["carries"] < backup["per_game"]["carries"]
    assert backup["lineup"]["recent_per_game"]["carries"] < backup["recent_per_game"]["carries"]
    # The starter's games all came with the backup playing, as he will now.
    assert "lineup" not in _by_name(payload, "RB")["Starter"]


def test_a_card_rebuilt_around_an_injured_teammate_is_not_weighted():
    backup = _by_name(_backfield([1, 2, 3, 4], status="Out"), "RB")["Backup"]
    assert backup.get("basis")
    assert "lineup" not in backup


def test_a_teammate_who_barely_played_counts_as_missing():
    snaps = [{"game_type": "REG", "week": str(w), "team": "KC", "player": "Starter",
              "pfr_player_id": "", "offense_pct": "0.1" if w == 3 else "0.6"}
             for w in range(1, 7)]
    backup = _by_name(_backfield(list(range(1, 7)), snaps=snaps), "RB")["Backup"]
    weights = backup["lineup"]["weights"]
    assert weights[2] < 1 and weights[:2] == [1.0, 1.0] and weights[3:] == [1.0, 1.0, 1.0]


def test_the_lineup_factor_moves_the_base_and_feeds_the_regression():
    defense_rows = [
        week_row(week=w, opponent_team="DEN", player_id=f"x{w}", position="WR",
                 position_group="WR", receptions=9, targets=12, receiving_yards=120)
        for w in range(1, 7)
    ] + [
        week_row(week=w, opponent_team="LV", player_id=f"y{w}", position="WR",
                 position_group="WR", receptions=1, targets=2, receiving_yards=10)
        for w in range(1, 7)
    ]
    schedule_payload, _, _ = _fixture_payloads()
    payload = recommender.build(
        schedule_payload, dvp.build(defense_rows, season=2026), _qb_back_room(), max_rank=32,
    )
    card = next(c for c in payload["recommendations"] if c["market"] == "wr_receptions")
    lineup = card["lineup"]
    w = usage.LINEUP_QB_WEIGHT
    assert lineup["factor"] == pytest.approx((24 + 2 * w * 14) / (4 + 2 * w) / (52 / 6), abs=0.005)
    assert lineup["changes"][0]["others"] == ["Backup"]
    regression = card.get("regression", {}).get("factor", 1.0)
    assert card["projection"] == pytest.approx(
        card["projection_base"] * lineup["factor"] * regression * card["matchup_factor"], abs=0.03
    )
    assert "Weighted toward games like this week's lineup (2 games with Backup at QB count 75%)" \
        in card["rationale"]


def test_lineup_phrases():
    assert recommender.lineup_phrase(
        {"role": "qb", "name": "A", "others": ["B", "C", "D"], "games": 3, "weight": 0.75}
    ) == "3 games with B and C at QB count 75%"
    assert recommender.lineup_phrase(
        {"role": "teammate", "name": "Hall", "now": "in", "games": 1, "weight": 0.5}
    ) == "1 game without Hall count 50%"
    assert recommender.lineup_phrase(
        {"role": "teammate", "name": "Hall", "now": "out", "games": 4, "weight": 0.25}
    ) == "4 games with Hall count 25%"
    assert recommender._lineup_sentence({"factor": 1.02, "changes": []}) == ""


def test_validation_catches_a_bad_lineup(tmp_path):
    import json
    from props import validate

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    result["recommendations"][0]["lineup"] = {"factor": 3.0, "effective_games": 99, "changes": []}
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    assert any("lineup" in p for p in problems)


def test_status_factor_trims_questionable_backs_and_receivers_only():
    questionable = {"status": "Questionable"}
    assert recommender.status_factor(questionable, MARKETS["rb_carries"]) == 0.86
    assert recommender.status_factor(questionable, MARKETS["rb_rushing_yards"]) == 0.96
    assert recommender.status_factor(questionable, MARKETS["rb_anytime_td"]) == 0.90
    assert recommender.status_factor(questionable, MARKETS["te_receiving_yards"]) == 0.96
    assert recommender.status_factor(questionable, MARKETS["qb_passing_yards"]) == 1.0
    assert recommender.status_factor({"status": "active"}, MARKETS["rb_carries"]) == 1.0


def test_a_questionable_card_is_trimmed_and_says_so():
    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    before = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    plain = next(c for c in before["recommendations"] if c["market"] == "te_receiving_yards")
    assert "status_factor" not in plain
    for players in usage_payload["teams"].values():
        for player in players.get("TE", []):
            player["status"] = "Questionable"
    after = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    card = next(c for c in after["recommendations"] if c["market"] == "te_receiving_yards")
    assert card["status_factor"] == 0.96
    assert card["projection"] == pytest.approx(plain["projection"] * 0.96, abs=0.02)
    assert "Listed questionable: projection trimmed 4%." in card["rationale"]


def test_validation_catches_a_status_factor_without_the_status(tmp_path):
    import json
    from props import validate

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    result["recommendations"][0]["status_factor"] = 0.9
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    assert any("status_factor" in p for p in problems)


def test_a_negative_last_season_is_floored_at_zero():
    # Two games of kneel-downs: -0.5 rushing yards a game.
    player = {"prior": {"per_game": {"rushing_yards": -0.5}, "games": 2, "season": 2025}}
    assert recommender.prior_base(player, MARKETS["qb_rushing_yards"]) == 0.0


def _game_log_problems(tmp_path, mutate):
    import json
    from props import validate

    schedule_payload, dvp_payload, usage_payload = _fixture_payloads()
    result = recommender.build(schedule_payload, dvp_payload, usage_payload, week=7)
    pid = result["recommendations"][0]["player"]["id"]
    result["game_logs"] = {
        p: {"name": "x", "team": "KC", "position": "TE", "columns": list(gamelog.COLUMNS["TE"]),
            "games": [{"week": 1, "team": "KC", "opponent": "DEN", "home": True, "result": "W 1-0",
                       "snap_pct": 0.8, "stats": [5, 4, 40, 0, 0, 0, 0]}]}
        for p in {c["player"]["id"] for c in result["recommendations"]}
    }
    mutate(result["game_logs"], pid)
    (tmp_path / "props.json").write_text(json.dumps(result))
    problems = []
    validate._check_props(tmp_path, problems)
    return problems


def test_validation_passes_good_game_logs(tmp_path):
    assert _game_log_problems(tmp_path, lambda logs, pid: None) == []


def test_validation_catches_a_carded_player_without_a_game_log(tmp_path):
    problems = _game_log_problems(tmp_path, lambda logs, pid: logs.pop(pid))
    assert any("has no game log" in p for p in problems)


def test_validation_catches_stats_that_do_not_match_the_columns(tmp_path):
    def mutate(logs, pid):
        logs[pid]["games"][0]["stats"] = [5]
    problems = _game_log_problems(tmp_path, mutate)
    assert any("1 stats for 7 columns" in p for p in problems)
