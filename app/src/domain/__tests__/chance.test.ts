/**
 * His chance of clearing a line, and what it is worth at a price.
 *
 *   npm run test:chance
 */

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import type { Recommendation } from '../../api/schemas';
import {
  americanToDecimal,
  chanceOver,
  chanceTd,
  countOver,
  DEFAULT_LINE_MODEL,
  expectedValue,
  gammaOver,
  gammaP,
  noVig,
  poissonOver,
  yardsCv,
} from '../chance';

const tests: Array<[string, () => void]> = [];
const test = (name: string, run: () => void) => tests.push([name, run]);
const near = (actual: number, expected: number, tol = 1e-6, msg?: string) =>
  assert.ok(Math.abs(actual - expected) < tol, `${msg ?? ''} ${actual} != ${expected}`);

function card(overrides: Partial<Recommendation> = {}, player: Partial<Recommendation['player']> = {}): Recommendation {
  return {
    id: 'x',
    game_id: 'g',
    week: 13,
    kickoff: '2026-11-29T18:00:00Z',
    market: 'wr_receptions',
    market_label: 'Receptions',
    metric: 'receptions',
    position: 'WR',
    player: {
      id: 'p', name: 'Some Receiver', team: 'KC', position: 'WR', role: 'primary',
      depth: 1, status: 'Active', games: 10, share: 0.24, share_of: 'targets',
      per_game: 3.6, unit: 'rec', ...player,
    },
    defense: {
      team: 'DEN', allowed_per_game: 14, softness_rank: 3, games: 10,
      blend_weight: 1, current: 14, prior: null,
    },
    projection: 3.6,
    td_prob: null,
    score: 0.98,
    components: { softness: 1, usage: 0.95, confidence: 1 },
    rationale: '.',
    ...overrides,
  };
}

/** P(n, x) for whole n, in closed form. */
function gammaPInt(n: number, x: number): number {
  let term = 1;
  let sum = 0;
  for (let k = 0; k < n; k++) {
    if (k) term *= x / k;
    sum += term;
  }
  return 1 - Math.exp(-x) * sum;
}

// --------------------------------------------------------------------------

test('prices: decimal odds, no-vig, and break-even', () => {
  near(americanToDecimal(-150), 1 + 100 / 150);
  assert.equal(americanToDecimal(150), 2.5);
  assert.equal(americanToDecimal(100), 2);
  assert.equal(noVig(-110, -110), 0.5);
  near(noVig(-150, null), 0.6);
  near(expectedValue(0.6, -150), 0, 1e-12, '-150 breaks even at 60%');
  near(expectedValue(0.5, 100), 0, 1e-12, '+100 breaks even at 50%');
  assert.ok(expectedValue(0.55, -150) < 0, '55% at -150 loses money');
  assert.ok(expectedValue(0.55, 100) > 0, '55% at +100 makes money');
});

test('gamma: incomplete gamma against closed forms, both branches', () => {
  near(gammaP(1, 2), 1 - Math.exp(-2), 1e-10);
  near(gammaP(2, 2), gammaPInt(2, 2), 1e-10);
  near(gammaP(10, 5), gammaPInt(10, 5), 1e-10, 'series branch');
  near(gammaP(10, 15), gammaPInt(10, 15), 1e-10, 'continued fraction branch');
  near(gammaP(0.5, 1), 0.8427007929497149, 1e-9, 'erf(1)');
  assert.equal(gammaP(3, 0), 0);
});

test('gamma: right-skewed, so the median sits below the average', () => {
  assert.ok(gammaOver(60, 36, 60) < 0.5);
  assert.ok(gammaOver(60, 36, 54.5) > gammaOver(60, 36, 60));
  assert.equal(gammaOver(60, 0, 54.5), 1);
  assert.equal(gammaOver(0, 10, 5), 0);
});

test('poisson: tail above a half line, a whole line pushes half', () => {
  const m = 3.6;
  const pmf = (k: number) => (Math.exp(-m) * m ** k) / [1, 1, 2, 6, 24][k]!;
  near(poissonOver(m, 3.5), 1 - (pmf(0) + pmf(1) + pmf(2) + pmf(3)), 1e-12);
  near(poissonOver(m, 4), 1 - (pmf(0) + pmf(1) + pmf(2) + pmf(3)) - pmf(4) / 2, 1e-12);
  near(poissonOver(m, 0.5), 1 - pmf(0), 1e-12);
  assert.ok(poissonOver(3.6, 3.5) < 0.5, '3.6 per game does not clear 3.5 most of the time');
});

test('chance: his hit rate blends with the distribution, K pseudo-games strong', () => {
  // Averages 3.6 but goes over 3.5 in only half his games.
  const c = card({ log: [2, 3, 3, 4, 5, 3, 4, 3, 5, 4] });
  const got = chanceOver(c, 3.5)!;
  assert.equal(got.hits, 5);
  assert.equal(got.games, 10);
  near(got.pDist, poissonOver(3.6, 3.5), 1e-12);
  near(got.p, (5 + 4 * got.pDist) / 14, 1e-12);
  assert.ok(got.p < 0.5);
});

