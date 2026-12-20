/**
 * Sportsbook player-prop lines, polled from The Odds API on a cron and served
 * as one payload at /v1/odds.json.
 *
 * Lines move every few minutes, so they cannot ride the pipeline -> git -> KV
 * path the rest of the data takes. Instead a cron here asks The Odds API for
 * the events that are *due*, reshapes each response into a compact form, and
 * writes the whole set back as a single KV value.
 *
 * ## Credits, not requests, are the budget
 *
 * The /events listing is free. Each event's props cost
 * `unique markets returned x regions`, and every 10 bookmakers count as one
 * region, so one refresh of one game is up to 7 credits. Which events are due
 * is entirely driven by config (see `OddsConfig`), so moving from the free
 * tier to a paid one is a change of vars, not code. A credit guard stops
 * polling before the quota runs dry.
 *
 * ## Only the markets a game has cards in
 *
 * The pipeline publishes `v1/lines.json`: for each of this week's games, the
 * odds markets its cards are priced in (3-6 of the 7, ~66 credits a week
 * instead of ~105). A game with no cards is never fetched. If a card appears
 * after the game's first fetch -- a late scratch promotes a backup -- only the
 * missing market is fetched, and merged into the lines already held. Without
 * the file, or for an event it does not list, every market is fetched.
 *
 * ## Line movement
 *
 * When a refetch changes a book's quote, the quote it replaced is kept in the
 * event's `open` (only the first time, so it stays the opener). With one fetch
 * per game nothing moves and nothing is stored. `ODDS_OPEN_LEAD_HOURS` adds an
 * early fetch, so the 90-minute fetch has something to compare against: about
 * double the credits per game, so it is off (0) on the free tier.
 *
 * ## Closing lines
 *
 * At kickoff a game leaves odds.json. If it was fetched, its lines move to a
 * second key, `odds/closed`, served at /v1/odds-closed.json and kept for
 * CLOSED_KEEP_DAYS. The pipeline's track record attaches them to that game's
 * frozen cards on its next build. GitHub's scheduled builds run a few times
 * a game day, at random delays, so a build rarely lands in the 90 minutes
 * between a game's fetch and its kickoff, and the record was left without
 * quotes. Moving a game costs one KV read and one write, and only on a tick
 * where a fetched game kicked off.
 *
 * ## The free-plan limits this is shaped around
 *
 *   - 10 ms CPU per invocation: JSON.parse of a props response is the cost, so
 *     at most `ODDS_EVENTS_PER_TICK` events are fetched per tick.
 *   - 1,000 KV writes a day: state *is* the payload, one key, written only when
 *     something was fetched or changed.
 *   - KV is eventually consistent (~60 s). The cron runs every 5 minutes, so a
 *     tick always sees the previous tick's write and never pays twice for the
 *     same event.
 */

import { ODDS_MARKETS } from '../../app/src/domain/markets';
import { TEAMS } from '../../app/src/domain/teams';

export interface OddsEnv {
  MISMATCH_STORE: KVNamespace;
  /** `wrangler secret put ODDS_API_KEY`. Polling is off without it. */
  ODDS_API_KEY?: string;
  /** Overridden by `make worker` to point at scripts/mock-odds.mjs. */
  ODDS_API_BASE?: string;
  ODDS_ENABLED?: string;
  ODDS_BOOKS?: string;
  ODDS_FAR_MIN?: string;
  ODDS_NEAR_MIN?: string;
  ODDS_NEAR_WINDOW_MIN?: string;
  ODDS_EVENTS_PER_TICK?: string;
  ODDS_CREDIT_RESERVE?: string;
  ODDS_OPEN_LEAD_HOURS?: string;
}

export interface OddsConfig {
  enabled: boolean;
  books: string[];
  /** Refresh interval far from kickoff, minutes. 0 = never. */
  farMin: number;
  /** Refresh interval inside the near window, minutes. 0 = once, on entry. */
  nearMin: number;
  /** How long before kickoff the near window opens, minutes. */
  nearWindowMin: number;
  eventsPerTick: number;
  /** Below this many credits, only near-window fetches go ahead. */
  creditReserve: number;
  /** Fetch each game once this many hours before kickoff too, for its
   * opening prices. 0 = off. */
  openLeadHours: number;
}

