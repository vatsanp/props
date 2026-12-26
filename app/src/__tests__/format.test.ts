/** npm run test:format */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  basisSummary,
  formatChance,
  formatLine,
  formatPrice,
  profitPer100,
  lineupNote,
  lineupPhrase,
  outlierNote,
  projectionSteps,
  listNames,
  localDayKey,
  ordinal,
  scoreOutOf100,
  shortName,
  trim,
} from '../format';

// Per-game figures always carry one decimal so columns align.
assert.equal(trim(2), '2.0');
assert.equal(trim(31), '31.0');
assert.equal(trim(72.94), '72.9');
assert.equal(trim(0), '0.0');

assert.equal(scoreOutOf100(0.8409), 84);
assert.equal(scoreOutOf100(0.835), 84);
assert.equal(scoreOutOf100(1), 100);
assert.equal(scoreOutOf100(0), 0);

assert.equal(ordinal(1), 'st');
assert.equal(ordinal(2), 'nd');
assert.equal(ordinal(3), 'rd');
assert.equal(ordinal(4), 'th');
assert.equal(ordinal(11), 'th');
assert.equal(ordinal(12), 'th');
assert.equal(ordinal(13), 'th');
assert.equal(ordinal(21), 'st');
assert.equal(ordinal(32), 'nd');

// Short names are left alone; long ones lose the first name, never the surname.
assert.equal(shortName('Trey McBride'), 'Trey McBride');
assert.equal(shortName('Antonio Williams'), 'Antonio Williams'); // exactly 16
assert.equal(shortName('Christian McCaffrey'), 'C. McCaffrey');
assert.equal(shortName('Rhamondre Stevenson'), 'R. Stevenson');
assert.equal(shortName('Jacory Croskey-Merritt'), 'J. Croskey-Merritt');
assert.equal(shortName('Kenneth Walker III'), 'K. Walker III');
assert.equal(shortName('Amon-Ra St. Brown'), 'A. St. Brown');
// A single token cannot be abbreviated without losing the whole name.
assert.equal(shortName('Supercalifragilistic'), 'Supercalifragilistic');

// A teammate out: say where the numbers come from.
assert.equal(listNames(['A']), 'A');
assert.equal(listNames(['A', 'B']), 'A and B');
assert.equal(listNames(['A', 'B', 'C']), 'A, B and C');
assert.equal(
  basisSummary({ kind: 'without', without: ['Jeremiyah Love'], since_week: 9, games: 3 }),
  'Jeremiyah Love is out: these are his 3 games since week 9.',
);
assert.equal(
  basisSummary({ kind: 'estimated', without: ['Starter'], since_week: null, games: 6 }),
  'Starter is out: estimated from his season, scaled up for the work left behind.',
);
assert.equal(
  basisSummary({ kind: 'estimated', without: ['A', 'B'], since_week: 7, games: 1 }),
  'A and B are out: estimated from his 1 game since week 7, scaled up for the work left behind.',
);

// One game propping up his average: shown, with whole numbers kept whole.
assert.equal(
  outlierNote({ value: 150, average: 66.67, without: 50 }, 'yds'),
  'One big game: 150 yds in a single game lifts his average from 50.0 to 66.7. His hit rate counts it as one game.',
);
assert.equal(
  outlierNote({ value: 15.4, average: 6.5, without: 3.6 }, 'rec'),
  'One big game: 15.4 rec in a single game lifts his average from 3.6 to 6.5. His hit rate counts it as one game.',
);

// Lineup weighting: same phrases as the pipeline's lineup_phrase.
assert.equal(
  lineupPhrase({ role: 'qb', name: 'A', others: ['B', 'C', 'D'], games: 3, weight: 0.75 }),
  '3 games with B and C at QB count 75%',
);
assert.equal(
  lineupPhrase({ role: 'teammate', name: 'Hall', now: 'in', games: 1, weight: 0.5 }),
  '1 game without Hall count 50%',
);
assert.equal(
  lineupNote({
    factor: 0.92,
    changes: [
      { role: 'qb', name: 'Starter', others: ['Backup'], games: 2, weight: 0.75 },
      { role: 'teammate', name: 'Hall', now: 'out', games: 4, weight: 0.25 },
    ],
  }),
  "Lineup: 2 games with Backup at QB count 75%; 4 games with Hall count 25%, to match this week's. That moves his base down 8%.",
);
{
  const steps = projectionSteps({
    projection: 50, projection_base: 54, projection_basis: 'average', lineup: { factor: 0.95 },
    defense: { team: 'CIN' }, player: { per_game: 54, unit: 'yds' },
  });
  assert.deepEqual(steps[1], { label: "Games like this week's lineup", value: '× 0.95' });
}