test('chance: hits are his real games; the matchup moves the distribution', () => {
  const log = [3, 3, 3, 4, 4, 4];
  const neutral = card({ log, projection: 3.5 }, { per_game: 3.5 });
  const soft = card({ log, projection: 4.5 }, { per_game: 3.5 });
  const a = chanceOver(neutral, 3.5)!;
  const b = chanceOver(soft, 3.5)!;
  assert.equal(a.hits, 3);
  assert.equal(b.hits, 3, 'a 3-catch game is not over 3.5, however soft the defense');
  assert.ok(b.pDist > a.pDist && b.p > a.p, 'but the soft matchup still lifts his chance');
});

test('chance: yardage spread comes from his log, shrunk toward the default', () => {
  const steady = card(
    { market: 'wr_receiving_yards', metric: 'receiving_yards', projection: 60, log: [58, 60, 62, 59, 61, 60] },
    { per_game: 60, unit: 'yds' },
  );
  const boomBust = card(
    { market: 'wr_receiving_yards', metric: 'receiving_yards', projection: 60, log: [10, 120, 15, 110, 20, 85] },
    { per_game: 60, unit: 'yds' },
  );
  // A line well under his average is safer for the steady receiver.
  assert.ok(chanceOver(steady, 45.5)!.pDist > chanceOver(boomBust, 45.5)!.pDist);
});

test('chance: no log is the distribution alone; no projection is nothing', () => {
  const got = chanceOver(card({ log: undefined }), 3.5)!;
  assert.equal(got.p, got.pDist);
  assert.equal(got.games, 0);
  assert.equal(chanceOver(card({ projection: null }), 3.5), null);
});

test('chance: anytime TD counts games with a touchdown', () => {
  const td = card({ market: 'wr_anytime_td', metric: 'rushing_tds_receiving_tds', td_prob: 0.4, log: [0, 1, 0, 2, 0, 0] });
  const got = chanceTd(td, DEFAULT_LINE_MODEL)!;
  assert.equal(got.hits, 2);
  near(got.p, (2 + 4 * 0.4) / 10, 1e-12);
  assert.equal(chanceTd(card({ td_prob: null, projection: null })), null);
});

test('counts: dispersion widens or narrows the tails; whole lines push half', () => {
  assert.ok(countOver(5, 2, 8.5) > poissonOver(5, 8.5));
  assert.ok(poissonOver(5, 8.5) > countOver(5, 0.6, 8.5));
  near(countOver(5, 1, 4.5), poissonOver(5, 4.5), 1e-12);
  for (const d of [0.7, 2]) {
    const at = countOver(3, d, 2.5) - countOver(3, d, 3.5);
    near(countOver(3, d, 3), countOver(3, d, 3.5) + at / 2, 1e-12);
  }
});

test('yards spread: market, then metric (older payloads), then default', () => {
  const model = { ...DEFAULT_LINE_MODEL, yards_cv: { wr_receiving_yards: 1.1, receiving_yards: 0.9, default: 0.6 } };
  assert.equal(yardsCv(model, { market: 'wr_receiving_yards', metric: 'receiving_yards' }), 1.1);
  assert.equal(yardsCv(model, { market: 'te_receiving_yards', metric: 'receiving_yards' }), 0.9);
  assert.equal(yardsCv(model, { market: 'rb_rushing_yards', metric: 'rushing_yards' }), 0.6);
  assert.equal(yardsCv(DEFAULT_LINE_MODEL, { market: 'qb_passing_yards', metric: 'passing_yards' }), 0.3);
});

test('parity: the pipeline port gives the same chances (shared fixture)', () => {
  const path = join(import.meta.dirname, '..', '..', '..', '..', 'pipeline', 'tests', 'fixtures', 'chance_parity.json');
  const data = JSON.parse(readFileSync(path, 'utf8'));
  assert.ok(data.cases.length > 100);
  for (const c of data.cases) {
    const model = data.models[c.model];
    const rec = card({
      market: c.card.market, metric: c.card.metric, projection: c.card.projection,
      td_prob: c.card.td_prob, log: c.card.log,
    }, { per_game: c.card.player.per_game });
    const got = c.line === null ? chanceTd(rec, model)! : chanceOver(rec, c.line, model)!;
    const where = `${c.card.market} ${c.model} line ${c.line}`;
    near(got.p, c.p, 1e-7, where);
    near(got.pDist, c.p_dist, 1e-7, where);
  }
});

// --------------------------------------------------------------------------

let failures = 0;
for (const [name, run] of tests) {
  try {
    run();
    console.log(`  ok   ${name}`);
  } catch (error) {
    failures += 1;
    console.error(`  FAIL ${name}\n       ${error instanceof Error ? error.message : error}`);
  }
}
console.log(`\n${tests.length - failures}/${tests.length} passed`);
process.exit(failures ? 1 : 0);