/** [line, over price, under price]. Anytime TD: [null, yes price, no price]. */
export type Quote = [number | null, number | null, number | null];

export interface OddsEvent {
  home: string;
  away: string;
  commence: string;
  /** When this event's props were last fetched. Null until the first fetch. */
  fetched_at: string | null;
  /** The markets requested so far. Missing on payloads from before
   * per-game markets, where a fetch always asked for all of them. */
  markets?: string[];
  /** book -> market -> player name (as the book spells it) -> quote */
  books: Record<string, Record<string, Record<string, Quote>>>;
  /** Same shape: each quote as it was before it first moved. Only quotes
   * that have moved are here. */
  open?: Record<string, Record<string, Record<string, Quote>>>;
}

export interface OddsPayload {
  schema_version: 1;
  /** Last time anything in this payload changed. Also the ETag. */
  updated_at: string | null;
  events_listed_at: string | null;
  credits_remaining: number | null;
  last_error: string | null;
  books: string[];
  events: Record<string, OddsEvent>;
}

export interface PollReport {
  skipped?: string;
  /** Kicked-off games whose lines moved to the closed key this tick. */
  closed?: string[];
  listed: boolean;
  fetched: string[];
  failed: string[];
  wrote: boolean;
  credits: number | null;
}

export const ODDS_KEY = 'odds/current';
/** Games that have kicked off, with the last lines fetched before kickoff. */
export const CLOSED_KEY = 'odds/closed';
/** How long a kicked-off game's lines are kept for the pipeline to collect. */
export const CLOSED_KEEP_DAYS = 4;

export interface ClosedPayload {
  schema_version: 1;
  updated_at: string | null;
  /** event id -> the event as it stood at kickoff (fetched_at is before it). */
  events: Record<string, OddsEvent>;
}

export function emptyClosed(): ClosedPayload {
  return { schema_version: 1, updated_at: null, events: {} };
}

/**
 * Fold kicked-off games into the closed payload, and drop ones older than
 * CLOSED_KEEP_DAYS. Only games that were fetched carry lines worth keeping.
 * Returns whether anything changed.
 */
export function closeEvents(
  closed: ClosedPayload,
  started: Record<string, OddsEvent>,
  now: number,
): boolean {
  let changed = false;
  for (const [id, event] of Object.entries(started)) {
    if (!event.fetched_at || closed.events[id]) continue;
    closed.events[id] = event;
    changed = true;
  }
  for (const [id, event] of Object.entries(closed.events)) {
    if (now - Date.parse(event.commence) > CLOSED_KEEP_DAYS * 24 * 60 * MINUTE) {
      delete closed.events[id];
      changed = true;
    }
  }
  return changed;
}

export async function readClosed(env: OddsEnv): Promise<ClosedPayload | null> {
  return env.MISMATCH_STORE.get<ClosedPayload>(CLOSED_KEY, 'json');
}
/** Written by the payload sync from the pipeline's data/v1/lines.json. */
export const LINES_KEY = 'v1/lines.json';

/** One game of the pipeline's lines.json: team ids, not names. */
export interface LinesGame {
  id: string;
  home: string;
  away: string;
  kickoff: string | null;
  markets: string[];
}

export interface LinesPayload {
  games: LinesGame[];
}
const SPORT = 'americanfootball_nfl';
const DEFAULT_API_BASE = 'https://api.the-odds-api.com';
/** The free events listing is re-read this often, to pick up flexed games. */
const LIST_EVERY_MS = 6 * 60 * 60 * 1000;
/** Only this week's games: a line a week out is not worth the credits. */
const HORIZON_MS = 7 * 24 * 60 * 60 * 1000;
const MINUTE = 60 * 1000;

/**
 * Free-tier-safe defaults: every game fetched exactly once, when it enters the
 * 90-minute window before kickoff. ~16 games x 3-6 markets is ~70 credits a
 * week, inside 500 a month. Bet365 has no US coverage and PointsBet US is delisted; Fanatics is
 * paid-plan only, so add it to ODDS_BOOKS after upgrading.
 */
const DEFAULTS = {
  books: 'fanduel,draftkings,espnbet,betmgm',
  farMin: 0,
  nearMin: 0,
  nearWindowMin: 90,
  eventsPerTick: 3,
  creditReserve: 0,
  openLeadHours: 0,
};

