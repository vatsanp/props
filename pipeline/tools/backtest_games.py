"""Walk-forward backtest of the game-lines model (props/transform/gamelines.py).

    python pipeline/tools/backtest_games.py --cache /path/to/cache

The cache needs games.csv and, for 2015-2026, pbp_<year>.csv.gz,
injuries_<year>.csv and snap_counts_<year>.csv (nflverse names, as the build
caches them). Every game is predicted only from data before its week. Model
coefficients are fitted on 2016-2023 with leave-one-season-out predictions,
so the market blend is fitted on predictions the model never saw; feature sets
and blend weights are chosen on 2024-25 and confirmed on 2026.

Needs numpy, which the build does not: this is a dev tool. It prints the
report and, with --emit, the constants for GAME_MODEL.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import pathlib
import sys
from collections import defaultdict
from typing import Dict, List

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from props.sources import nflverse  # noqa: E402
from props.transform import gamelines as gl  # noqa: E402

FIRST, LAST = 2016, 2026
FIT = range(2016, 2024)
CHOOSE = (2024, 2025)
CONFIRM = (2026,)


def load(cache: pathlib.Path):
    games = list(csv.DictReader(open(cache / "games.csv")))
    pbp = {}
    for year in range(FIRST - 1, LAST + 1):
        pbp[year] = nflverse.parse_pbp((cache / f"pbp_{year}.csv.gz").read_bytes())
    snaps, injuries = [], []
    for year in range(FIRST, LAST + 1):
        snaps += list(csv.DictReader(open(cache / f"snap_counts_{year}.csv")))
        injuries += list(csv.DictReader(open(cache / f"injuries_{year}.csv")))
    return games, pbp, snaps, injuries


def features(games, pbp, snaps, injuries, params: gl.RatingParams, qb_k: float, qb_repl: float):
    """One row per game 2016-2026 with a closing line: features, targets, market."""
    tg = gl.team_games(games, pbp)
    by_season: Dict[int, List[gl.TeamGame]] = defaultdict(list)
    for g in tg:
        by_season[g.season].append(g)
    qbs = gl.QbBook.build(games, pbp)
    inj = gl.InjuryBook.build(snaps, injuries)
    season_params = gl.RatingParams(decay=1.0, prior_games=params.prior_games,
                                    regress=params.regress, adjust_rounds=params.adjust_rounds)

    priors = {}
    for season in range(FIRST - 1, LAST + 1):
        priors[season] = gl.rate(by_season[season], priors.get(season - 1), season_params)

    rows = []
    cache_ratings = {}
    for game in games:
        season, week = nflverse.as_int(game["season"]), nflverse.as_int(game["week"])
        if season is None or not (FIRST <= season <= LAST):
            continue
        spread, total = nflverse.as_float(game.get("spread_line")), nflverse.as_float(game.get("total_line"))
        hs, as_ = nflverse.as_float(game.get("home_score")), nflverse.as_float(game.get("away_score"))
        if spread is None or total is None or hs is None or as_ is None:
            continue
        home, away = gl._team(game["home_team"]), gl._team(game["away_team"])
        if (season, week) not in cache_ratings:
            history = [g for g in by_season[season] if g.week < week]
            cache_ratings[(season, week)] = (history, gl.rate(history, priors[season - 1], params))
        history, ratings = cache_ratings[(season, week)]
        prior_hist = by_season[season - 1]
        qh = gl.qb_adjustment(qbs, home, game.get("home_qb_id"), history, prior_hist, season, week, params, qb_k, qb_repl)
        qa = gl.qb_adjustment(qbs, away, game.get("away_qb_id"), history, prior_hist, season, week, params, qb_k, qb_repl)
        roof = (game.get("roof") or "").strip()
        row = gl.game_features(
            ratings[home], ratings[away],
            neutral=(game.get("location") or "Home").strip().lower() == "neutral",
            home_rest=nflverse.as_float(game.get("home_rest")),
            away_rest=nflverse.as_float(game.get("away_rest")),
            div_game=(game.get("div_game") or "0") == "1",
            qb_home=qh, qb_away=qa,
            out_home=inj.starters_out(season, week, home), out_away=inj.starters_out(season, week, away),
            outdoor=roof in ("outdoors", "open"),
            wind_mph=nflverse.as_float(game.get("wind")), temp_f=nflverse.as_float(game.get("temp")),
        )
        row.update({"season": season, "week": week, "game_id": game["game_id"],
               "margin": hs - as_, "total": hs + as_, "spread": spread, "total_line": total,
               "home_ml": nflverse.as_float(game.get("home_moneyline")),
               "away_ml": nflverse.as_float(game.get("away_moneyline")),
               "home_spread_odds": nflverse.as_float(game.get("home_spread_odds")),
               "away_spread_odds": nflverse.as_float(game.get("away_spread_odds")),
               "over_odds": nflverse.as_float(game.get("over_odds")),
               "under_odds": nflverse.as_float(game.get("under_odds"))})
        rows.append(row)
    return rows


def ols(X, y):
    X1 = np.column_stack([np.ones(len(X)), X])
    beta, *_ = np.linalg.lstsq(X1, y, rcond=None)
    return beta


def predict(beta, X):
    return beta[0] + X @ beta[1:]


def oos_predictions(rows, cols, target):
    """Leave-one-season-out predictions on the fit seasons; fit-season model
    applied to every later season."""
    seasons = np.array([r["season"] for r in rows])
    X = np.array([[r[c] for c in cols] for r in rows], dtype=float)
    y = np.array([r[target] for r in rows], dtype=float)
    fit = np.isin(seasons, list(FIT))
    pred = np.zeros(len(rows))
    for s in FIT:
        train = fit & (seasons != s)
        beta = ols(X[train], y[train])
        pred[seasons == s] = predict(beta, X[seasons == s])
    beta = ols(X[fit], y[fit])
    later = ~fit
    pred[later] = predict(beta, X[later])
    return pred, beta


def blend_weight(model, market, y, mask):
    """w in fair = w*model + (1-w)*market, least squares on the masked rows."""
    d = model[mask] - market[mask]
    r = y[mask] - market[mask]
    return float(np.dot(d, r) / np.dot(d, d)) if np.dot(d, d) else 0.0


def mae(a, b):
    return float(np.mean(np.abs(a - b)))


def evaluate(rows, cols, target, line_key, label):
    seasons = np.array([r["season"] for r in rows])
    y = np.array([r[target] for r in rows], dtype=float)
    market = np.array([r[line_key] for r in rows], dtype=float)
    model, beta = oos_predictions(rows, cols, target)
    fit = np.isin(seasons, list(FIT))
    w = blend_weight(model, market, y, fit)
    out = {"label": label, "cols": cols, "w": w, "beta": beta.tolist()}
    for name, sel in (("fit", fit), ("choose", np.isin(seasons, CHOOSE)), ("confirm", np.isin(seasons, CONFIRM))):
        fair = w * model[sel] + (1 - w) * market[sel]
        out[name] = {"n": int(sel.sum()), "market": mae(y[sel], market[sel]),
                     "model": mae(y[sel], model[sel]), "blend": mae(y[sel], fair)}
    return out, model


def ats(rows, model, target, line_key, thresholds, sel_seasons):
    """Hit rate betting the model's side when |model - line| >= t, pushes out."""
    out = {}
    for t in thresholds:
        wins = losses = 0
        for r, m in zip(rows, model):
            if r["season"] not in sel_seasons:
                continue
            line = r[line_key]
            d = m - line
            if abs(d) < t:
                continue
            result = r[target] - line
            if result == 0:
                continue
            if (result > 0) == (d > 0):
                wins += 1
            else:
                losses += 1
        n = wins + losses
        out[t] = (wins, n, wins / n if n else float("nan"))
    return out


