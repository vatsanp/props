"""The chance model's Python port (props/chance.py) against its own math and
against the app's (shared fixture, also read by app chance.test.ts)."""

import json
import math
import pathlib

import pytest

from props import chance as C
from props.transform.props import LINE_MODEL

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "chance_parity.json"


def test_fixture_matches_the_port():
    data = json.loads(FIXTURE.read_text())
    # The fixture's "current" model is the one the pipeline publishes, so a
    # change to LINE_MODEL has to regenerate it (and the app re-checks it).
    assert data["models"]["current"] == json.loads(json.dumps(LINE_MODEL))
    for case in data["cases"]:
        model = data["models"][case["model"]]
        if case["line"] is None:
            got = C.chance_td(case["card"], model)
        else:
            got = C.chance_over(case["card"], case["line"], model)
        assert got["p"] == pytest.approx(case["p"], abs=1e-9)
        assert got["p_dist"] == pytest.approx(case["p_dist"], abs=1e-9)


def _mean_var(pmf, upto=200):
    ps = [pmf(k) for k in range(upto)]
    mean = sum(k * p for k, p in enumerate(ps))
    var = sum((k - mean) ** 2 * p for k, p in enumerate(ps))
    return sum(ps), mean, var


def _pmf_from_over(over, k):
    # P(X == k) = P(X > k - 0.5) - P(X > k + 0.5)
    return over(k - 0.5) - over(k + 0.5)


@pytest.mark.parametrize("dispersion", [0.6, 0.8, 1.0, 1.5, 2.5])
def test_count_distributions_keep_the_mean_and_scale_the_variance(dispersion):
    mean = 4.2
    total, m, v = _mean_var(lambda k: _pmf_from_over(lambda x: C.count_over(mean, dispersion, x), k))
    # A fractional binomial trial count truncates a sliver of mass.
    assert total == pytest.approx(1, abs=1e-4)
    assert m == pytest.approx(mean, rel=0.02)
    assert v == pytest.approx(dispersion * mean, rel=0.05)


def test_whole_number_line_pushes_half():
    for over in (lambda x: C.negbin_over(3.0, 2.0, x), lambda x: C.binomial_over(3.0, 0.7, x)):
        at = over(2.5) - over(3.5)
        assert over(3) == pytest.approx(over(3.5) + at / 2)


def test_dispersion_widens_the_tails():
    assert C.count_over(5, 2.0, 8.5) > C.poisson_over(5, 8.5) > C.count_over(5, 0.6, 8.5)


def test_yards_cv_lookup_is_market_then_metric_then_default():
    model = {"yards_cv": {"wr_receiving_yards": 1.1, "receiving_yards": 0.9, "default": 0.6}}
    assert C.yards_cv(model, {"market": "wr_receiving_yards", "metric": "receiving_yards"}) == 1.1
    assert C.yards_cv(model, {"market": "te_receiving_yards", "metric": "receiving_yards"}) == 0.9
    assert C.yards_cv(model, {"market": "rb_rushing_yards", "metric": "rushing_yards"}) == 0.6


def test_spread_prior_defaults_to_the_hit_prior():
    card = {"market": "wr_receiving_yards", "metric": "receiving_yards", "projection": 60.0,
            "log": [20.0, 110.0, 45.0, 90.0], "player": {"per_game": 66.25}}
    old = {"hit_prior_games": 4, "yards_cv": {"default": 0.6}}
    same = dict(old, spread_prior_games=4)
    assert C.chance_over(card, 59.5, old)["p_dist"] == C.chance_over(card, 59.5, same)["p_dist"]
    wide = dict(old, spread_prior_games=1000)
    assert C.chance_over(card, 59.5, wide)["p_dist"] != C.chance_over(card, 59.5, old)["p_dist"]


def test_published_model_is_in_range():
    assert 0 < LINE_MODEL["hit_prior_games"] <= 100
    assert all(0.1 <= v <= 2 for v in LINE_MODEL["yards_cv"].values())
    assert all(0.3 <= v <= 4 for v in LINE_MODEL["count_dispersion"].values())
    assert not math.isnan(LINE_MODEL["spread_prior_games"])