function int(value: string | undefined, fallback: number): number {
  const parsed = Number.parseInt(value ?? '', 10);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : fallback;
}

export function config(env: OddsEnv): OddsConfig {
  return {
    enabled: env.ODDS_ENABLED === 'true',
    books: (env.ODDS_BOOKS || DEFAULTS.books)
      .split(',')
      .map((book) => book.trim())
      .filter(Boolean),
    farMin: int(env.ODDS_FAR_MIN, DEFAULTS.farMin),
    nearMin: int(env.ODDS_NEAR_MIN, DEFAULTS.nearMin),
    nearWindowMin: int(env.ODDS_NEAR_WINDOW_MIN, DEFAULTS.nearWindowMin),
    eventsPerTick: Math.max(1, int(env.ODDS_EVENTS_PER_TICK, DEFAULTS.eventsPerTick)),
    creditReserve: int(env.ODDS_CREDIT_RESERVE, DEFAULTS.creditReserve),
    openLeadHours: int(env.ODDS_OPEN_LEAD_HOURS, DEFAULTS.openLeadHours),
  };
}

export function emptyPayload(books: string[] = []): OddsPayload {
  return {
    schema_version: 1,
    updated_at: null,
    events_listed_at: null,
    credits_remaining: null,
    last_error: null,
    books,
    events: {},
  };
}

/** What one fetch costs: markets x (bookmakers / 10, rounded up). */
export function creditCost(cfg: OddsConfig, markets: number = ODDS_MARKETS.length): number {
  return markets * Math.max(1, Math.ceil(cfg.books.length / 10));
}

// --------------------------------------------------------------------------
// Which markets each event needs
// --------------------------------------------------------------------------

const TEAM_BY_NAME = new Map(
  Object.values(TEAMS).map((team) => [team.name.toLowerCase(), team.id]),
);

/** Two days covers a flexed kickoff without reaching next week's rematch. */
const KICKOFF_TOLERANCE_MS = 2 * 24 * 60 * 60 * 1000;

/**
 * The markets this event's cards need, or every market when lines.json is
 * missing or does not list the game: an unknown game costs credits, never
 * lines.
 */
export function wantedMarkets(event: OddsEvent, lines: LinesPayload | null): string[] {
  if (!lines) return ODDS_MARKETS;
  const home = TEAM_BY_NAME.get(event.home.toLowerCase());
  const away = TEAM_BY_NAME.get(event.away.toLowerCase());
  if (!home || !away) return ODDS_MARKETS;
  const commence = Date.parse(event.commence);
  for (const game of lines.games) {
    // Unordered: a neutral-site game can be listed either way round.
    const teams = new Set([game.home, game.away]);
    if (!teams.has(home) || !teams.has(away) || home === away) continue;
    if (game.kickoff && Math.abs(Date.parse(game.kickoff) - commence) > KICKOFF_TOLERANCE_MS) {
      continue;
    }
    return ODDS_MARKETS.filter((market) => game.markets.includes(market));
  }
  return ODDS_MARKETS;
}

/** What has been requested for this event so far. */
function fetchedMarkets(event: OddsEvent): string[] {
  if (event.markets) return event.markets;
  return event.fetched_at ? ODDS_MARKETS : [];
}

export function parseLines(value: unknown): LinesPayload | null {
  const games = (value as LinesPayload | null)?.games;
  return Array.isArray(games) ? { games } : null;
}

// --------------------------------------------------------------------------
// Scheduling: which events are due
// --------------------------------------------------------------------------

export interface Due {
  id: string;
  near: boolean;
  /** The markets to request. */
  markets: string[];
  /** True: replace the event's lines. False: add these markets to them. */
  full: boolean;
}

export function isNear(event: OddsEvent, cfg: OddsConfig, now: number): boolean {
  return Date.parse(event.commence) - now <= cfg.nearWindowMin * MINUTE;
}

/**
 * Due events, nearest kickoff first.
 *
 * Inside the near window an event is due if it has never been fetched, was
 * last fetched before the window opened, or (with `nearMin` > 0) is older than
 * `nearMin`. Outside it, only when `farMin` > 0 and it is older than that.
 * Either way it fetches only the markets its cards need (`lines`), and an
 * event with no cards is never due. Inside the window, an event fetched
 * without a market a card now needs is due for that market alone.
 */
