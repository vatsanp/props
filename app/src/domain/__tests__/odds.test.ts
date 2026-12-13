/**
 * Sportsbook lines: matching them to cards, pricing them, and folding them
 * into the score.
 *
 *   npm run test:odds
 */

import assert from 'node:assert/strict';

import type { Odds, PropsPayload, Recommendation } from '../../api/schemas';
import { DEFAULT_LINE_MODEL, expectedValue } from '../chance';
import {
  americanToProb,
  bookShort,
  findQuote,
  formatAmerican,
  lineMove,
  linesFor,
  normalizeName,
  teamIdFromName,
  type BookLine,
  type Lines,
} from '../odds';
import { liveScore } from '../score';

const NOW = Date.parse('2026-11-29T16:00:00Z');
const KICKOFF = '2026-11-29T18:00:00Z';

const tests: Array<[string, () => void]> = [];
const test = (name: string, run: () => void) => tests.push([name, run]);

function card(overrides: Partial<Recommendation> = {}): Recommendation {
  return {
    id: '2026_13_DEN_KC~te_receiving_yards~te1',
    game_id: '2026_13_DEN_KC',
    week: 13,
    kickoff: KICKOFF,
    market: 'te_receiving_yards',
    market_label: 'Receiving Yards',
    metric: 'receiving_yards',
    position: 'TE',
    player: {
      id: 'te1', name: 'Travis Kelce', team: 'KC', position: 'TE', role: 'primary',
      depth: 1, status: 'Active', games: 10, share: 0.24, share_of: 'targets',
      per_game: 60, unit: 'yds',
    },
    defense: {
      team: 'DEN', allowed_per_game: 70, softness_rank: 3, games: 10,
      blend_weight: 1, current: 70, prior: null,
    },
    projection: 66,
    td_prob: null,
    score: 0.8,
    components: { softness: 0.9, usage: 0.8, confidence: 0.6 },
    rationale: '.',
    ...overrides,
  };
}

const PAYLOAD: Pick<PropsPayload, 'weights' | 'line_weight' | 'line_model'> = {
  weights: { softness: 0.45, usage: 0.35, confidence: 0.2 },
  line_weight: 0.2,
  line_model: DEFAULT_LINE_MODEL,
};

/** Lines whose best book has exactly this EV, to test the score on its own. */
function linesWithEv(ev: number): Lines {
  const book: BookLine = {
    book: 'fanduel', line: 54.5, over: -110, under: -110,
    chance: { p: 0.5, pDist: 0.5, hits: 5, games: 10 }, pBook: 0.5, pWin: 0.5, ev, open: null,
  };
  return {
    oddsMarket: 'player_reception_yds', isTd: false, books: [book],
    consensus: 54.5, impliedYes: null, best: book, move: null, fetchedAt: null,
  };
}

/** One book quoting a receptions line for the test receiver. */
function receptionsGame(line: number, over: number, under: number): Odds {
  return odds({
    e1: {
      home: 'Kansas City Chiefs', away: 'Denver Broncos', commence: KICKOFF,
      fetched_at: '2026-11-29T15:58:00Z',
      books: { fanduel: { player_receptions: { 'Travis Kelce': [line, over, under] } } },
    },
  }, ['fanduel']);
}

const RECEPTIONS = (overrides: Partial<Recommendation> = {}) =>
  card({
    id: 'r', market: 'te_receptions', market_label: 'Receptions', metric: 'receptions',
    player: { ...card().player, per_game: 3.6, unit: 'rec' },
    projection: 3.6, score: 0.98,
    // 3.6 a game, but over 3.5 in only half of them.
    log: [2, 3, 3, 4, 5, 3, 4, 3, 5, 4],
    ...overrides,
  });

function odds(events: Odds['events'], books = ['fanduel', 'draftkings', 'espnbet']): Odds {
  return {
    schema_version: 1,
    updated_at: '2026-11-29T15:58:00Z',
    events_listed_at: null,
    credits_remaining: 400,
    last_error: null,
    books,
    events,
  };
}

const GAME: Odds = odds({
  e1: {
    home: 'Kansas City Chiefs',
    away: 'Denver Broncos',
    commence: KICKOFF,
    fetched_at: '2026-11-29T15:58:00Z',
    books: {
      fanduel: {
        player_reception_yds: { 'Travis Kelce': [54.5, -115, -105] },
        player_anytime_td: { 'Travis Kelce': [null, 150, -190] },
      },
      draftkings: {
        player_reception_yds: { 'Travis Kelce': [55.5, -110, -110] },
        player_anytime_td: { 'Travis Kelce': [null, 140, null] },
      },
      espnbet: { player_reception_yds: { 'Travis Kelce': [55.5, -105, -115] } },
    },
  },
});

// --------------------------------------------------------------------------

