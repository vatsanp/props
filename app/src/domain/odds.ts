/**
 * Matching sportsbook lines to the app's prop cards.
 *
 * The Worker passes The Odds API's data through nearly raw: games are named by
 * full team name ("Kansas City Chiefs") and players as each book spells them.
 * Matching happens here, on-device, where the team table already lives and the
 * Worker's 10 ms CPU budget is not at stake.
 *
 * Pure -- no React, no network -- so odds.test.ts runs it under plain tsx.
 */

import type { LineModel, Odds, OddsEvent, Quote, Recommendation } from '../api/schemas';
import {
  americanToProb,
  chanceOver,
  chanceTd,
  DEFAULT_LINE_MODEL,
  expectedValue,
  noVig,
  type Chance,
} from './chance';
import { MARKETS } from './markets';

export { americanToProb };
import { TEAMS } from './teams';

/** Display names for the Odds API bookmaker keys the Worker may request. */
export const BOOK_NAMES: Record<string, string> = {
  fanduel: 'FanDuel',
  draftkings: 'DraftKings',
  espnbet: 'theScore Bet',
  betmgm: 'BetMGM',
  fanatics: 'Fanatics',
  williamhill_us: 'Caesars',
  betrivers: 'BetRivers',
  hardrockbet: 'Hard Rock',
};

export const bookName = (key: string): string => BOOK_NAMES[key] ?? key;

/** Short names for a prop row, where the full name does not fit. */
const BOOK_SHORT: Record<string, string> = {
  fanduel: 'FD',
  draftkings: 'DK',
  espnbet: 'theScore',
  betmgm: 'MGM',
  fanatics: 'Fanatics',
  williamhill_us: 'CZR',
  betrivers: 'BetRivers',
  hardrockbet: 'Hard Rock',
};

export const bookShort = (key: string): string => BOOK_SHORT[key] ?? bookName(key);

export interface BookLine {
  book: string;
  /** Null for anytime TD, which is priced yes/no rather than over/under. */
  line: number | null;
  over: number | null;
  under: number | null;
  /** Our chance of the over (or of a TD) at this book's line; null without a projection. */
  chance: Chance | null;
  /** This book's own chance, margin removed when it posts both sides. */
  pBook: number | null;
  /** The chance used for pricing: ours leaned toward the book's. */
  pWin: number | null;
  /** Expected value per unit staked on the over / yes at this book. */
  ev: number | null;
  /** This book's first quote, when it has moved since. */
  open: Quote | null;
}

/** How a book's line has moved since it opened. Shown, never scored. */
export interface Move {
  open: Quote;
  /** Line now minus line then. Null for anytime TD. */
  lineDelta: number | null;
  /** Which side the market moved toward: a higher line, or a shorter over
   * (yes) price at the same line, is toward the over. */
  toward: 'over' | 'under' | null;
}

export interface Lines {
  oddsMarket: string;
  isTd: boolean;
  books: BookLine[];
  /** Median line across books. Null for anytime TD. */
  consensus: number | null;
  /** Anytime TD: the books' average no-vig probability of a touchdown (two-sided books when any). */
  impliedYes: number | null;
  /**
   * The book with the highest expected value for the over / yes. Without a
   * projection to price against: the lowest line, then the best price (TD:
   * the best yes price).
   */
  best: BookLine | null;
  /** The best book's movement since it opened, when it has moved. */
  move: Move | null;
  fetchedAt: string | null;
}

// --------------------------------------------------------------------------
// Names

const SUFFIX = /\s+(jr|sr|ii|iii|iv|v)$/;

