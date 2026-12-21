/**
 * The game-log screen's table, as plain data: which columns to show, their
 * labels, each game's values, and how the prop's column fared against a line.
 * Kept out of the screen so it can be tested without React.
 */
import type { GameLog, GameLogGame, Players } from './api/schemas';
import { MARKETS, MARKET_ORDER, type MarketDef } from './domain/markets';

const LABELS: Record<string, string> = {
  completions: 'Cmp',
  attempts: 'Att',
  passing_yards: 'Pass Yds',
  passing_tds: 'Pass TD',
  passing_interceptions: 'Int',
  carries: 'Car',
  rushing_yards: 'Rush Yds',
  rushing_tds: 'Rush TD',
  targets: 'Tgt',
  receptions: 'Rec',
  receiving_yards: 'Rec Yds',
  receiving_tds: 'Rec TD',
};

export function columnLabel(column: string): string {
  return LABELS[column] ?? column.replace(/_/g, ' ');
}

export interface LogColumn {
  key: string;
  label: string;
  /** The prop's own number: highlighted, and judged against the line. */
  prop: boolean;
  value: (game: GameLogGame) => number | null;
}

function played(game: GameLogGame): boolean {
  return game.played !== false && Array.isArray(game.stats);
}

function sumOf(log: GameLog, columns: string[]) {
  const indexes = columns.map((c) => log.columns.indexOf(c)).filter((i) => i >= 0);
  return (game: GameLogGame): number | null =>
    played(game) ? indexes.reduce((total, i) => total + (game.stats?.[i] ?? 0), 0) : null;
}

/**
 * The stat columns to show, in the log's order. A column that is zero in every
 * game he played is dropped (a receiver's carries, usually), except the prop's.
 * A prop built from one column highlights it; one that sums several (anytime
 * TD: rushing plus receiving) gets its own column up front, labelled `unit`.
 */
export function tableColumns(log: GameLog, marketColumns: string[], unit: string): LogColumn[] {
  const games = log.games.filter(played);
  const single = marketColumns.length === 1 ? marketColumns[0] : null;
  const out: LogColumn[] = [];
  if (marketColumns.length > 1) {
    out.push({ key: 'prop', label: unit, prop: true, value: sumOf(log, marketColumns) });
  }
  log.columns.forEach((column) => {
    const value = sumOf(log, [column]);
    const isProp = column === single;
    if (!isProp && !games.some((g) => (value(g) ?? 0) !== 0)) return;
    out.push({ key: column, label: columnLabel(column), prop: isProp, value });
  });
  return out;
}

/** "@ KC" away, "vs KC" at home. */
export function opponentLabel(game: Pick<GameLogGame, 'opponent' | 'home'>): string {
  if (!game.opponent) return '—';
  return game.home === false ? `@ ${game.opponent}` : `vs ${game.opponent}`;
}

/** Whether a game's value cleared the line: null on a push or with no line. */
export function overLine(value: number | null, line: number | null | undefined): boolean | null {
  if (value == null || line == null || Number.isNaN(line) || value === line) return null;
  return value > line;
}

/** A column's average over the games he played, null if he played none. */
export function average(log: GameLog, column: LogColumn): number | null {
  const values = log.games.filter(played).map(column.value).filter((v): v is number => v != null);
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
}

/** "Cleared 20.5 in 7 of 10 games", or null with no line or no games. */
export function lineSummary(log: GameLog, column: LogColumn | undefined, line: number | null | undefined): string | null {
  if (!column || line == null || Number.isNaN(line)) return null;
  const games = log.games.filter(played);
  if (!games.length) return null;
  const hits = games.filter((g) => overLine(column.value(g), line) === true).length;
  return `Cleared ${line} in ${hits} of ${games.length} games`;
}

/** A game's figure as shown: whole numbers bare, the rest to one decimal. */
export function figure(value: number | null): string {
  if (value == null) return '—';
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

/** One player's season from players.json, in the shape the table reads. */
export function playerLog(players: Players | undefined, id: string): GameLog | undefined {
  const player = players?.players.find((p) => p.id === id);
  if (!players || !player) return undefined;
  return {
    name: player.name,
    team: player.team,
    position: player.position,
    columns: players.columns[player.position] ?? [],
    games: player.games,
  };
}

export interface SeasonRow {
  column: string;
  label: string;
  total: number;
  perGame: number;
}

/** Games played and missed, and each column's total and per-game average. */
export function seasonStats(log: GameLog): { played: number; missed: number; rows: SeasonRow[] } {
  const games = log.games.filter(played);
  const rows = log.columns.map((column, i) => {
    const total = games.reduce((sum, g) => sum + (g.stats?.[i] ?? 0), 0);
    return { column, label: columnLabel(column), total, perGame: games.length ? total / games.length : 0 };
  });
  return { played: games.length, missed: log.games.length - games.length, rows };
}

/** The prop markets a position has, in the app's usual order. */
export function marketsFor(position: string): MarketDef[] {
  return MARKET_ORDER.map((id) => MARKETS[id]!).filter((m) => m.position === position);
}

function isTd(market: MarketDef): boolean {
  return market.oddsMarket === 'player_anytime_td';
}

/**
 * The line a chart starts at: half a TD for anytime TD; else the book's line
 * when he has one this week; else his per-game average, snapped to the x.5
 * below it, since lines sit on halves.
 */
export function defaultLine(log: GameLog, market: MarketDef, bookLine?: number | null): number {
  if (isTd(market)) return 0.5;
  if (bookLine != null && Number.isFinite(bookLine)) return bookLine;
  const column = tableColumns(log, market.columns, market.unit).find((c) => c.prop);
  const avg = column ? average(log, column) : null;
  return avg == null ? 0.5 : Math.floor(avg) + 0.5;
}

/** The nudges the line stepper offers: none for TD, 1 for counts, 1 and 5 for yards. */
export function lineSteps(market: MarketDef): number[] {
  if (isTd(market)) return [];
  return market.unit === 'yds' ? [-5, -1, 1, 5] : [-1, 1];
}

export interface HitRecord {
  over: number;
  under: number;
  push: number;
  games: number;
  last5: { over: number; games: number };
}

/** How his games played went against a line, overall and over the last five. */
export function hitRecord(log: GameLog, column: LogColumn | undefined, line: number): HitRecord {
  const values = column
    ? log.games.filter(played).map(column.value).filter((v): v is number => v != null)
    : [];
  const tally = (vs: number[]) => ({
    over: vs.filter((v) => overLine(v, line) === true).length,
    under: vs.filter((v) => overLine(v, line) === false).length,
  });
  const all = tally(values);
  const recent = values.slice(-5);
  return {
    ...all,
    push: values.length - all.over - all.under,
    games: values.length,
    last5: { over: tally(recent).over, games: recent.length },
  };
}

function normalize(text: string): string {
  return text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[.'’-]/g, '');
}

/** True when every word typed appears in the name, ignoring case, accents and punctuation. */
export function matchesSearch(name: string, query: string): boolean {
  const target = normalize(name);
  return normalize(query)
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => target.includes(word));
}
