/**
 * The track record: re-scoring frozen cards and settling their bets.
 *
 *   npm run test:record
 */

import assert from 'node:assert/strict';

import type { Recommendation, Results, ResultsEntry, ResultsWeek } from '../../api/schemas';
import { DEFAULT_LINE_MODEL } from '../chance';
import {
  band,
  CHANCE_BANDS,
  chanceBand,
  CLV_LABELS,
  gradeEntry,
  modelWeightFit,
  summarize,
  type GradedBet,
  type GradedNoLine,
} from '../record';

const tests: Array<[string, () => void]> = [];
const test = (name: string, run: () => void) => tests.push([name, run]);
const near = (a: number, b: number, tol: number) => assert.ok(Math.abs(a - b) < tol, `${a} != ${b}`);

const WEEK: ResultsWeek = {
  weights: { softness: 0.45, usage: 0.35, confidence: 0.2 },
  line_weight: 0.2,
  line_model: DEFAULT_LINE_MODEL,
  cards: {},
};

function card(overrides: Partial<Recommendation> = {}): Omit<Recommendation, 'rationale'> {
  return {
    id: 'g~te_receiving_yards~te1',
    game_id: 'g',
    week: 14,
    kickoff: '2026-12-13T18:00:00Z',
    market: 'te_receiving_yards',
    market_label: 'Receiving Yards',
    metric: 'receiving_yards',
    position: 'TE',
    player: {
      id: 'te1', name: 'Travis Kelce', team: 'KC', position: 'TE', role: 'primary',
      depth: 1, status: 'active', games: 10, share: 0.24, share_of: 'targets',
      per_game: 60, unit: 'yds',
    },
    defense: {
      team: 'DEN', allowed_per_game: 70, softness_rank: 3, games: 10,
      blend_weight: 1, current: 70, prior: null,
    },
    projection: 66,
    td_prob: null,
    log: [70, 40, 80, 55, 65, 90, 30, 60, 75, 35],
    score: 0.9,
    components: { softness: 0.9, usage: 0.8, confidence: 1 },
    ...overrides,
  };
}

function entry(
  actual: number | null,
  quotes: ResultsEntry['quotes'] = { fanduel: [54.5, -110, -110] },
  overrides: Partial<Recommendation> = {},
  status: 'pending' | 'final' | 'void' = 'final',
): ResultsEntry {
  return {
    card: card(overrides),
    quotes,
    quotes_at: '2026-12-13T16:30:00Z',
    snapshot_at: '2026-12-13T17:30:00Z',
    result: { status, actual },
  };
}

const bet = (e: ResultsEntry, week = WEEK) => gradeEntry(e, week) as GradedBet;

// --------------------------------------------------------------------------

test('closing-line value: the bet price against the close, only when both were seen', () => {
  const withClose = (close: ResultsEntry['quotes'], closeAt = '2026-12-13T16:30:00Z') => ({
    ...entry(70, { fanduel: [54.5, -110, -110] }),
    quotes_at: '2026-12-13T09:00:00Z',
    close_quotes: close,
    close_at: closeAt,
  });
  assert.equal(bet(withClose({ fanduel: [57.5, -110, -110] })).clv, 'beat');
  assert.equal(bet(withClose({ fanduel: [52.5, -110, -110] })).clv, 'lost');
  assert.equal(bet(withClose({ fanduel: [54.5, -110, -110] })).clv, 'same');
  assert.equal(bet(withClose({ fanduel: [54.5, -130, +100] })).clv, 'beat', 'a shorter over at the same line');
  assert.equal(bet(entry(70)).clv, null, 'no close');
  const sameFetch = { ...withClose({ fanduel: [54.5, -110, -110] }), quotes_at: '2026-12-13T16:30:00Z' };
  assert.equal(bet(sameFetch).clv, null, 'the price is the close: nothing to compare');
  const results: Results = {
    season: 2026,
    weeks: { '14': { ...WEEK, cards: {
      a: { ...withClose({ fanduel: [57.5, -110, -110] }), card: card({ id: 'a' }) },
      b: { ...withClose({ fanduel: [52.5, -110, -110] }), card: card({ id: 'b' }) },
      c: { ...entry(70), card: card({ id: 'c' }) },
    } } },
  };
  const s = summarize(results);
  assert.deepEqual(s.byClv.map((r) => [r.label, r.count]), [[CLV_LABELS.beat, 1], [CLV_LABELS.lost, 1]]);
});

