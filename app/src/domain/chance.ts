/**
 * His chance of clearing a sportsbook line, and what that is worth at a price.
 *
 * Two pieces of evidence, blended:
 *
 *   1. How often he has actually cleared it, in the games his average came
 *      from (with a teammate out, the games since; see usage.py). A receiver
 *      averaging 3.6 catches who clears 3.5 in half his games is a coin flip,
 *      whatever his average says.
 *   2. A distribution around the projection -- his average stretched by the
 *      matchup -- which is where a soft defense or a bigger role comes in.
 *      Counts (receptions, carries, passing TDs) are Poisson, or a negative
 *      binomial / binomial where the market swings more / less than Poisson
 *      (`count_dispersion`). Yards are Gamma: right-skewed like real yardage,
 *      so the median sits below the average. Its spread is his own
 *      game-to-game spread, scaled to the projection and shrunk toward the
 *      market's default (`yards_cv`) while his log is short.
 *
 *   p_model = (hits + K * p_dist) / (games + K)          K = hit_prior_games
 *
 * The books know things we do not, so the chance used for pricing leans
 * toward theirs, and the price turns it into expected value per unit staked:
 *
 *   p  = model_weight * p_model + (1 - model_weight) * p_book (no-vig)
 *   EV = p * decimal_odds - 1
 *
 * A -150 over needs p > 60% to break even; a +100 over only 50%.
 *
 * The numbers come from the payload's line_model (pipeline/props/transform/
 * props.py), fitted against what happened; pipeline/props/chance.py is a port
 * of this file, and a shared fixture (pipeline/tests/fixtures/
 * chance_parity.json) keeps the two in step.
 *
 * Pure -- no React, no network -- so chance.test.ts runs it under plain tsx.
 */

import type { LineModel, PropsPayload, Recommendation } from '../api/schemas';

/** The model for a payload that publishes none (data from before it). */
export const DEFAULT_LINE_MODEL: LineModel = {
  ev_scale: 0.1,
  fair_ceiling: 0.8,
  model_weight: 0.5,
  hit_prior_games: 4,
  yards_cv: { passing_yards: 0.3, default: 0.6 },
};

export function lineModel(payload: Pick<PropsPayload, 'line_model'> | undefined | null): LineModel {
  return payload?.line_model ?? DEFAULT_LINE_MODEL;
}

// --------------------------------------------------------------------------
// Prices

/** -150 -> 0.6, +150 -> 0.4. */
export function americanToProb(price: number): number {
  return price < 0 ? -price / (-price + 100) : 100 / (price + 100);
}

/** -150 -> 1.667, +150 -> 2.5: the total returned per unit staked on a win. */
export function americanToDecimal(price: number): number {
  return price < 0 ? 1 + 100 / -price : 1 + price / 100;
}

/** P(over / yes) with the book's margin removed when both sides are posted. */
export function noVig(over: number, under: number | null): number {
  const pOver = americanToProb(over);
  if (under === null) return pOver;
  const pUnder = americanToProb(under);
  return pOver / (pOver + pUnder);
}

export function expectedValue(p: number, price: number): number {
  return p * americanToDecimal(price) - 1;
}

// --------------------------------------------------------------------------
// Distributions

/** ln Γ(x), Lanczos approximation. */
function logGamma(x: number): number {
  const g = [
    76.18009172947146, -86.50532032941677, 24.01409824083091, -1.231739572450155,
    0.1208650973866179e-2, -0.5395239384953e-5,
  ];
  let y = x;
  const tmp = x + 5.5 - (x + 0.5) * Math.log(x + 5.5);
  let ser = 1.000000000190015;
  for (const c of g) ser += c / ++y;
  return -tmp + Math.log((2.5066282746310005 * ser) / x);
}

/** Regularized lower incomplete gamma P(a, x). */
export function gammaP(a: number, x: number): number {
  if (x <= 0) return 0;
  if (x < a + 1) {
    // Series.
    let sum = 1 / a;
    let term = sum;
    for (let n = 1; n < 500; n++) {
      term *= x / (a + n);
      sum += term;
      if (Math.abs(term) < Math.abs(sum) * 1e-14) break;
    }
    return Math.min(1, sum * Math.exp(-x + a * Math.log(x) - logGamma(a)));
  }
  // Continued fraction for Q, Lentz's method.
  const tiny = 1e-300;
  let b = x + 1 - a;
  let c = 1 / tiny;
  let d = 1 / b;
  let h = d;
  for (let i = 1; i < 500; i++) {
    const an = -i * (i - a);
    b += 2;
    d = an * d + b;
    if (Math.abs(d) < tiny) d = tiny;
    c = b + an / c;
    if (Math.abs(c) < tiny) c = tiny;
    d = 1 / d;
    const delta = d * c;
    h *= delta;
    if (Math.abs(delta - 1) < 1e-14) break;
  }
  return Math.max(0, 1 - Math.exp(-x + a * Math.log(x) - logGamma(a)) * h);
}

/** P(X > line) for X ~ Gamma with this mean and standard deviation. */
export function gammaOver(mean: number, sd: number, line: number): number {
  if (mean <= 0) return 0;
  if (line < 0) return 1;
  if (sd <= 0) return mean > line ? 1 : 0;
  const shape = (mean * mean) / (sd * sd);
  const scale = (sd * sd) / mean;
  return 1 - gammaP(shape, line / scale);
}

/**
 * P(X > line) for X ~ Poisson(mean), with a push (X == line, whole-number
 * lines only) counted as half -- a refund is worth about half a win.
 */