SETS_MARGIN = {
    "ratings (EPA) + home": ["e_epa", "hfa"],
    "+ pass/rush split": ["e_pass", "e_rush", "hfa"],
    "+ success": ["e_pass", "e_rush", "e_success", "hfa"],
    "+ QB": ["e_pass", "e_rush", "e_success", "hfa", "qb_diff"],
    "+ rest/bye (shipped)": list(gl.MARGIN_FEATURES),
    "+ injuries": ["e_pass", "e_rush", "e_success", "hfa", "qb_diff", "rest", "bye", "short",
                   "inj_ol_diff", "inj_skill_diff", "inj_front_diff", "inj_secondary_diff"],
    "wp-filtered EPA instead": ["e_wp", "e_success", "hfa", "qb_diff", "rest", "bye", "short"],
}
SETS_TOTAL = {
    "ratings (EPA)": ["s_epa"],
    "+ pass/rush + pace": ["s_pass", "s_rush", "s_plays"],
    "+ success": ["s_pass", "s_rush", "s_plays", "s_success"],
    "+ QB": ["s_pass", "s_rush", "s_plays", "s_success", "qb_sum"],
    "+ weather/dome (shipped)": list(gl.TOTAL_FEATURES),
    "+ injuries": ["s_pass", "s_rush", "s_plays", "s_success", "qb_sum", "wind", "cold", "dome",
                   "inj_ol_sum", "inj_skill_sum", "inj_front_sum", "inj_secondary_sum"],
    "+ division": ["s_pass", "s_rush", "s_plays", "s_success", "qb_sum", "wind", "cold", "dome", "div"],
}