export function dueEvents(
  payload: OddsPayload,
  cfg: OddsConfig,
  now: number,
  lines: LinesPayload | null = null,
): Due[] {
  const due: Due[] = [];
  for (const [id, event] of Object.entries(payload.events)) {
    const kickoff = Date.parse(event.commence);
    if (!(kickoff > now) || kickoff - now > HORIZON_MS) continue;
    const wanted = wantedMarkets(event, lines);
    if (wanted.length === 0) continue;

    const fetched = event.fetched_at ? Date.parse(event.fetched_at) : null;
    const near = isNear(event, cfg, now);
    let isDue: boolean;
    if (near) {
      const windowOpened = kickoff - cfg.nearWindowMin * MINUTE;
      isDue =
        fetched === null ||
        fetched < windowOpened ||
        (cfg.nearMin > 0 && now - fetched >= cfg.nearMin * MINUTE);
    } else {
      isDue =
        (cfg.farMin > 0 && (fetched === null || now - fetched >= cfg.farMin * MINUTE)) ||
        // The opening fetch: once, the first time the game is this close.
        (cfg.openLeadHours > 0 && fetched === null && kickoff - now <= cfg.openLeadHours * 60 * MINUTE);
    }
    if (isDue) {
      due.push({ id, near, markets: wanted, full: true });
      continue;
    }
    const have = fetchedMarkets(event);
    const missing = wanted.filter((market) => !have.includes(market));
    if (near && missing.length) due.push({ id, near, markets: missing, full: false });
  }
  due.sort(
    (a, b) =>
      Date.parse(payload.events[a.id]!.commence) - Date.parse(payload.events[b.id]!.commence),
  );
  return due;
}

/**
 * Apply the credit guard and the per-tick cap. With credits below the reserve
 * only near-window events go ahead, and only as many as the credits left pay
 * for, each at its own cost (its markets).
 */
export function selectFetches(due: Due[], cfg: OddsConfig, credits: number | null): Due[] {
  let allowed = due;
  if (credits === null) return allowed.slice(0, cfg.eventsPerTick);
  if (credits < cfg.creditReserve) allowed = due.filter((d) => d.near);
  const picked: Due[] = [];
  let left = credits;
  for (const d of allowed) {
    if (picked.length >= cfg.eventsPerTick) break;
    const cost = creditCost(cfg, d.markets.length);
    if (cost > left) continue;
    picked.push(d);
    left -= cost;
  }
  return picked;
}

/**
 * Fold a fetch into the event. A full fetch replaces its lines; a top-up adds
 * its markets to the ones held (and drops what a book no longer quotes in
 * them).
 */
export function applyFetch(held: OddsEvent | undefined, fresh: OddsEvent, due: Due): OddsEvent {
  const open = held ? moved(held, fresh, due.markets) : undefined;
  const withOpen = (event: OddsEvent): OddsEvent => (open ? { ...event, open } : event);
  if (due.full || !held) return withOpen({ ...fresh, markets: [...due.markets] });
  const books: OddsEvent['books'] = {};
  for (const [book, markets] of Object.entries(held.books)) {
    const kept = Object.fromEntries(
      Object.entries(markets).filter(([market]) => !due.markets.includes(market)),
    );
    if (Object.keys(kept).length) books[book] = kept;
  }
  for (const [book, markets] of Object.entries(fresh.books)) {
    books[book] = { ...books[book], ...markets };
  }
  const markets = ODDS_MARKETS.filter(
    (market) => fetchedMarkets(held).includes(market) || due.markets.includes(market),
  );
  return withOpen({ ...fresh, books, markets });
}

const sameQuote = (a: Quote, b: Quote) => a[0] === b[0] && a[1] === b[1] && a[2] === b[2];

/**
 * The event's openers after this fetch: every quote already there, plus, for
 * each quote this fetch changed for the first time, the quote it replaced.
 * The held quote is still the first one seen until it first moves, so it is
 * the opener. Undefined when nothing has ever moved.
 */
