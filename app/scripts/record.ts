/**
 * The track record, in the terminal -- and what-if tuning against it.
 *
 *   npm run record
 *   npm run record -- --fair-ceiling 0.75 --model-weight 0.4
 *   npm run record -- --file /path/to/results.json
 *
 * With any tuning flag, prints the record as the app scores it now and again
 * with the overrides, so the two can be compared band by band. Flags:
 * --ev-scale, --fair-ceiling, --model-weight, --hit-prior-games,
 * --spread-prior-games, --line-weight.
 */

import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { resultsSchema } from '../src/api/schemas';
import {
  MIN_CALIBRATION_BETS,
  modelWeightFit,
  summarize,
  type Bucket,
  type Overrides,
  type Summary,
} from '../src/domain/record';

const FLAGS: Record<string, keyof Overrides> = {
  '--ev-scale': 'ev_scale',
  '--fair-ceiling': 'fair_ceiling',
  '--model-weight': 'model_weight',
  '--hit-prior-games': 'hit_prior_games',
  '--spread-prior-games': 'spread_prior_games',
  '--line-weight': 'line_weight',
};

const args = process.argv.slice(2);
let file = join(import.meta.dirname, '..', '..', 'data', 'v1', 'results.json');
const overrides: Overrides = {};
for (let i = 0; i < args.length; i++) {
  const flag = args[i]!;
  const value = args[i + 1];
  if (flag === '--file' && value) {
    file = value;
    i++;
  } else if (FLAGS[flag] && value !== undefined && !Number.isNaN(Number(value))) {
    overrides[FLAGS[flag]] = Number(value);
    i++;
  } else {
    console.error(`unknown or incomplete flag: ${flag}`);
    process.exit(2);
  }
}

if (!existsSync(file)) {
  console.error(`${file} does not exist yet -- it appears with the first build after this shipped.`);
  process.exit(1);
}
const results = resultsSchema.parse(JSON.parse(readFileSync(file, 'utf8')));

const pct = (x: number | null) => (x === null ? '   —' : `${(x * 100).toFixed(0)}%`.padStart(4));
const signed = (x: number | null, digits = 1) =>
  x === null ? '     —' : `${x >= 0 ? '+' : ''}${(x * 100).toFixed(digits)}%`.padStart(6);

function table(title: string, rows: Bucket[], bets = true): void {
  if (!rows.length) return;
  console.log(`\n  ${title}`);
  console.log(
    `  ${''.padEnd(24)} ${'n'.padStart(4)}  ${'W-L-P'.padEnd(9)} hit${bets ? '    ROI  units  model EV' : ''}`,
  );
  for (const r of rows) {
    const record = `${r.wins}-${r.losses}-${r.pushes}`.padEnd(9);
    const tail = bets
      ? ` ${signed(r.roi)} ${(r.units >= 0 ? '+' : '') + r.units.toFixed(1)}`.padEnd(15) + `  ${signed(r.avgEv)}`
      : '';
    console.log(`  ${r.label.padEnd(24)} ${String(r.count).padStart(4)}  ${record} ${pct(r.hitRate)}${tail}`);
  }
}

function report(heading: string, s: Summary): void {
  console.log(`\n${heading}`);
  console.log(
    `  season ${s.season}: ${s.bets.length} graded bets, ${s.noLine.length} cards with no line, ` +
      `${s.pending} pending, ${s.voided} void (did not play)`,
  );
  if (s.bets.length < 100) {
    console.log(`  Too early to judge: ${s.bets.length} graded bets. Read the bands as anecdotes until ~100.`);
  }
  table('Line-aware score', [s.all, ...s.byScore]);
  table('Cap', s.byCap);
  table('Market', s.byMarket);
  if (s.byMove.length) table('Line movement (best book, before kickoff)', s.byMove);
  if (s.byChance.length) {
    console.log('\nOur chance vs hit rate (we said / books said)');
    for (const r of s.byChance) {
      console.log(
        `  ${r.label.padEnd(24)} ${String(r.count).padStart(4)}  hit ${pct(r.hitRate)}  ` +
          `we ${pct(r.avgChance)}  books ${pct(r.avgBook)}`,
      );
    }
  }
  if (s.byClv.length) table('Closing-line value (best book)', s.byClv);
  const fit = modelWeightFit(s.bets);
  if (fit[0] && fit[0].bets >= MIN_CALIBRATION_BETS) {
    const best = fit.reduce((a, b) => (b.logLoss < a.logLoss ? b : a));
    console.log(`\nModel weight: log loss of our chance blended with the books' (${fit[0].bets} bets; lower is better)`);
    for (const r of fit) {
      console.log(`  ${r.weight.toFixed(1)}  ${r.logLoss.toFixed(4)}${r === best ? '  <- best' : ''}`);
    }
  } else {
    console.log(`\nModel weight: needs ${MIN_CALIBRATION_BETS} settled bets with both chances (have ${fit[0]?.bets ?? 0}).`);
  }
  table('No line: did he beat his average? (pipeline score)', s.noLineByScore, false);
}

report('As scored now', summarize(results));
if (Object.keys(overrides).length) {
  const what = Object.entries(overrides).map(([k, v]) => `${k}=${v}`).join(', ');
  report(`With ${what}`, summarize(results, overrides));
}
