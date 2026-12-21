/**
 * The game-log screen's table, as plain data: which columns to show, their
 * labels, each game's values, and how the prop's column fared against a line.
 * Kept out of the screen so it can be tested without React.
 */
import type { GameLog, GameLogGame } from './api/schemas';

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
