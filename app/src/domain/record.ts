/**
 * The track record: how the ratings did, bet by bet.
 *
 * The pipeline freezes each card at kickoff with every book's quote, then
 * records what the player actually did (pipeline/props/results.py). Here each
 * card is re-scored with the current scoring code on those frozen inputs -- so
 * this is a backtest of the model as it is today -- and the bet it pointed at
 * (the best book's over, or yes for anytime TD, at its price) is settled:
 *
 *   over:  actual > line wins, actual < line loses, equal pushes
 *   TD:    one or more touchdowns wins
 *   profit per unit staked: decimal odds - 1 on a win, -1 on a loss, 0 on a push
 *
 * Cards that had no line are still measured, on whether he beat his average,
 * which is the claim the pipeline score alone makes.
 *
 * Where the Worker saw a line move before kickoff, bets are also split by
 * which way it moved: toward our over (the market agreed) or away from it.
 * The score ignores movement; this is how we find out whether it should not.
 *
 * Where the card's price was caught before the closing line (the Worker's last
 * fetch before kickoff), bets are split by closing-line value: did the price
 * we would have bet at beat the close? Beating it consistently is the usual
 * sign of a real edge, long before win-loss records settle down. And
 * `modelWeightFit` scores, on settled bets, how far our chance should be
 * trusted against the books' (the line model's `model_weight`).
 *
 * Overrides re-score everything with different tuning (scripts/record.ts), to
 * see whether, say, a lower cap would have picked better.
 *
 * Pure -- no React, no network -- so record.test.ts runs it under plain tsx.
 */

import type { LineModel, Recommendation, Results, ResultsEntry, ResultsWeek } from '../api/schemas';
import { americanToDecimal, DEFAULT_LINE_MODEL } from './chance';
import { lineMove, linesFromQuotes, type BookQuote } from './odds';
import { liveScore } from './score';

export type Outcome = 'win' | 'loss' | 'push';

export interface Overrides extends Partial<Omit<LineModel, 'yards_cv' | 'count_dispersion'>> {
  line_weight?: number;
}

export interface GradedBet {
  kind: 'bet';
  id: string;
  week: number;
  label: string;
  player: string;
  score: number;
  pipelineScore: number;
  capped: boolean;
  ev: number;
  book: string;
  line: number | null;
  price: number;
  actual: number;
  outcome: Outcome;
  profit: number;
  /** Which way the best book's line moved before kickoff; null when unknown
   * (no book's quote was seen to move, so we cannot tell one fetch from none). */
  move: 'toward' | 'against' | 'none' | null;
  /** Our chance of the over (or a TD) at the best book's line, before it is
   * leaned toward the book's, and the book's own no-vig chance. */
  chance: number | null;
  pBook: number | null;
  /** The bet's price against the best book's closing quote: the close moved
   * toward the over (we beat it), away, or not at all. Null without a close
   * caught after the price, or when the price is the close. */
  clv: 'beat' | 'lost' | 'same' | null;
}

export interface GradedNoLine {
  kind: 'noline';
  id: string;
  week: number;
  label: string;
  player: string;
  score: number;
  average: number;
  actual: number;
  outcome: Outcome;
}

export type Graded = GradedBet | GradedNoLine;

export interface Bucket {
  label: string;
  count: number;
  wins: number;
  losses: number;
  pushes: number;
  /** Wins over decisions (pushes left out). Null with no decisions. */
  hitRate: number | null;
  /** Units won, one unit a bet. Bets only. */
  units: number;
  /** Units over units staked on decided bets. Null with no decisions. */
  roi: number | null;
  /** The EV the model claimed, on average. Bets only. */
  avgEv: number | null;
  /** Our chance and the books' no-vig chance, on average. Bets only. */
  avgChance: number | null;
  avgBook: number | null;
}

export interface Summary {
  season: number;
  pending: number;
  voided: number;
  bets: GradedBet[];
  noLine: GradedNoLine[];
  all: Bucket;
  byScore: Bucket[];
  byMarket: Bucket[];
  byCap: Bucket[];
  /** Bets whose line movement is known, by direction. Empty until then. */
  byMove: Bucket[];
  /** Bets by our chance of winning, to set against how often they won. */
  byChance: Bucket[];
  /** Bets whose closing line is known, by closing-line value. */
  byClv: Bucket[];
  noLineByScore: Bucket[];
}

