"""His chance of clearing a line: a Python port of app/src/domain/chance.ts.

The app prices lines on-device; this port exists so the pipeline can measure
the same model against what happened (the calibration backtest that picked
`LINE_MODEL`'s numbers) and so a shared fixture keeps the two languages from
drifting (tests/fixtures/chance_parity.json, read by both test suites).

    p_model = (hits + K * p_dist) / (games + K)

p_dist is a Gamma around the projection for yards; for counts a Poisson, or a
negative binomial / binomial when `count_dispersion` says the market swings
more / less than Poisson does. See chance.ts for the full story.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

# Mirrors DEFAULT_LINE_MODEL in chance.ts: the model a payload without one
# (or without a newer key) is priced with.
DEFAULT_LINE_MODEL: Dict = {
    "ev_scale": 0.1,
    "fair_ceiling": 0.8,
    "model_weight": 0.5,
    "hit_prior_games": 4,
    "yards_cv": {"passing_yards": 0.3, "default": 0.6},
}


def gamma_p(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a, x)."""
    if x <= 0:
        return 0.0
    if x < a + 1:
        total = term = 1.0 / a
        for n in range(1, 500):
            term *= x / (a + n)
            total += term
            if abs(term) < abs(total) * 1e-14:
                break
        return min(1.0, total * math.exp(-x + a * math.log(x) - math.lgamma(a)))
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-14:
            break
    return max(0.0, 1 - math.exp(-x + a * math.log(x) - math.lgamma(a)) * h)


def gamma_over(mean: float, sd: float, line: float) -> float:
    if mean <= 0:
        return 0.0
    if line < 0:
        return 1.0
    if sd <= 0:
        return 1.0 if mean > line else 0.0
    shape = mean * mean / (sd * sd)
    scale = sd * sd / mean
    return 1 - gamma_p(shape, line / scale)


def _over_from_pmf(pmf, line: float) -> float:
    """P(X > line), a push (X == line on a whole-number line) counting half.
    `pmf(k)` is evaluated for k = 0 .. floor(line)."""
    if line < 0:
        return 1.0
    floor = math.floor(line)
    cdf = sum(pmf(k) for k in range(floor))
    at = pmf(floor)
    if float(line).is_integer():
        return max(0.0, 1 - cdf - at / 2)
    return max(0.0, 1 - cdf - at)


def poisson_over(mean: float, line: float) -> float:
    if mean <= 0:
        return 1.0 if line < 0 else 0.0
    return _over_from_pmf(
        lambda k: math.exp(-mean + k * math.log(mean) - math.lgamma(k + 1)), line
    )


def negbin_over(mean: float, dispersion: float, line: float) -> float:
    """Negative binomial with variance = dispersion * mean (dispersion > 1)."""
    if mean <= 0:
        return 1.0 if line < 0 else 0.0
    if dispersion <= 1:
        return poisson_over(mean, line)
    r = mean / (dispersion - 1)
    p = 1 / dispersion  # success probability: mean = r (1 - p) / p
    return _over_from_pmf(
        lambda k: math.exp(
            math.lgamma(k + r) - math.lgamma(k + 1) - math.lgamma(r)
            + r * math.log(p) + k * math.log(1 - p)
        ),
        line,
    )


def binomial_over(mean: float, dispersion: float, line: float) -> float:
    """Binomial with variance = dispersion * mean (dispersion < 1). The trial
    count is fractional in general, so the pmf uses Gamma functions; mass past
    it is zero."""
    if mean <= 0:
        return 1.0 if line < 0 else 0.0
    if dispersion >= 1:
        return poisson_over(mean, line)
    q = 1 - dispersion  # success probability
    n = mean / q

    def pmf(k: int) -> float:
        if k > n:
            return 0.0
        return math.exp(
            math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
            + k * math.log(q) + (n - k) * math.log(1 - q)
        )

    return _over_from_pmf(pmf, line)


def count_over(mean: float, dispersion: float, line: float) -> float:
    if dispersion > 1:
        return negbin_over(mean, dispersion, line)
    if dispersion < 1:
        return binomial_over(mean, dispersion, line)
    return poisson_over(mean, line)


def hit_prior(model: Dict) -> float:
    return max(0.0, float(model.get("hit_prior_games", 4)))


def yards_cv(model: Dict, card: dict) -> float:
    table = model.get("yards_cv") or {}
    for key in (card.get("market"), card["metric"], "default"):
        if key in table:
            return table[key]
    return 0.6


def chance_over(card: dict, line: float, model: Optional[Dict] = None) -> Optional[dict]:
    model = model or DEFAULT_LINE_MODEL
    mean = card.get("projection")
    if mean is None:
        return None
    raw: List[float] = card.get("log") or []
    n = len(raw)
    k = hit_prior(model)

    if card["metric"].endswith("_yards"):
        cv = yards_cv(model, card)
        prior = (cv * mean) ** 2
        variance = prior
        if n >= 2:
            avg_raw = card["player"]["per_game"]
            factor = mean / avg_raw if avg_raw > 0 else 1.0
            log = [v * factor for v in raw]
            avg = sum(log) / n
            sample = sum((v - avg) ** 2 for v in log) / (n - 1)
            ks = max(0.0, float(model.get("spread_prior_games", k)))
            variance = (n * sample + ks * prior) / (n + ks)
        p_dist = gamma_over(mean, math.sqrt(variance), line)
    else:
        dispersion = (model.get("count_dispersion") or {}).get(card.get("market"), 1.0)
        p_dist = count_over(mean, dispersion, line)

    hits = sum(1.0 if v > line else 0.5 if v == line else 0.0 for v in raw)
    p = (hits + k * p_dist) / (n + k) if n + k > 0 else p_dist
    return {"p": p, "p_dist": p_dist, "hits": hits, "games": n}


def chance_td(card: dict, model: Optional[Dict] = None) -> Optional[dict]:
    model = model or DEFAULT_LINE_MODEL
    p_dist = card.get("td_prob")
    if p_dist is None and card.get("projection") is not None:
        p_dist = 1 - math.exp(-max(card["projection"], 0.0))
    if p_dist is None:
        return None
    log = card.get("log") or []
    n = len(log)
    k = hit_prior(model)
    hits = float(sum(1 for v in log if v >= 1))
    p = (hits + k * p_dist) / (n + k) if n + k > 0 else p_dist
    return {"p": p, "p_dist": p_dist, "hits": hits, "games": n}