test('names: punctuation, accents and suffixes do not block a match', () => {
  assert.equal(normalizeName('A.J. Brown'), normalizeName('AJ Brown'));
  assert.equal(normalizeName('Amon-Ra St. Brown'), normalizeName('Amon-Ra St Brown'));
  assert.equal(normalizeName('Kenneth Walker III'), 'kenneth walker');
  assert.equal(normalizeName('Marvin Harrison Jr.'), 'marvin harrison');
  assert.equal(normalizeName('Michael Pittman Jr.'), normalizeName('Michael Pittman'));
  assert.equal(normalizeName('Ja’Marr Chase'), normalizeName("Ja'Marr Chase"));
});

test('names: a loose match needs exactly one candidate', () => {
  const market = { 'Josh Downs': [50.5, -110, -110] as const, 'Jalen Downs': [10.5, -110, -110] as const };
  assert.equal(findQuote({ ...market } as never, 'J. Downs'), null, 'two J. Downses: refuse');
  assert.deepEqual(findQuote({ 'Josh Downs': [50.5, -110, -110] }, 'J. Downs'), [50.5, -110, -110]);
  assert.equal(findQuote({ 'Josh Downs': [50.5, -110, -110] }, 'Tyler Downs'), null);
});

test('teams: Odds API full names map to app team ids', () => {
  assert.equal(teamIdFromName('Kansas City Chiefs'), 'KC');
  assert.equal(teamIdFromName('Los Angeles Rams'), 'LAR');
  assert.equal(teamIdFromName('Washington Commanders'), 'WAS');
  assert.equal(teamIdFromName('San Francisco 49ers'), 'SF');
});

test('prices: American odds to probability', () => {
  assert.equal(americanToProb(-150), 0.6);
  assert.equal(americanToProb(150), 0.4);
  assert.equal(americanToProb(100), 0.5);
  assert.equal(formatAmerican(150), '+150');
  assert.equal(formatAmerican(-110), '-110');
  assert.equal(formatAmerican(null), '—');
});

test('lines: every book priced, the median, and the best EV as the best over', () => {
  const lines = linesFor(card(), GAME, NOW)!;
  assert.equal(lines.books.length, 3);
  assert.equal(lines.consensus, 55.5);
  const top = Math.max(...lines.books.map((b) => b.ev!));
  assert.equal(lines.best?.ev, top, 'best = highest expected value');
  for (const b of lines.books) {
    assert.ok(Math.abs(b.ev! - expectedValue(b.pWin!, b.over!)) < 1e-12);
    assert.ok(Math.abs(b.pWin! - (0.5 * b.chance!.p + 0.5 * b.pBook!)) < 1e-12, 'leans halfway to the book');
  }
  assert.equal(bookShort('fanduel'), 'FD');
  assert.equal(bookShort('espnbet'), 'theScore');
  assert.equal(bookShort('somenewbook'), 'somenewbook');
  assert.equal(lines.isTd, false);
});

test('movement: openers are matched per book, and the best book carries its move', () => {
  const moved: Odds = {
    ...GAME,
    events: {
      e1: {
        ...GAME.events.e1!,
        open: {
          fanduel: { player_reception_yds: { 'T. Kelce': [52.5, -110, -110] } },
          espnbet: { player_reception_yds: { 'Travis Kelce': [55.5, -125, 105] } },
        },
      },
    },
  };
  const lines = linesFor(card(), moved, NOW)!;
  const fd = lines.books.find((b) => b.book === 'fanduel')!;
  assert.deepEqual(fd.open, [52.5, -110, -110], 'matched by the same loose name rules');
  assert.equal(lines.books.find((b) => b.book === 'draftkings')!.open, null);
  if (lines.best?.book === 'fanduel') assert.equal(lines.move?.lineDelta, 2);
  assert.equal(linesFor(card(), GAME, NOW)!.move, null, 'nothing moved, nothing shown');
});

test('movement: a higher line or a shorter over is toward the over', () => {
  assert.deepEqual(lineMove([54.5, -110, -110], [57.5, -110, -110], false), {
    open: [54.5, -110, -110], lineDelta: 3, toward: 'over',
  });
  assert.equal(lineMove([54.5, -110, -110], [53.5, -120, 100], false)!.toward, 'under');
  assert.equal(lineMove([54.5, -110, -110], [54.5, -125, 105], false)!.toward, 'over', 'same line, juiced over');
  assert.equal(lineMove([54.5, -110, -110], [54.5, -110, -110], false), null);
  const td = lineMove([null, 150, -190], [null, 120, -160], true)!;
  assert.equal(td.toward, 'over', 'a shorter yes price');
  assert.equal(td.lineDelta, null);
});

test('lines: anytime TD prices every book against the two-sided books\' chance', () => {
  const td = card({ market: 'te_anytime_td', td_prob: 0.5, projection: 0.69 });
  const lines = linesFor(td, GAME, NOW)!;
  assert.equal(lines.isTd, true);
  assert.equal(lines.consensus, null);
  assert.equal(lines.best?.book, 'fanduel', '+150 beats +140 at the same chance');
  // DraftKings posts no "no" price, so only FanDuel's margin-free number counts.
  const fd = 0.4 / (0.4 + 190 / 290);
  assert.ok(Math.abs(lines.impliedYes! - fd) < 1e-9);
  assert.ok(lines.books.every((b) => b.pBook === lines.impliedYes));
});