def report(rows):
    results = {}
    for target, line_key, sets in (("margin", "spread", SETS_MARGIN), ("total", "total_line", SETS_TOTAL)):
        print(f"\n== {target} (MAE; lower is better)")
        print(f"{'features':28s} {'w':>5s} | {'fit mkt':>7s} {'blend':>6s} | {'24-25 mkt':>9s} {'model':>6s} {'blend':>6s} | {'2026 mkt':>8s} {'model':>6s} {'blend':>6s}")
        for label, cols in sets.items():
            res, model = evaluate(rows, cols, target, line_key, label)
            results[(target, label)] = (res, model)
            f, c, k = res["fit"], res["choose"], res["confirm"]
            print(f"{label:28s} {res['w']:5.2f} | {f['market']:7.3f} {f['blend']:6.3f} | {c['market']:9.3f} {c['model']:6.3f} {c['blend']:6.3f} | {k['market']:8.3f} {k['model']:6.3f} {k['blend']:6.3f}")
    return results


def teaser_legs(rows, years):
    """6-point teaser legs through 3 and 7: favorites of 7.5-8.5 and underdogs
    of 1.5-2.5. Returns (won, decided)."""
    won = n = 0
    for r in rows:
        if r["season"] not in years:
            continue
        leg = gl.teaser_leg(r["spread"])
        if leg is None:
            continue
        side_margin = r["margin"] if leg["home"] else -r["margin"]
        covered = side_margin + leg["line"]
        if covered == 0:
            continue
        n += 1
        won += covered > 0
    return won, n


def emit(rows):
    """The GAME_MODEL constants: coefficients fitted on 2016-2025, and the
    backtest numbers the app quotes."""
    seasons = np.array([r["season"] for r in rows])
    train = seasons <= 2025
    model = {"rating": {"decay": gl.RatingParams().decay, "prior_games": gl.RatingParams().prior_games,
                        "regress": gl.RatingParams().regress, "adjust_rounds": gl.RatingParams().adjust_rounds},
             "qb": {"k": 300.0, "replacement": -0.1}}
    backtest = {}
    for key, target, line_key, cols in (("margin", "margin", "spread", gl.MARGIN_FEATURES),
                                        ("total", "total", "total_line", gl.TOTAL_FEATURES)):
        X = np.array([[r[c] for c in cols] for r in rows], dtype=float)
        y = np.array([r[target] for r in rows], dtype=float)
        beta = ols(X[train], y[train])
        model[key] = {"intercept": round(float(beta[0]), 4), **{c: round(float(b), 4) for c, b in zip(cols, beta[1:])}}
        res, oos = evaluate(rows, list(cols), target, line_key, key)
        side = {name: ats(rows, oos, target, line_key, [1], set(years))[1]
                for name, years in (("2016-23", FIT), ("2024-25", CHOOSE), ("2026", CONFIRM))}
        backtest[key] = {
            "games": int(len(rows)),
            "mae_market": round(res["choose"]["market"], 2), "mae_model": round(res["choose"]["model"], 2),
            "mae_market_2026": round(res["confirm"]["market"], 2), "mae_model_2026": round(res["confirm"]["model"], 2),
            "model_side_hit": {k: round(v[2], 3) for k, v in side.items()},
        }
    legs = {name: teaser_legs(rows, set(years)) for name, years in
            (("2016-23", FIT), ("2024-25", CHOOSE), ("2026", CONFIRM))}
    won = sum(w for w, _ in legs.values()); n = sum(k for _, k in legs.values())
    model["teaser"] = {"points": 6, "legs": n, "hit_rate": round(won / n, 3),
                       "by_period": {k: {"won": w, "legs": d, "hit_rate": round(w / d, 3)} for k, (w, d) in legs.items()}}
    model["backtest"] = backtest
    print(json.dumps(model, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--grid", action="store_true", help="search rating parameters")
    ap.add_argument("--emit", action="store_true", help="print the GAME_MODEL constants")
    args = ap.parse_args(argv)
    games, pbp, snaps, injuries = load(pathlib.Path(args.cache))

    if args.grid:
        best = None
        for decay in (1.0, 0.9, 0.8):
            for prior_games in (2.0, 4.0, 8.0):
                for regress in (0.4, 0.6, 0.8):
                    p = gl.RatingParams(decay=decay, prior_games=prior_games, regress=regress)
                    rows = features(games, pbp, snaps, injuries, p, 300.0, -0.1)
                    res, _ = evaluate(rows, ["e_pass", "e_rush", "e_success", "hfa"], "margin", "spread", "grid")
                    print(f"decay {decay} prior {prior_games} regress {regress}: fit model MAE {res['fit']['model']:.3f}")
                    if best is None or res["fit"]["model"] < best[0]:
                        best = (res["fit"]["model"], p)
        print("best", best)
        return 0

    rows = features(games, pbp, snaps, injuries, gl.RatingParams(), 300.0, -0.1)
    if args.emit:
        emit(rows)
        return 0
    print(f"{len(rows)} games with closing lines, {FIRST}-{LAST}")
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