function moved(
  held: OddsEvent,
  fresh: OddsEvent,
  markets: string[],
): OddsEvent['open'] | undefined {
  const open: NonNullable<OddsEvent['open']> = structuredClone(held.open ?? {});
  let any = Object.keys(open).length > 0;
  for (const [book, byMarket] of Object.entries(held.books)) {
    for (const [market, players] of Object.entries(byMarket)) {
      if (!markets.includes(market)) continue;
      for (const [player, quote] of Object.entries(players)) {
        const now = fresh.books[book]?.[market]?.[player];
        if (!now || sameQuote(now, quote) || open[book]?.[market]?.[player]) continue;
        ((open[book] ??= {})[market] ??= {})[player] = quote;
        any = true;
      }
    }
  }
  return any ? open : undefined;
}

// --------------------------------------------------------------------------
// Reshaping The Odds API responses
// --------------------------------------------------------------------------

interface ApiEvent {
  id: string;
  commence_time: string;
  home_team: string;
  away_team: string;
}

interface ApiOutcome {
  name: string;
  description?: string;
  price?: number;
  point?: number;
}

interface ApiEventOdds extends ApiEvent {
  bookmakers?: {
    key: string;
    markets?: { key: string; outcomes?: ApiOutcome[] }[];
  }[];
}

/** Over/Yes fill slot 1, Under/No slot 2. The anytime-TD shape is not
 * documented, so both spellings are accepted. */
const SIDE: Record<string, 1 | 2> = { over: 1, yes: 1, under: 2, no: 2 };

export function compactEvent(api: ApiEventOdds, fetchedAt: string): OddsEvent {
  const books: OddsEvent['books'] = {};
  for (const bookmaker of api.bookmakers ?? []) {
    const markets: Record<string, Record<string, Quote>> = {};
    for (const market of bookmaker.markets ?? []) {
      const players: Record<string, Quote> = {};
      for (const outcome of market.outcomes ?? []) {
        const side = SIDE[outcome.name.toLowerCase()];
        const player = outcome.description;
        if (!side || !player) continue;
        const quote = (players[player] ??= [null, null, null]);
        quote[side] = outcome.price ?? null;
        // A book can post the over and under at different points for the same
        // player (alternate lines). Keep the over's point: it is the headline.
        if (typeof outcome.point === 'number' && (side === 1 || quote[0] === null)) {
          quote[0] = outcome.point;
        }
      }
      if (Object.keys(players).length) markets[market.key] = players;
    }
    if (Object.keys(markets).length) books[bookmaker.key] = markets;
  }
  return {
    home: api.home_team,
    away: api.away_team,
    commence: api.commence_time,
    fetched_at: fetchedAt,
    books,
  };
}

/**
 * Fold a fresh /events listing into the payload: new events appear unfetched,
 * moved kickoffs are updated, and events no longer listed (or out of the
 * horizon) are dropped. Lines already held are kept.
 */
export function mergeListing(
  payload: OddsPayload,
  listing: ApiEvent[],
  now: number,
): Record<string, OddsEvent> {
  const events: Record<string, OddsEvent> = {};
  for (const item of listing) {
    const kickoff = Date.parse(item.commence_time);
    if (!(kickoff > now) || kickoff - now > HORIZON_MS) continue;
    const held = payload.events[item.id];
    events[item.id] = {
      home: item.home_team,
      away: item.away_team,
      commence: item.commence_time,
      fetched_at: held?.fetched_at ?? null,
      ...(held?.markets ? { markets: held.markets } : {}),
      books: held?.books ?? {},
      ...(held?.open ? { open: held.open } : {}),
    };
  }
  return events;
}

// --------------------------------------------------------------------------
// The tick
// --------------------------------------------------------------------------

class ApiError extends Error {}

async function api<T>(
  env: OddsEnv,
  path: string,
  params: Record<string, string>,
): Promise<{ body: T; remaining: number | null }> {
  const url = new URL(`${(env.ODDS_API_BASE || DEFAULT_API_BASE).replace(/\/+$/, '')}${path}`);
  url.searchParams.set('apiKey', env.ODDS_API_KEY ?? '');
  for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);

  const response = await fetch(url.toString(), { headers: { accept: 'application/json' } });
  const header = response.headers.get('x-requests-remaining');
  const remaining = header !== null && header !== '' ? Number(header) : null;
  if (!response.ok) {
    // Never echo the URL: it carries the key.
    const detail = (await response.text()).slice(0, 200);
    throw new ApiError(`${path.split('/').slice(-1)[0]}: HTTP ${response.status} ${detail}`);
  }
  return { body: (await response.json()) as T, remaining: Number.isFinite(remaining) ? remaining : null };
}