test('model weight fit: log loss of the blend, pushes and unknowns left out', () => {
  const b = (chance: number | null, pBook: number | null, outcome: 'win' | 'loss' | 'push') =>
    ({ chance, pBook, outcome }) as GradedBet;
  const bets = [b(0.8, 0.5, 'win'), b(0.7, 0.5, 'win'), b(0.6, 0.5, 'loss'), b(0.9, 0.5, 'push'), b(null, 0.5, 'win')];
  const fit = modelWeightFit(bets, [0, 1]);
  assert.equal(fit[0]!.bets, 3);
  near(fit[0]!.logLoss, -Math.log(0.5), 1e-9);
  near(fit[1]!.logLoss, -(Math.log(0.8) + Math.log(0.7) + Math.log(0.4)) / 3, 1e-9);
});

test('movement: bets split by which way the best line moved, unknown left out', () => {
  const withOpen = (open: ResultsEntry['quotes'], id: string, quotes?: ResultsEntry['quotes']) => ({
    ...entry(63, quotes),
    card: card({ id }),
    open_quotes: open,
  });
  assert.equal(bet(withOpen({ fanduel: [52.5, -110, -110] }, 'a')).move, 'toward', 'up from 52.5');
  assert.equal(bet(withOpen({ fanduel: [56.5, -110, -110] }, 'b')).move, 'against');
  const otherBook = withOpen({ draftkings: [57.5, -110, -110] }, 'c', {
    fanduel: [54.5, -110, -110], draftkings: [58.5, -110, -110],
  });
  assert.equal(bet(otherBook).move, 'none', 'a second fetch happened; the best book did not move');
  assert.equal(bet(entry(63)).move, null, 'one fetch: unknown');
  const results: Results = {
    season: 2026,
    weeks: {
      '14': {
        ...WEEK,
        cards: {
          a: withOpen({ fanduel: [52.5, -110, -110] }, 'a'),
          b: withOpen({ fanduel: [56.5, -110, -110] }, 'b'),
          d: { ...entry(63), card: card({ id: 'd' }) },
        },
      },
    },
  };
  const summary = summarize(results);
  assert.deepEqual(summary.byMove.map((b) => [b.label, b.count]), [
    ['Line moved our way', 1],
    ['Line moved against us', 1],
  ]);
  const quiet: Results = { season: 2026, weeks: { '14': { ...WEEK, cards: { d: entry(63) } } } };
  assert.deepEqual(summarize(quiet).byMove, [], 'nothing to show until a line has moved');
});

test('calibration: bets grouped by our chance, beside the books\' chance', () => {
  const one = bet(entry(63));
  assert.ok(one.chance !== null && one.chance > 0.5, 'a 66 projection over 54.5');
  near(one.pBook!, 0.5, 1e-9);
  const results: Results = {
    season: 2026,
    weeks: {
      '14': {
        ...WEEK,
        cards: {
          a: { ...entry(63), card: card({ id: 'a' }) },
          b: { ...entry(40), card: card({ id: 'b' }) },
          c: { ...entry(10, { fanduel: [90.5, -110, -110] }), card: card({ id: 'c' }) },
        },
      },
    },
  };
  const summary = summarize(results);
  const labels = summary.byChance.map((b) => b.label);
  assert.deepEqual(labels, [...labels].sort((x, y) => CHANCE_BANDS.findIndex(([l]) => l === x) - CHANCE_BANDS.findIndex(([l]) => l === y)));
  assert.equal(summary.byChance.reduce((a, b) => a + b.count, 0), 3);
  const top = summary.byChance[0]!;
  assert.ok(top.avgChance! > top.avgBook! - 1e-9);
  assert.equal(chanceBand(0.7), '70% or more');
  assert.equal(chanceBand(0.69), '60–69%');
  assert.equal(chanceBand(0.12), 'Under 40%');
});

test('settling: over, under, push on the best line', () => {
  assert.equal(bet(entry(63)).outcome, 'win');
  assert.equal(bet(entry(41)).outcome, 'loss');
  assert.equal(bet(entry(55, { fanduel: [55, -110, -110] })).outcome, 'push');
  assert.equal(bet(entry(55, { fanduel: [55, -110, -110] })).profit, 0);
});

test('settling: the best-EV book is the one bet', () => {
  const graded = bet(entry(55, { fanduel: [54.5, -110, -110], draftkings: [58.5, -110, -110] }));
  assert.equal(graded.book, 'fanduel', 'four yards lower at the same price');
  assert.equal(graded.line, 54.5);
  assert.equal(graded.outcome, 'win', 'would have lost at 58.5');
});