/** "A.J. Brown" and "AJ Brown", "Amon-Ra St. Brown" and "Amon-Ra St Brown". */
export function normalizeName(name: string): string {
  return name
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[.'’`]/g, '')
    .replace(/[-_,]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(SUFFIX, '');
}

/**
 * The quote for `player` in one book's market. Exact (normalized) first; then
 * the same surname and first initial, but only if exactly one player fits --
 * "Josh Downs" must never pick up "Jalen Downs" when both are listed.
 */
export function findQuote(
  market: Record<string, Quote> | undefined,
  player: string,
): Quote | null {
  if (!market) return null;
  const wanted = normalizeName(player);
  const entries = Object.entries(market).map(([name, quote]) => [normalizeName(name), quote] as const);
  const exact = entries.find(([name]) => name === wanted);
  if (exact) return exact[1];

  const parts = wanted.split(' ');
  const last = parts.slice(1).join(' ');
  const initial = parts[0]?.[0];
  if (!last || !initial) return null;
  const loose = entries.filter(([name]) => {
    const p = name.split(' ');
    return p.slice(1).join(' ') === last && p[0]?.[0] === initial;
  });
  return loose.length === 1 ? loose[0]![1] : null;
}

// --------------------------------------------------------------------------
// Games

const TEAM_BY_NAME = new Map(
  Object.values(TEAMS).map((team) => [team.name.toLowerCase(), team.id]),
);

export function teamIdFromName(name: string): string | undefined {
  return TEAM_BY_NAME.get(name.toLowerCase());
}

/** Two days covers a flexed kickoff without reaching next week's rematch. */
const KICKOFF_TOLERANCE_MS = 2 * 24 * 60 * 60 * 1000;

export function findEvent(odds: Odds, card: Recommendation): OddsEvent | null {
  const teams = new Set([card.player.team, card.defense.team]);
  const kickoff = card.kickoff ? Date.parse(card.kickoff) : null;
  for (const event of Object.values(odds.events)) {
    const home = teamIdFromName(event.home);
    const away = teamIdFromName(event.away);
    if (!home || !away || !teams.has(home) || !teams.has(away) || home === away) continue;
    if (kickoff !== null && Math.abs(Date.parse(event.commence) - kickoff) > KICKOFF_TOLERANCE_MS) {
      continue;
    }
    return event;
  }
  return null;
}

// --------------------------------------------------------------------------
// Prices

export function formatAmerican(price: number | null): string {
  if (price === null) return '—';
  return price > 0 ? `+${price}` : `${price}`;
}

/** The overround of a -110/-110 market, removed from a price posted alone. */
const ONE_SIDED_MARGIN = 220 / 210;

/** A price posted without its other side, with a typical margin taken off. */
const oneSided = (price: number) => americanToProb(price) / ONE_SIDED_MARGIN;

const mean = (values: number[]) => values.reduce((a, b) => a + b, 0) / values.length;

function median(values: number[]): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid]! : (sorted[mid - 1]! + sorted[mid]!) / 2;
}

/** A book's quote for this card: [book key, [line, over, under]]. */
export type BookQuote = [string, Quote];

/**
 * Every book's quote for this card from the live odds. Empty when there is no
 * matching game, the game has started (pregame lines only), or no book quotes
 * this player in this market.
 */
export function quotesFor(
  card: Recommendation,
  odds: Odds | undefined | null,
  now: number = Date.now(),
): { quotes: BookQuote[]; opens: BookQuote[]; fetchedAt: string | null } {
  const none = { quotes: [], opens: [], fetchedAt: null };
  if (!odds) return none;
  const oddsMarket = MARKETS[card.market]?.oddsMarket;
  if (!oddsMarket) return none;
  const event = findEvent(odds, card);
  if (!event || !(Date.parse(event.commence) > now)) return none;
  const quotes: BookQuote[] = [];
  const opens: BookQuote[] = [];
  for (const book of odds.books.length ? odds.books : Object.keys(event.books)) {
    const quote = findQuote(event.books[book]?.[oddsMarket], card.player.name);
    if (quote) quotes.push([book, quote]);
    const open = findQuote(event.open?.[book]?.[oddsMarket], card.player.name);
    if (open) opens.push([book, open]);
  }
  return { quotes, opens, fetchedAt: event.fetched_at };
}