function dropStarted(events: Record<string, OddsEvent>, now: number): boolean {
  let dropped = false;
  for (const [id, event] of Object.entries(events)) {
    if (!(Date.parse(event.commence) > now)) {
      delete events[id];
      dropped = true;
    }
  }
  return dropped;
}

export async function readOdds(env: OddsEnv): Promise<OddsPayload | null> {
  return env.MISMATCH_STORE.get<OddsPayload>(ODDS_KEY, 'json');
}

export async function pollOdds(env: OddsEnv, now = Date.now()): Promise<PollReport> {
  const cfg = config(env);
  const report: PollReport = { listed: false, fetched: [], failed: [], wrote: false, credits: null };
  if (!cfg.enabled) return { ...report, skipped: 'ODDS_ENABLED is not "true"' };
  if (!env.ODDS_API_KEY) return { ...report, skipped: 'no ODDS_API_KEY secret' };

  const payload = (await readOdds(env)) ?? emptyPayload(cfg.books);
  const before = payload.last_error;
  let changed = payload.books.join() !== cfg.books.join();
  payload.books = cfg.books;
  const stamp = new Date(now).toISOString();
  const errors: string[] = [];

  // Kicked-off games with lines go to the closed key before the listing or
  // dropStarted below removes them.
  const started = Object.fromEntries(
    Object.entries(payload.events).filter(
      ([, event]) => event.fetched_at && !(Date.parse(event.commence) > now),
    ),
  );
  if (Object.keys(started).length) {
    try {
      const closed = (await readClosed(env)) ?? emptyClosed();
      if (closeEvents(closed, started, now)) {
        closed.updated_at = stamp;
        await env.MISMATCH_STORE.put(CLOSED_KEY, JSON.stringify(closed));
        report.closed = Object.keys(started);
      }
    } catch (error) {
      errors.push(`closed: ${error instanceof Error ? error.message : String(error)}`);
    }
  }

  const listedAt = payload.events_listed_at ? Date.parse(payload.events_listed_at) : 0;
  if (now - listedAt >= LIST_EVERY_MS) {
    try {
      const { body, remaining } = await api<ApiEvent[]>(env, `/v4/sports/${SPORT}/events`, {});
      payload.events = mergeListing(payload, body, now);
      payload.events_listed_at = stamp;
      if (remaining !== null) payload.credits_remaining = remaining;
      report.listed = true;
      changed = true;
    } catch (error) {
      errors.push(error instanceof Error ? error.message : String(error));
    }
  }

  if (dropStarted(payload.events, now)) changed = true;

  const lines = parseLines(await env.MISMATCH_STORE.get(LINES_KEY, 'json').catch(() => null));
  const picked = selectFetches(dueEvents(payload, cfg, now, lines), cfg, payload.credits_remaining);
  for (const due of picked) {
    const { id } = due;
    try {
      const { body, remaining } = await api<ApiEventOdds>(
        env,
        `/v4/sports/${SPORT}/events/${encodeURIComponent(id)}/odds`,
        {
          markets: due.markets.join(','),
          bookmakers: cfg.books.join(','),
          oddsFormat: 'american',
        },
      );
      payload.events[id] = applyFetch(payload.events[id], compactEvent(body, stamp), due);
      if (remaining !== null) payload.credits_remaining = remaining;
      report.fetched.push(id);
      changed = true;
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      report.failed.push(`${id}: ${message}`);
      errors.push(message);
    }
  }

  // An error is only written when it differs from the last one: a bad key
  // would otherwise burn a KV write every tick.
  payload.last_error = errors.length ? errors.join('; ') : null;
  if (payload.last_error !== before) changed = true;

  if (changed) {
    payload.updated_at = stamp;
    await env.MISMATCH_STORE.put(ODDS_KEY, JSON.stringify(payload));
    report.wrote = true;
  }
  report.credits = payload.credits_remaining;
  return report;
}