// How a projection was built.
{
  const base = { defense: { team: 'CIN' }, player: { per_game: 60, unit: 'yds' } };
  const opp = projectionSteps({
    ...base, projection: 77, projection_base: 70, projection_basis: 'opportunity',
    player: { ...base.player, expected_per_game: 80 },
  });
  assert.deepEqual(opp.map((s) => s.value), ['60.0 yds', '80.0 yds', '70.0 yds', '× 1.10', '77.0 yds']);
  const recent = projectionSteps({
    defense: { team: 'DEN' }, projection: 22, projection_base: 20, projection_basis: 'recent',
    player: { per_game: 15, unit: 'att', recent_carries: 20, season_carries: 15 },
  });
  assert.deepEqual(recent.map((s) => s.label), [
    'His average', 'Recent carries (season 15.0)', 'Matchup vs DEN', 'Projection',
  ], 'no yards-per-carry step for the carries market itself');
  const plain = projectionSteps({ ...base, projection: 60, projection_base: 60, projection_basis: 'average' });
  assert.deepEqual(plain.map((s) => s.label), ['His average', 'Projection'], 'a neutral matchup is not a step');
  assert.deepEqual(projectionSteps({ ...base, projection: null }), []);
  // An old payload with no projection_base: the average is the base.
  assert.equal(projectionSteps({ ...base, projection: 66 })[1]!.value, '× 1.10');

  // Matchup and Vegas as separate steps, touchdowns to two decimals.
  const td = projectionSteps({
    defense: { team: 'DEN' }, projection: 0.53, projection_base: 0.44,
    projection_basis: 'expected_tds', matchup_factor: 1,
    game_script: { implied: 27.5, usual: 22.8, factor: 1.206 },
    player: { per_game: 0.25, unit: 'TD', expected_tds: 0.52 },
  });
  assert.deepEqual(td.map((s) => [s.label, s.value]), [
    ['His average', '0.25 TD'],
    ['Where his touches happen, worth', '0.52 TD'],
    ['Leaning toward that', '0.44 TD'],
    ['Vegas: 27.5 points vs usual 22.8', '× 1.21'],
    ['Projection', '0.53 TD'],
  ], 'a neutral matchup factor is not a step');
  const windy = projectionSteps({
    defense: { team: 'DEN' }, projection: 73.3, projection_base: 70, projection_basis: 'recent',
    matchup_factor: 1.05, snap_factor: 1.08, weather: { wind_mph: 19.4, factor: 0.94 },
    player: { per_game: 65, unit: 'yds', recent_carries: 18, season_carries: 16,
              snap_share: { season: 0.64, recent: 0.81 } },
  });
  assert.deepEqual(windy.slice(-4).map((s) => [s.label, s.value]), [
    ['Matchup vs DEN', '× 1.05'],
    ['Snap share lately 81% (season 64%)', '× 1.08'],
    ['Wind 19 mph', '× 0.94'],
    ['Projection', '73.3 yds'],
  ]);
  const regressed = projectionSteps({
    defense: { team: 'DEN' }, projection: 17.6, projection_base: 20, projection_basis: 'recent',
    matchup_factor: 1.0, regression: { factor: 0.88, games: 6, typical: 12.3 },
    player: { per_game: 18, unit: 'att', recent_carries: 20, season_carries: 18 },
  });
  assert.deepEqual(regressed.slice(-2).map((s) => [s.label, s.value]), [
    ['Toward the typical 12.3 att (6 games of his)', '× 0.88'],
    ['Projection', '17.6 att'],
  ]);
  const backup = projectionSteps({
    defense: { team: 'DEN' }, projection: 64.1, projection_base: 72, matchup_factor: 1.0,
    qb_change: { starter: 'Tyson Bagent', factor: 0.89 }, player: { per_game: 70, unit: 'yds' },
  });
  assert.deepEqual(backup.slice(-2).map((s) => [s.label, s.value]), [
    ['Backup QB Tyson Bagent starting', '× 0.89'],
    ['Projection', '64.1 yds'],
  ]);
  const unchanged = projectionSteps({
    defense: { team: 'DEN' }, projection: 45, projection_base: 45, matchup_factor: 1.0,
    qb_change: { starter: 'Tyson Bagent', factor: 1 }, player: { per_game: 45, unit: 'yds' },
  });
  assert.ok(!unchanged.some((s) => s.label.startsWith('Backup QB')), 'no step when nothing is trimmed');
  const questionable = projectionSteps({
    defense: { team: 'DEN' }, projection: 15.5, projection_base: 18, matchup_factor: 1.0, status_factor: 0.86,
    player: { per_game: 18, unit: 'att', status: 'Questionable' },
  });
  assert.deepEqual(questionable.slice(-2).map((s) => [s.label, s.value]), [
    ['Listed questionable', '× 0.86'],
    ['Projection', '15.5 att'],
  ]);
  const own = projectionSteps({
    defense: { team: 'DEN' }, projection: 38.4, projection_base: 30, matchup_factor: 1.0,
    regression: { factor: 1.28, games: 3, typical: 15, prior: { per_game: 55, season: 2025 } },
    player: { per_game: 30, unit: 'yds' },
  });
  assert.equal(own[1]!.label, 'Toward his 2025 55.0 and the typical 15.0 yds');
  const trimmed = projectionSteps({
    defense: { team: 'DEN' }, projection: 4.25, projection_base: 5, matchup_factor: 1.0,
    regression: { factor: 0.85, games: 8 }, player: { per_game: 5, unit: 'rec' },
  });
  assert.equal(trimmed[1]!.label, 'Averages like his run high the next week');
  const split = projectionSteps({
    ...base, projection: 66, projection_base: 60, matchup_factor: 1.1,
  });
  assert.deepEqual(split.map((s) => s.value), ['60.0 yds', '× 1.10', '66.0 yds']);
}

