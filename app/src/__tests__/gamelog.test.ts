/** The game-log table helpers (src/gamelog.ts). Run: npm run test:gamelog */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { propsSchema, type GameLog } from '../api/schemas';
import { MARKETS } from '../domain/markets';
import {
  average,
  columnLabel,
  figure,
  lineSummary,
  opponentLabel,
  overLine,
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

// The published payload: every card's player has a log whose market columns exist.
// PROPS_DATA points it at another build directory.
const data = process.env.PROPS_DATA ?? join(import.meta.dirname, '..', '..', '..', 'data', 'v1');
const payload = propsSchema.parse(JSON.parse(readFileSync(join(data, 'props.json'), 'utf8')));
let checked = 0;
if (payload.game_logs) {
  for (const card of payload.recommendations) {
    const log: GameLog | undefined = payload.game_logs[card.player.id ?? ''];
    assert.ok(log, `${card.player.name} has no game log`);
    for (const column of MARKETS[card.market]!.columns) {
      assert.ok(log.columns.includes(column), `${card.player.name}'s log lacks ${column}`);
    }
    checked += 1;
  }
}

console.log(`gamelog ok — ${checked ? `${checked} cards matched to logs` : 'published payload has no game logs yet'}`);