export const MOVE_LABELS = {
  toward: 'Line moved our way',
  against: 'Line moved against us',
  none: 'No move',
} as const;

export const CLV_LABELS = {
  beat: 'Beat the closing line',
  same: 'Closed where we bet',
  lost: 'Closing line beat us',
} as const;

export const SCORE_BANDS: Array<[string, number]> = [
  ['90+', 0.9],
  ['80–89', 0.8],
  ['70–79', 0.7],
  ['Under 70', 0],
];

export const CHANCE_BANDS: Array<[string, number]> = [
  ['70% or more', 0.7],
  ['60–69%', 0.6],
  ['50–59%', 0.5],
  ['40–49%', 0.4],
  ['Under 40%', 0],
];

/** Settled bets a calibration table needs before it reads as more than noise. */
export const MIN_CALIBRATION_BETS = 50;

export function chanceBand(p: number): string {
  return CHANCE_BANDS.find(([, low]) => p >= low)![0];
}

export function band(score: number): string {
  // Bands follow the whole number shown (89.6 shows as 90).
  const shown = Math.round(score * 100) / 100;
  return SCORE_BANDS.find(([, low]) => shown >= low)![0];
}

function settleOver(actual: number, line: number): Outcome {
  return actual > line ? 'win' : actual < line ? 'loss' : 'push';
}

/** One frozen card, re-scored and settled. Null while pending or voided. */
export function gradeEntry(
  entry: ResultsEntry,
  week: ResultsWeek,
  overrides: Overrides = {},
): Graded | null {
  const { result } = entry;
  if (result.status !== 'final' || result.actual === null) return null;
  const actual = result.actual;
  const card = { ...entry.card, rationale: '' } as Recommendation;
  const label = `${card.position} ${card.market_label}`;

  const { line_weight: lineWeight, ...modelOverrides } = overrides;
  const model: LineModel = { ...(week.line_model ?? DEFAULT_LINE_MODEL), ...modelOverrides };
  const quotes = Object.entries(entry.quotes) as BookQuote[];
  const opens = Object.entries(entry.open_quotes ?? {}) as BookQuote[];
  const lines = linesFromQuotes(card, quotes, model, entry.quotes_at ?? null, opens);
  const live = liveScore(
    card,
    { weights: week.weights ?? {}, line_weight: lineWeight ?? week.line_weight, line_model: model },
    lines,
  );

  const best = lines?.best;
  if (!lines || !best || best.over === null || live.ev === null) {
    return {
      kind: 'noline',
      id: card.id,
      week: card.week,
      label,
      player: card.player.name,
      score: card.score,
      average: card.player.per_game,
      actual,
      outcome: settleOver(actual, card.player.per_game),
    };
  }
  const outcome: Outcome = lines.isTd
    ? actual >= 1
      ? 'win'
      : 'loss'
    : settleOver(actual, best.line!);
  const profit =
    outcome === 'win' ? americanToDecimal(best.over) - 1 : outcome === 'loss' ? -1 : 0;
  return {
    kind: 'bet',
    id: card.id,
    week: card.week,
    label,
    player: card.player.name,
    score: live.score,
    pipelineScore: card.score,
    capped: live.capped,
    ev: live.ev,
    book: best.book,
    line: best.line,
    price: best.over,
    actual,
    outcome,
    profit,
    // Openers are stored only for quotes that moved, so a best book without
    // one moved not at all -- if any book's did (proof of a second fetch).
    move: lines.move
      ? lines.move.toward === 'under'
        ? 'against'
        : lines.move.toward === 'over'
          ? 'toward'
          : 'none'
      : opens.length
        ? 'none'
        : null,
    chance: best.chance?.p ?? null,
    pBook: best.pBook,
    clv: closingValue(entry, best.book, lines.isTd),
  };
}

function closingValue(entry: ResultsEntry, book: string, isTd: boolean): GradedBet['clv'] {
  const bet = entry.quotes[book];
  const close = entry.close_quotes?.[book];
  if (!bet || !close || !entry.close_at || entry.close_at === entry.quotes_at) return null;
  const move = lineMove(bet, close, isTd);
  return !move ? 'same' : move.toward === 'over' ? 'beat' : move.toward === 'under' ? 'lost' : 'same';
}