export function poissonOver(mean: number, line: number): number {
  if (mean <= 0) return line < 0 ? 1 : 0;
  if (line < 0) return 1;
  const floor = Math.floor(line);
  let pmf = Math.exp(-mean);
  let cdf = 0;
  for (let k = 0; k < floor; k++) {
    cdf += pmf;
    pmf *= mean / (k + 1);
  }
  // pmf is now P(X == floor).
  return Number.isInteger(line) ? 1 - cdf - pmf / 2 : 1 - cdf - pmf;
}

/** P(X > line) from a pmf over 0..floor(line), a push counting half. */
function overFromPmf(pmf: (k: number) => number, line: number): number {
  if (line < 0) return 1;
  const floor = Math.floor(line);
  let cdf = 0;
  for (let k = 0; k < floor; k++) cdf += pmf(k);
  const at = pmf(floor);
  return Math.max(0, Number.isInteger(line) ? 1 - cdf - at / 2 : 1 - cdf - at);
}

/** Negative binomial with variance = dispersion x mean (dispersion > 1). */
export function negBinOver(mean: number, dispersion: number, line: number): number {
  if (mean <= 0) return line < 0 ? 1 : 0;
  if (dispersion <= 1) return poissonOver(mean, line);
  const r = mean / (dispersion - 1);
  const p = 1 / dispersion;
  const lgR = logGamma(r);
  return overFromPmf(
    (k) =>
      Math.exp(
        logGamma(k + r) - logGamma(k + 1) - lgR + r * Math.log(p) + k * Math.log(1 - p),
      ),
    line,
  );
}

/**
 * Binomial with variance = dispersion x mean (dispersion < 1). The trial count
 * is fractional in general, so the pmf uses Gamma functions; there is no mass
 * past it.
 */
export function binomialOver(mean: number, dispersion: number, line: number): number {
  if (mean <= 0) return line < 0 ? 1 : 0;
  if (dispersion >= 1) return poissonOver(mean, line);
  const q = 1 - dispersion;
  const n = mean / q;
  const lgN = logGamma(n + 1);
  return overFromPmf(
    (k) =>
      k > n
        ? 0
        : Math.exp(
            lgN - logGamma(k + 1) - logGamma(n - k + 1) + k * Math.log(q) + (n - k) * Math.log(1 - q),
          ),
    line,
  );
}

export function countOver(mean: number, dispersion: number, line: number): number {
  if (dispersion > 1) return negBinOver(mean, dispersion, line);
  if (dispersion < 1) return binomialOver(mean, dispersion, line);
  return poissonOver(mean, line);
}

/** The spread of his yardage relative to the projection: market, then metric
 * (all an older payload has), then default. */
export function yardsCv(model: LineModel, card: Pick<Recommendation, 'market' | 'metric'>): number {
  const table = model.yards_cv;
  return table[card.market] ?? table[card.metric] ?? table.default ?? 0.6;
}

// --------------------------------------------------------------------------
// His chance

export interface Chance {
  /** Model chance of the over (or of scoring, for anytime TD). */
  p: number;
  /** The distribution's chance on its own. */
  pDist: number;
  /** Games in his log over the line (pushes count half), and games in it. */
  hits: number;
  games: number;
}

const isYards = (metric: string) => metric.endsWith('_yards');

/** How far the matchup (and any boosted role) moves him off his average. */
function matchupFactor(card: Recommendation): number {
  const avg = card.player.per_game;
  return card.projection != null && avg > 0 ? card.projection / avg : 1;
}

/** Over/under markets: his chance of going over `line`. */
export function chanceOver(
  card: Recommendation,
  line: number,
  model: LineModel = DEFAULT_LINE_MODEL,
): Chance | null {
  const mean = card.projection;
  if (mean == null) return null;
  const raw = card.log ?? [];
  const n = raw.length;
  const k = Math.max(0, model.hit_prior_games);

  let pDist: number;
  if (isYards(card.metric)) {
    const cv = yardsCv(model, card);
    const prior = (cv * mean) ** 2;
    let variance = prior;
    if (n >= 2) {
      // His spread, on this matchup's scale.
      const factor = matchupFactor(card);
      const log = raw.map((v) => v * factor);
      const avg = log.reduce((a, b) => a + b, 0) / n;
      const sample = log.reduce((a, b) => a + (b - avg) ** 2, 0) / (n - 1);
      const ks = Math.max(0, model.spread_prior_games ?? k);
      variance = (n * sample + ks * prior) / (n + ks);
    }
    pDist = gammaOver(mean, Math.sqrt(variance), line);
  } else {
    pDist = countOver(mean, model.count_dispersion?.[card.market] ?? 1, line);
  }

  const hits = raw.reduce((a, v) => a + (v > line ? 1 : v === line ? 0.5 : 0), 0);
  const p = n + k > 0 ? (hits + k * pDist) / (n + k) : pDist;
  return { p, pDist, hits, games: n };
}

/** Anytime TD: his chance of scoring at least once. */
export function chanceTd(card: Recommendation, model: LineModel = DEFAULT_LINE_MODEL): Chance | null {
  const pDist =
    card.td_prob ?? (card.projection != null ? 1 - Math.exp(-Math.max(card.projection, 0)) : null);
  if (pDist == null) return null;
  const log = card.log ?? [];
  const n = log.length;
  const k = Math.max(0, model.hit_prior_games);
  const hits = log.filter((v) => v >= 1).length;
  const p = n + k > 0 ? (hits + k * pDist) / (n + k) : pDist;
  return { p, pDist, hits, games: n };
}