// Night games stay on the day they kick off locally, not the UTC date.
// Run under TZ=America/New_York (or any US zone) for these to hold.
if (new Date('2026-09-25T00:15:00Z').getTimezoneOffset() >= 240) {
  assert.equal(localDayKey('2026-09-25T00:15:00Z'), '2026-09-24'); // TNF, Thursday
  assert.equal(localDayKey('2026-09-27T17:00:00Z'), '2026-09-27'); // Sunday 1 PM
  assert.equal(localDayKey('2026-09-28T00:20:00Z'), '2026-09-27'); // SNF, Sunday
  assert.equal(localDayKey('2026-09-29T00:15:00Z'), '2026-09-28'); // MNF, Monday
}

// Game lines: prices, team lines and what $100 pays.
assert.equal(formatPrice(150), '+150');
assert.equal(formatPrice(-110), '−110');
assert.equal(formatLine(-6.5), '−6.5');
assert.equal(formatLine(2.5), '+2.5');
assert.equal(formatLine(7), '+7');
assert.equal(formatLine(0), 'PK');
assert.equal(profitPer100(-300), 33);
assert.equal(profitPer100(250), 250);
assert.equal(profitPer100(-110), 91);
assert.equal(formatChance(0.7134), '71%');

// Nothing in the real data ends up longer than the row can hold.
const DATA = join(import.meta.dirname, '..', '..', '..', 'data', 'v1', 'props.json');
const cards = JSON.parse(readFileSync(DATA, 'utf8')).recommendations as Array<{
  player: { name: string };
}>;
const longest = cards
  .map((card) => shortName(card.player.name))
  .reduce((a, b) => (b.length > a.length ? b : a), '');
assert.ok(longest.length <= 18, `"${longest}" is still ${longest.length} characters`);

console.log(`format ok — longest displayed name is "${longest}" (${longest.length} chars)`);