export interface WeightFit {
  weight: number;
  /** Mean log loss of weight x our chance + (1 - weight) x the book's. */
  logLoss: number;
  bets: number;
}

/**
 * How well each model_weight would have predicted the settled bets: our
 * chance blended with the book's no-vig chance, scored by log loss (lower is
 * better). Pushes and bets missing either chance are left out.
 */
export function modelWeightFit(
  bets: GradedBet[],
  weights: number[] = [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1],
): WeightFit[] {
  const usable = bets.filter((b) => b.chance !== null && b.pBook !== null && b.outcome !== 'push');
  return weights.map((weight) => {
    let total = 0;
    for (const b of usable) {
      const p = Math.min(Math.max(weight * b.chance! + (1 - weight) * b.pBook!, 1e-4), 1 - 1e-4);
      total -= b.outcome === 'win' ? Math.log(p) : Math.log(1 - p);
    }
    return { weight, logLoss: usable.length ? total / usable.length : NaN, bets: usable.length };
  });
}

export function bucket(label: string, graded: Graded[]): Bucket {
  const wins = graded.filter((g) => g.outcome === 'win').length;
  const losses = graded.filter((g) => g.outcome === 'loss').length;
  const pushes = graded.length - wins - losses;
  const bets = graded.filter((g): g is GradedBet => g.kind === 'bet');
  const units = bets.reduce((a, b) => a + b.profit, 0);
  const decidedBets = bets.filter((b) => b.outcome !== 'push').length;
  return {
    label,
    count: graded.length,
    wins,
    losses,
    pushes,
    hitRate: wins + losses ? wins / (wins + losses) : null,
    units,
    roi: decidedBets ? units / decidedBets : null,
    avgEv: bets.length ? bets.reduce((a, b) => a + b.ev, 0) / bets.length : null,
    avgChance: mean(bets.map((b) => b.chance)),
    avgBook: mean(bets.map((b) => b.pBook)),
  };
}

function mean(values: Array<number | null>): number | null {
  const known = values.filter((v): v is number => v !== null);
  return known.length ? known.reduce((a, b) => a + b, 0) / known.length : null;
}

function grouped<T extends Graded>(items: T[], key: (g: T) => string, order?: string[]): Bucket[] {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const k = key(item);
    groups.set(k, [...(groups.get(k) ?? []), item]);
  }
  const keys = order
    ? order.filter((k) => groups.has(k))
    : [...groups.keys()].sort((a, b) => groups.get(b)!.length - groups.get(a)!.length || a.localeCompare(b));
  return keys.map((k) => bucket(k, groups.get(k)!));
}

export function summarize(results: Results, overrides: Overrides = {}): Summary {
  const bets: GradedBet[] = [];
  const noLine: GradedNoLine[] = [];
  let pending = 0;
  let voided = 0;
  for (const week of Object.values(results.weeks)) {
    for (const entry of Object.values(week.cards)) {
      if (entry.result.status === 'pending') pending += 1;
      if (entry.result.status === 'void') voided += 1;
      const graded = gradeEntry(entry, week, overrides);
      if (graded?.kind === 'bet') bets.push(graded);
      else if (graded) noLine.push(graded);
    }
  }
  const bands = SCORE_BANDS.map(([label]) => label);
  return {
    season: results.season,
    pending,
    voided,
    bets,
    noLine,
    all: bucket('All bets', bets),
    byScore: grouped(bets, (b) => band(b.score), bands),
    byMarket: grouped(bets, (b) => b.label),
    byCap: grouped(bets, (b) => (b.capped ? 'Capped at the price' : 'Not capped'), [
      'Not capped',
      'Capped at the price',
    ]),
    byMove: grouped(
      bets.filter((b) => b.move !== null),
      (b) => MOVE_LABELS[b.move!],
      [MOVE_LABELS.toward, MOVE_LABELS.none, MOVE_LABELS.against],
    ),
    byChance: grouped(
      bets.filter((b) => b.chance !== null),
      (b) => chanceBand(b.chance!),
      CHANCE_BANDS.map(([label]) => label),
    ),
    byClv: grouped(
      bets.filter((b) => b.clv !== null),
      (b) => CLV_LABELS[b.clv!],
      [CLV_LABELS.beat, CLV_LABELS.same, CLV_LABELS.lost],
    ),
    noLineByScore: grouped(noLine, (b) => band(b.score), bands),
  };
}