/** Which way a quote moved from `open` to `now`, or null if it did not. */
export function lineMove(open: Quote, now: Quote, isTd: boolean): Move | null {
  const lineDelta = isTd || open[0] === null || now[0] === null ? null : now[0] - open[0];
  let toward: Move['toward'] = null;
  if (lineDelta) {
    toward = lineDelta > 0 ? 'over' : 'under';
  } else if (open[1] !== null && now[1] !== null) {
    const p = (q: Quote) => (q[2] !== null ? noVig(q[1]!, q[2]) : americanToProb(q[1]!));
    const shift = p(now) - p(open);
    toward = Math.abs(shift) < 1e-9 ? null : shift > 0 ? 'over' : 'under';
  }
  if (!toward && !lineDelta) return null;
  return { open, lineDelta, toward };
}

/**
 * Every book's line for this card, plus the consensus. Null when there is no
 * matching game, the game has started (pregame lines only), or no book quotes
 * this player in this market.
 */
export function linesFor(
  card: Recommendation,
  odds: Odds | undefined | null,
  now: number = Date.now(),
  model: LineModel = DEFAULT_LINE_MODEL,
): Lines | null {
  const { quotes, opens, fetchedAt } = quotesFor(card, odds, now);
  return linesFromQuotes(card, quotes, model, fetchedAt, opens);
}

/**
 * The lines from a set of quotes -- live ones, or the ones frozen at kickoff
 * in the track record (record.ts). Null when no quote is usable.
 */
export function linesFromQuotes(
  card: Recommendation,
  bookQuotes: BookQuote[],
  model: LineModel = DEFAULT_LINE_MODEL,
  fetchedAt: string | null = null,
  opens: BookQuote[] = [],
): Lines | null {
  const oddsMarket = MARKETS[card.market]?.oddsMarket;
  if (!oddsMarket) return null;
  const openBy = new Map(opens);
  const isTd = oddsMarket === 'player_anytime_td';
  const quotes = bookQuotes.filter(([, q]) => q[1] !== null && (isTd || q[0] !== null));
  if (!quotes.length) return null;

  // Anytime TD is one event at every book, so every book gets the market's
  // chance: the average of the books that post both sides. A lone yes price
  // still carries the margin, which would flatter every book's EV.
  const twoSided = quotes.filter(([, q]) => q[2] !== null);
  const tdBook = !isTd
    ? null
    : twoSided.length
      ? mean(twoSided.map(([, q]) => noVig(q[1]!, q[2])))
      : mean(quotes.map(([, q]) => oneSided(q[1]!)));

  const books: BookLine[] = [];
  for (const [book, [line, over, under]] of quotes) {
    const chance = isTd ? chanceTd(card, model) : chanceOver(card, line!, model);
    // Over/under lines differ by book, so each is read on its own.
    const pBook = isTd ? tdBook! : under !== null ? noVig(over!, under) : oneSided(over!);
    const w = Math.min(1, Math.max(0, model.model_weight));
    const pWin = chance ? w * chance.p + (1 - w) * pBook : null;
    books.push({
      book,
      line: isTd ? null : line,
      over: over!,
      under,
      chance,
      pBook,
      pWin,
      ev: pWin === null ? null : expectedValue(pWin, over!),
      open: openBy.get(book) ?? null,
    });
  }

  let best: BookLine | null = null;
  for (const b of books) {
    if (!best) {
      best = b;
      continue;
    }
    if (b.ev !== null && best.ev !== null) {
      if (b.ev > best.ev) best = b;
    } else if (isTd) {
      if ((b.over ?? -Infinity) > (best.over ?? -Infinity)) best = b;
    } else if (
      b.line! < best.line! ||
      (b.line === best.line && (b.over ?? -Infinity) > (best.over ?? -Infinity))
    ) {
      best = b;
    }
  }


  return {
    oddsMarket,
    isTd,
    books,
    consensus: isTd ? null : median(books.map((b) => b.line!)),
    impliedYes: tdBook,
    best,
    move: best?.open
      ? lineMove(best.open, [best.line, best.over, best.under], isTd)
      : null,
    fetchedAt,
  };
}

/** "4m ago", for the freshness note under the lines. */
export function ago(iso: string | null | undefined, now: number = Date.now()): string | null {
  if (!iso) return null;
  const minutes = Math.max(0, Math.round((now - Date.parse(iso)) / 60000));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  return hours < 24 ? `${hours}h ago` : `${Math.round(hours / 24)}d ago`;
}