test('lines: without a projection, best falls back to the lowest line', () => {
  const lines = linesFor(card({ projection: null }), GAME, NOW)!;
  assert.equal(lines.best?.ev, null);
  assert.equal(lines.best?.book, 'fanduel');
});

test('lines: none after kickoff, for another game, or with no Worker', () => {
  assert.equal(linesFor(card(), GAME, Date.parse(KICKOFF)), null, 'pregame only');
  assert.equal(linesFor(card({ defense: { ...card().defense, team: 'LV' } }), GAME, NOW), null);
  assert.equal(linesFor(card({ kickoff: '2026-12-13T18:00:00Z' }), GAME, NOW), null, 'the rematch');
  assert.equal(linesFor(card(), undefined, NOW), null);
  assert.equal(
    linesFor(card({ player: { ...card().player, name: 'Noah Gray' } }), GAME, NOW),
    null,
    'a player no book quotes',
  );
});

test('score: with no line it is exactly the pipeline score', () => {
  const live = liveScore(card(), PAYLOAD, null);
  assert.equal(live.score, 0.8);
  assert.equal(live.withLine, false);
  assert.equal(live.capped, false);
  assert.deepEqual(live.weights, PAYLOAD.weights);
});

test('score: an old payload without a line weight ignores the line', () => {
  const lines = linesFor(card(), GAME, NOW);
  const live = liveScore(card(), { weights: PAYLOAD.weights }, lines);
  assert.equal(live.withLine, false);
  assert.equal(live.score, 0.8);
});

test('score: no edge at the price caps even a great matchup at 80', () => {
  const live = liveScore(card({ score: 0.98 }), PAYLOAD, linesWithEv(0));
  assert.equal(live.adjustment, 0);
  assert.equal(live.ceiling, 0.8);
  assert.equal(live.score, 0.8);
  assert.equal(live.capped, true);
  assert.equal(live.components.value, 0.5);
});

test('score: EV moves it by up to line_weight, and the cap follows EV', () => {
  const cases: Array<[number, number, number]> = [
    // [pipeline, EV, final]
    [0.98, -0.03, 0.74],
    [0.98, 0.04, 0.88],
    [0.98, 0.12, 1],
    [0.6, 0.12, 0.8],
    [0.6, 0.0, 0.6],
    [0.5, -0.2, 0.3],
  ];
  for (const [pipeline, ev, final] of cases) {
    const live = liveScore(card({ score: pipeline }), PAYLOAD, linesWithEv(ev));
    assert.ok(Math.abs(live.score - final) < 1e-9, `${pipeline} at EV ${ev}: ${live.score} != ${final}`);
  }
  const way = liveScore(card({ score: 0.5 }), PAYLOAD, linesWithEv(1));
  assert.equal(way.adjustment, 0.2, 'saturates at line_weight');
});

test('score: the same line at -150 scores below the same line at -105', () => {
  const juiced = liveScore(RECEPTIONS(), PAYLOAD, linesFor(RECEPTIONS(), receptionsGame(3.5, -150, 120), NOW));
  const fair = liveScore(RECEPTIONS(), PAYLOAD, linesFor(RECEPTIONS(), receptionsGame(3.5, -105, -115), NOW));
  assert.ok(juiced.ev! < fair.ev!);
  assert.ok(juiced.score < fair.score);
});

test('score: 3.6 a game against 3.5, cleared half the time, cannot score high', () => {
  const lines = linesFor(RECEPTIONS(), receptionsGame(3.5, -115, -105), NOW)!;
  const live = liveScore(RECEPTIONS(), PAYLOAD, lines);
  assert.equal(lines.best?.chance?.hits, 5);
  assert.ok(lines.best!.chance!.p < 0.5);
  assert.ok(live.ev! < 0, `EV ${live.ev}`);
  assert.ok(live.score < 0.8, `a 98 matchup still scores ${live.score}`);
});

test('score: a teammate out (bigger projection) lifts the same line', () => {
  const base = RECEPTIONS();
  const boosted = RECEPTIONS({ projection: 5.4 }); // his role up by half
  const game = receptionsGame(3.5, -115, -105);
  const a = liveScore(base, PAYLOAD, linesFor(base, game, NOW));
  const b = liveScore(boosted, PAYLOAD, linesFor(boosted, game, NOW));
  assert.ok(b.ev! > 0 && b.score > a.score);
});

test('score: an old payload with no line model and cards with no log still score', () => {
  const old = card({ log: undefined });
  const lines = linesFor(old, GAME, NOW);
  const live = liveScore(old, { weights: PAYLOAD.weights, line_weight: 0.2 }, lines);
  assert.equal(live.withLine, true);
  assert.equal(live.fairCeiling, DEFAULT_LINE_MODEL.fair_ceiling);
  assert.ok(live.score >= 0 && live.score <= 1);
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