test('profit: decimal odds minus one on a win, a unit on a loss', () => {
  assert.ok(Math.abs(bet(entry(63, { fanduel: [54.5, -110, -110] })).profit - 100 / 110) < 1e-12);
  assert.ok(Math.abs(bet(entry(63, { fanduel: [54.5, 150, -190] })).profit - 1.5) < 1e-12);
  assert.equal(bet(entry(10, { fanduel: [54.5, 150, -190] })).profit, -1);
});

test('anytime TD: one touchdown wins at the yes price', () => {
  const td = { market: 'te_anytime_td', market_label: 'Anytime TD', metric: 'rushing_tds_receiving_tds', td_prob: 0.45, projection: 0.6, log: [0, 1, 0, 1, 0] };
  const won = bet(entry(1, { fanduel: [null, 140, -180] }, td));
  assert.equal(won.outcome, 'win');
  assert.ok(Math.abs(won.profit - 1.4) < 1e-12);
  assert.equal(bet(entry(0, { fanduel: [null, 140, -180] }, td)).outcome, 'loss');
  assert.equal(bet(entry(2, { fanduel: [null, 140, -180] }, td)).outcome, 'win');
});

test('no quotes: measured on beating his average instead', () => {
  const graded = gradeEntry(entry(65, {}), WEEK) as GradedNoLine;
  assert.equal(graded.kind, 'noline');
  assert.equal(graded.outcome, 'win', '65 against a 60 average');
  assert.equal(graded.score, 0.9, 'the pipeline score, with no line to fold in');
});

test('pending and voided cards are not graded', () => {
  assert.equal(gradeEntry(entry(null, undefined, {}, 'pending'), WEEK), null);
  assert.equal(gradeEntry(entry(null, undefined, {}, 'void'), WEEK), null);
});

test('bands follow the score as shown', () => {
  assert.equal(band(1), '90+');
  assert.equal(band(0.896), '90+', 'shows as 90');
  assert.equal(band(0.8), '80–89');
  assert.equal(band(0.795), '80–89', 'shows as 80');
  assert.equal(band(0.794), '70–79', 'shows as 79');
  assert.equal(band(0.71), '70–79');
  assert.equal(band(0.2), 'Under 70');
});

test('summary: counts, hit rate and ROI per band', () => {
  const results: Results = {
    season: 2026,
    weeks: {
      '14': {
        ...WEEK,
        cards: {
          a: entry(63, { fanduel: [54.5, 100, -120] }, { id: 'a' }),
          b: entry(41, { fanduel: [54.5, 100, -120] }, { id: 'b' }),
          c: entry(70, { fanduel: [54.5, 100, -120] }, { id: 'c' }),
          d: entry(70, {}, { id: 'd' }),
          e: entry(null, undefined, { id: 'e' }, 'pending'),
          f: entry(null, undefined, { id: 'f' }, 'void'),
        },
      },
    },
  };
  const summary = summarize(results);
  assert.equal(summary.bets.length, 3);
  assert.equal(summary.noLine.length, 1);
  assert.equal(summary.pending, 1);
  assert.equal(summary.voided, 1);
  assert.equal(summary.all.wins, 2);
  assert.equal(summary.all.losses, 1);
  assert.ok(Math.abs(summary.all.hitRate! - 2 / 3) < 1e-12);
  assert.ok(Math.abs(summary.all.units - 1) < 1e-12, '+1 +1 -1 at even money');
  assert.ok(Math.abs(summary.all.roi! - 1 / 3) < 1e-12);
  const total = summary.byScore.reduce((a, b) => a + b.count, 0);
  assert.equal(total, 3, 'every bet lands in exactly one band');
  assert.equal(summary.byMarket[0]!.label, 'TE Receiving Yards');
  assert.equal(summary.noLineByScore[0]!.wins, 1);
});

test('overrides: a stricter cap re-scores the same bets lower', () => {
  const results: Results = {
    season: 2026,
    weeks: { '14': { ...WEEK, cards: { a: entry(63, { fanduel: [62.5, -110, -110] }, { id: 'a', score: 0.98 }) } } },
  };
  const now = summarize(results).bets[0]!;
  const strict = summarize(results, { fair_ceiling: 0.6 }).bets[0]!;
  assert.ok(strict.score < now.score, `${strict.score} vs ${now.score}`);
  const noLine = summarize(results, { line_weight: 0 }).bets;
  assert.equal(noLine.length, 0, 'with no line weight there is no line-aware bet');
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
