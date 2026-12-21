/** The game-log table helpers (src/gamelog.ts). Run: npm run test:gamelog */
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { playersSchema, propsSchema, type GameLog } from '../api/schemas';
import { MARKETS } from '../domain/markets';
import {
  average,
  columnLabel,
  defaultLine,
  figure,
  hitRecord,
  lineSteps,
  lineSummary,
  marketsFor,
  matchesSearch,
  opponentLabel,
  overLine,
  playerLog,
  seasonStats,
  tableColumns,
} from '../gamelog';

const receiver: GameLog = {
  name: 'Test Receiver',
  team: 'KC',
  position: 'WR',
  columns: ['targets', 'receptions', 'receiving_yards', 'receiving_tds', 'carries', 'rushing_yards'],
  games: [
    { week: 1, team: 'KC', opponent: 'DEN', home: true, result: 'W 27-20', snap_pct: 0.9, stats: [9, 6, 81, 1, 0, 0] },
    { week: 2, team: 'KC', opponent: 'LV', home: false, result: 'L 17-24', played: false },
    { week: 3, team: 'KC', opponent: 'LAC', home: true, result: 'T 10-10', snap_pct: 0.8, stats: [5, 3, 19, 0, 0, 0] },
  ],
};

// Columns: all-zero ones drop, the prop's single column is highlighted.
const yards = tableColumns(receiver, MARKETS.wr_receiving_yards!.columns, 'yds');
assert.deepEqual(yards.map((c) => c.label), ['Tgt', 'Rec', 'Rec Yds', 'Rec TD']);
assert.deepEqual(yards.filter((c) => c.prop).map((c) => c.key), ['receiving_yards']);
assert.equal(yards[2]!.value(receiver.games[1]!), null, 'no value for a game he missed');

// Anytime TD sums two columns into its own column up front, kept even at zero.
const td = tableColumns(receiver, MARKETS.wr_anytime_td!.columns, 'TD');
assert.equal(td[0]!.label, 'TD');
assert.ok(td[0]!.prop);
assert.deepEqual(receiver.games.map((g) => td[0]!.value(g)), [1, null, 0]);

// Averages skip missed games; the line summary counts clears.
assert.equal(average(receiver, yards[2]!), 50);
assert.equal(lineSummary(receiver, yards[2]!, 45.5), 'Cleared 45.5 in 1 of 2 games');
assert.equal(lineSummary(receiver, yards[2]!, undefined), null);

assert.equal(overLine(81, 45.5), true);
assert.equal(overLine(19, 45.5), false);
assert.equal(overLine(45, 45), null, 'a push');
assert.equal(overLine(81, null), null);

assert.equal(opponentLabel({ opponent: 'KC', home: false }), '@ KC');
assert.equal(opponentLabel({ opponent: 'KC', home: true }), 'vs KC');
assert.equal(opponentLabel({ opponent: null, home: null }), '—');
assert.equal(columnLabel('passing_interceptions'), 'Int');
assert.equal(figure(81), '81');
assert.equal(figure(-2.5), '-2.5');
assert.equal(figure(null), '—');

// Profile helpers.
assert.deepEqual(
  seasonStats(receiver).rows.slice(0, 3).map((r) => [r.label, r.total, r.perGame]),
  [['Tgt', 14, 7], ['Rec', 9, 4.5], ['Rec Yds', 100, 50]],
);
assert.equal(seasonStats(receiver).missed, 1);
assert.deepEqual(marketsFor('TE').map((m) => m.id), ['te_receiving_yards', 'te_receptions', 'te_anytime_td']);
assert.equal(defaultLine(receiver, MARKETS.wr_receiving_yards!), 50.5, 'his average 50, snapped to x.5');
assert.equal(defaultLine(receiver, MARKETS.wr_receiving_yards!, 62.5), 62.5, "the book's line wins");
assert.equal(defaultLine(receiver, MARKETS.wr_anytime_td!, 1.5), 0.5, 'TD is always half a touchdown');
assert.deepEqual(lineSteps(MARKETS.wr_receiving_yards!), [-5, -1, 1, 5]);
assert.deepEqual(lineSteps(MARKETS.wr_receptions!), [-1, 1]);
assert.deepEqual(lineSteps(MARKETS.wr_anytime_td!), []);
assert.deepEqual(hitRecord(receiver, yards[2], 45.5), {
  over: 1, under: 1, push: 0, games: 2, last5: { over: 1, games: 2 },
});
assert.equal(hitRecord(receiver, yards[2], 19).push, 1, 'exactly the line is a push');

// Search: case, accents and punctuation do not matter; every word must match.
assert.ok(matchesSearch("Ja'Marr Chase", 'jamarr'));
assert.ok(matchesSearch('Amon-Ra St. Brown', 'amonra st brown'));
assert.ok(matchesSearch('José Ramírez', 'jose ram'));
assert.ok(!matchesSearch('Travis Kelce', 'travis etienne'));

// players.json rows (7-item lists) become the game objects the table reads.
const parsed = playersSchema.parse({
  season: 2026,
  columns: { WR: receiver.columns },
  players: [{
    id: 'p1', name: 'Test Receiver', team: 'KC', position: 'WR', status: 'active',
    shares: { targets: 0.25, carries: 0 }, snap_share: null,
    games: [
      [1, 'DEN', true, 'W 27-20', 0.9, [9, 6, 81, 1, 0, 0], null],
      [2, 'LV', false, 'L 17-24', null, null, null],
      [3, 'LAC', true, 'T 10-10', 0.8, [5, 3, 19, 0, 0, 0], 'DEN'],
    ],
  }],
});
const fromFile = playerLog(parsed, 'p1')!;
assert.equal(fromFile.games[1]!.played, false);
assert.equal(fromFile.games[1]!.stats, undefined);
assert.equal(fromFile.games[2]!.team, 'DEN', 'a trade keeps the old team');
assert.equal(fromFile.games[0]!.team, 'KC');
assert.equal(average(fromFile, tableColumns(fromFile, ['receiving_yards'], 'yds').find((c) => c.prop)!), 50);
assert.equal(playerLog(parsed, 'nobody'), undefined);

// The published data: every card's player has a profile with his market's columns.
// PROPS_DATA points it at another build directory.
const data = process.env.PROPS_DATA ?? join(import.meta.dirname, '..', '..', '..', 'data', 'v1');
let checked = 0;
if (existsSync(join(data, 'players.json'))) {
  const players = playersSchema.parse(JSON.parse(readFileSync(join(data, 'players.json'), 'utf8')));
  const picks = propsSchema.parse(JSON.parse(readFileSync(join(data, 'props.json'), 'utf8')));
  for (const card of picks.recommendations) {
    const log = playerLog(players, card.player.id ?? '');
    assert.ok(log, `${card.player.name} has no profile`);
    for (const column of MARKETS[card.market]!.columns) {
      assert.ok(log.columns.includes(column), `${card.player.name}'s log lacks ${column}`);
    }
    checked += 1;
  }
}

console.log(`gamelog ok — ${checked ? `${checked} cards matched to profiles` : 'no players.json published yet'}`);
