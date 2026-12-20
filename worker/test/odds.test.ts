/**
 * The odds poller's scheduling, credit guard and reshaping, with KV and
 * The Odds API faked. No network, no wrangler.
 *
 *   cd worker && npm test        (runs with the app's tsx)
 */

import assert from 'node:assert/strict';

import { ODDS_MARKETS } from '../../app/src/domain/markets';
import {
  CLOSED_KEY,
  CLOSED_KEEP_DAYS,
  LINES_KEY,
  ODDS_KEY,
  closeEvents,
  emptyClosed,
  type ClosedPayload,
  applyFetch,
  compactEvent,
  config,
  creditCost,
  dueEvents,
  emptyPayload,
  mergeListing,
  pollOdds,
  selectFetches,
  wantedMarkets,
  type Due,
  type LinesPayload,
  type OddsEnv,
  type OddsEvent,
  type OddsPayload,
} from '../src/odds';

const MIN = 60_000;
const NOW = Date.parse('2026-11-29T16:00:00Z');
const iso = (ms: number) => new Date(ms).toISOString();

const tests: Array<[string, () => void | Promise<void>]> = [];
const test = (name: string, run: () => void | Promise<void>) => tests.push([name, run]);

function event(kickoffInMin: number, fetchedMinAgo: number | null = null): OddsEvent {
  return {
    home: 'Kansas City Chiefs',
    away: 'Denver Broncos',
    commence: iso(NOW + kickoffInMin * MIN),
    fetched_at: fetchedMinAgo === null ? null : iso(NOW - fetchedMinAgo * MIN),
    books: {},
  };
}

function payloadWith(events: Record<string, OddsEvent>): OddsPayload {
  return { ...emptyPayload(), events };
}

const FREE = config({ ODDS_ENABLED: 'true' } as OddsEnv);
const PAID = config({
  ODDS_ENABLED: 'true',
  ODDS_FAR_MIN: '60',
  ODDS_NEAR_MIN: '5',
  ODDS_NEAR_WINDOW_MIN: '180',
} as OddsEnv);

// --------------------------------------------------------------------------

test('defaults are the free-tier books and one fetch per game', () => {
  assert.deepEqual(FREE.books, ['fanduel', 'draftkings', 'espnbet', 'betmgm']);
  assert.equal(FREE.farMin, 0);
  assert.equal(FREE.nearMin, 0);
  assert.equal(creditCost(FREE), ODDS_MARKETS.length);
  assert.equal(ODDS_MARKETS.length, 7, 'one key per distinct Odds API market');
});

test('free tier: nothing is due until the 90-minute window opens', () => {
  const due = dueEvents(payloadWith({ far: event(600), near: event(80) }), FREE, NOW);
  assert.deepEqual(due.map((d) => d.id), ['near']);
});

test('free tier: a game fetched inside the window is not fetched again', () => {
  const p = payloadWith({ once: event(80, 5) });
  assert.deepEqual(dueEvents(p, FREE, NOW), []);
});

test('a fetch from before the window opened does not count', () => {
  const p = payloadWith({ stale: event(80, 30) }); // fetched at T-110, window opened at T-90
  assert.deepEqual(dueEvents(p, FREE, NOW).map((d) => d.id), ['stale']);
});

test('paid cadence: far games hourly, near games every 5 minutes', () => {
  const p = payloadWith({
    farFresh: event(600, 30),
    farStale: event(600, 61),
    nearFresh: event(60, 2),
    nearStale: event(60, 6),
  });
  assert.deepEqual(dueEvents(p, PAID, NOW).map((d) => d.id).sort(), ['farStale', 'nearStale']);
});

test('started games and games past the horizon are never due', () => {
  const p = payloadWith({ started: event(-1), nextWeek: event(8 * 24 * 60) });
  assert.deepEqual(dueEvents(p, PAID, NOW), []);
});

test('due events come nearest kickoff first and are capped per tick', () => {
  const p = payloadWith({ c: event(85), a: event(10), b: event(40), d: event(89) });
  const ids = selectFetches(dueEvents(p, FREE, NOW), FREE, null).map((d) => d.id);
  assert.deepEqual(ids, ['a', 'b', 'c']);
});

test('credit guard: under the reserve only near games; under one refresh nothing', () => {
  const cfg = { ...PAID, creditReserve: 100 };
  const all = { markets: ODDS_MARKETS, full: true };
  const due: Due[] = [
    { id: 'near', near: true, ...all },
    { id: 'far', near: false, ...all },
  ];
  const ids = (credits: number) => selectFetches(due, cfg, credits).map((d) => d.id);
  assert.deepEqual(ids(500), ['near', 'far']);
  assert.deepEqual(ids(50), ['near']);
  assert.deepEqual(ids(6), []);
  assert.deepEqual(ids(7), ['near'], 'exactly one refresh left');
});

test('reshaping: over/under become [line, over, under]', () => {
  const compact = compactEvent(
    {
      id: 'e1',
      commence_time: iso(NOW + 60 * MIN),
      home_team: 'Kansas City Chiefs',
      away_team: 'Denver Broncos',
      bookmakers: [
        {
          key: 'fanduel',
          markets: [
            {
              key: 'player_reception_yds',
              outcomes: [
                { name: 'Over', description: 'Travis Kelce', price: -115, point: 54.5 },
                { name: 'Under', description: 'Travis Kelce', price: -105, point: 54.5 },
              ],
            },
            {
              key: 'player_anytime_td',
              outcomes: [
                { name: 'Yes', description: 'Travis Kelce', price: 150 },
                { name: 'No', description: 'Travis Kelce', price: -200 },
              ],
            },
            { key: 'player_pass_tds', outcomes: [] },
          ],
        },
        { key: 'betmgm', markets: [] },
      ],
    },
    iso(NOW),
  );
  assert.deepEqual(compact.books, {
    fanduel: {
      player_reception_yds: { 'Travis Kelce': [54.5, -115, -105] },
      player_anytime_td: { 'Travis Kelce': [null, 150, -200] },
    },
  });
  assert.equal(compact.fetched_at, iso(NOW));
});

test('a new listing keeps lines already held and drops vanished games', () => {
  const held = payloadWith({ keep: { ...event(60, 1), books: { fanduel: {} } }, gone: event(60) });
  const merged = mergeListing(
    held,
    [
      { id: 'keep', commence_time: iso(NOW + 45 * MIN), home_team: 'A', away_team: 'B' },
      { id: 'new', commence_time: iso(NOW + 300 * MIN), home_team: 'C', away_team: 'D' },
    ],
    NOW,
  );
  assert.deepEqual(Object.keys(merged).sort(), ['keep', 'new']);
  assert.ok(merged.keep!.books.fanduel, 'lines survive a re-list');
  assert.equal(merged.keep!.commence, iso(NOW + 45 * MIN), 'kickoff moves with the listing');
  assert.equal(merged.new!.fetched_at, null);
});

// --------------------------------------------------------------------------
// Only the markets a game's cards need

const LINES: LinesPayload = {
  games: [
    { id: 'g1', home: 'KC', away: 'DEN', kickoff: iso(NOW + 80 * MIN), markets: ['player_receptions', 'player_anytime_td'] },
    { id: 'g2', home: 'MIA', away: 'BUF', kickoff: iso(NOW + 80 * MIN), markets: [] },
  ],
};

function named(home: string, away: string, kickoffInMin: number, fetchedMinAgo: number | null = null) {
  return { ...event(kickoffInMin, fetchedMinAgo), home, away };
}

test('wanted markets come from lines.json by team names and kickoff', () => {
  const kc = named('Kansas City Chiefs', 'Denver Broncos', 80);
  assert.deepEqual(wantedMarkets(kc, LINES), ['player_receptions', 'player_anytime_td']);
  const flipped = named('Denver Broncos', 'Kansas City Chiefs', 80);
  assert.deepEqual(wantedMarkets(flipped, LINES), ['player_receptions', 'player_anytime_td']);
  const rematch = named('Kansas City Chiefs', 'Denver Broncos', 80 + 7 * 24 * 60);
  assert.deepEqual(wantedMarkets(rematch, LINES), ODDS_MARKETS, 'a week later is another game');
  assert.deepEqual(wantedMarkets(named('Buffalo Bills', 'Miami Dolphins', 80), LINES), []);
});

test('no lines.json, or a game it does not list: every market', () => {
  const kc = named('Kansas City Chiefs', 'Denver Broncos', 80);
  assert.deepEqual(wantedMarkets(kc, null), ODDS_MARKETS);
  assert.deepEqual(wantedMarkets(named('Detroit Lions', 'Chicago Bears', 80), LINES), ODDS_MARKETS);
});

test('a game with no cards is never due; one with cards asks only for its markets', () => {
  const p = payloadWith({
    kc: named('Kansas City Chiefs', 'Denver Broncos', 80),
    mia: named('Miami Dolphins', 'Buffalo Bills', 80),
  });
  const due = dueEvents(p, FREE, NOW, LINES);
  assert.deepEqual(due, [
    { id: 'kc', near: true, markets: ['player_receptions', 'player_anytime_td'], full: true },
  ]);
});

test('a market a card adds after the fetch is due alone, and only in the window', () => {
  const fetched = { ...named('Kansas City Chiefs', 'Denver Broncos', 60, 10), markets: ['player_receptions'] };
  const due = dueEvents(payloadWith({ kc: fetched }), FREE, NOW, LINES);
  assert.deepEqual(due, [{ id: 'kc', near: true, markets: ['player_anytime_td'], full: false }]);
  const far = { ...fetched, commence: iso(NOW + 600 * MIN) };
  assert.deepEqual(dueEvents(payloadWith({ kc: far }), FREE, NOW, LINES), []);
  const legacy = { ...fetched, markets: undefined };
  assert.deepEqual(dueEvents(payloadWith({ kc: legacy }), FREE, NOW, LINES), [], 'old payloads asked for everything');
});

test('a top-up merges into the lines held; a full fetch replaces them', () => {
  const held: OddsEvent = {
    ...event(60, 10),
    markets: ['player_receptions', 'player_anytime_td'],
    books: {
      fanduel: {
        player_receptions: { 'Travis Kelce': [5.5, -110, -110] },
        player_anytime_td: { 'Travis Kelce': [null, 150, -200] },
      },
    },
  };
  const fresh: OddsEvent = {
    ...event(60),
    fetched_at: iso(NOW),
    books: { fanduel: { player_anytime_td: { 'Travis Kelce': [null, 140, -190] } },
             draftkings: { player_rush_yds: { 'Isiah Pacheco': [60.5, -115, -105] } } },
  };
  const topUp = applyFetch(held, fresh, {
    id: 'kc', near: true, full: false, markets: ['player_anytime_td', 'player_rush_yds'],
  });
  assert.deepEqual(topUp.books.fanduel, {
    player_receptions: { 'Travis Kelce': [5.5, -110, -110] },
    player_anytime_td: { 'Travis Kelce': [null, 140, -190] },
  });
  assert.ok(topUp.books.draftkings?.player_rush_yds);
  assert.deepEqual(topUp.markets, ['player_receptions', 'player_rush_yds', 'player_anytime_td']);
  assert.equal(topUp.fetched_at, iso(NOW));
  const full = applyFetch(held, fresh, { id: 'kc', near: true, full: true, markets: ['player_anytime_td'] });
  assert.equal(full.books.fanduel?.player_receptions, undefined);
  assert.deepEqual(full.markets, ['player_anytime_td']);
});

test('the credit guard prices each event by its own markets', () => {
  const due: Due[] = [
    { id: 'big', near: true, markets: ODDS_MARKETS, full: true },
    { id: 'small', near: true, markets: ['player_receptions', 'player_anytime_td'], full: true },
    { id: 'mid', near: true, markets: ODDS_MARKETS.slice(0, 4), full: true },
  ];
  const ids = (credits: number) => selectFetches(due, FREE, credits).map((d) => d.id);
  assert.deepEqual(ids(12), ['big', 'small'], '7 + 2 fit, then 4 more would not');
  assert.deepEqual(ids(13), ['big', 'small', 'mid']);
  assert.deepEqual(ids(5), ['small'], 'a cheaper game still goes when a dearer one cannot');
  assert.deepEqual(ids(1), []);
});

// --------------------------------------------------------------------------
// Line movement

function quoted(kickoffInMin: number, fetchedMinAgo: number, books: OddsEvent['books']): OddsEvent {
  return { ...event(kickoffInMin, fetchedMinAgo), markets: ['player_reception_yds'], books };
}

const KELCE = (q: [number | null, number | null, number | null]) => ({
  fanduel: { player_reception_yds: { 'Travis Kelce': q } },
});
const FULL: Due = { id: 'kc', near: true, full: true, markets: ['player_reception_yds'] };

test('a quote that moves keeps its opener; one that does not stores nothing', () => {
  const first = quoted(60, 600, KELCE([54.5, -115, -105]));
  const same = applyFetch(first, { ...event(60), fetched_at: iso(NOW), books: KELCE([54.5, -115, -105]) }, FULL);
  assert.equal(same.open, undefined, 'one price, no movement, no extra payload');
  const moved = applyFetch(first, { ...event(60), fetched_at: iso(NOW), books: KELCE([57.5, -110, -110]) }, FULL);
  assert.deepEqual(moved.open, KELCE([54.5, -115, -105]));
  assert.deepEqual(moved.books, KELCE([57.5, -110, -110]), 'a full fetch still replaces the lines');
  const again = applyFetch(moved, { ...event(60), fetched_at: iso(NOW), books: KELCE([58.5, -110, -110]) }, FULL);
  assert.deepEqual(again.open, KELCE([54.5, -115, -105]), 'the opener is the first price, not the last');
});

test('a top-up only records openers for the markets it fetched', () => {
  const held = quoted(60, 600, {
    fanduel: {
      player_reception_yds: { 'Travis Kelce': [54.5, -115, -105] },
      player_receptions: { 'Travis Kelce': [5.5, -110, -110] },
    },
  });
  const fresh = { ...event(60), fetched_at: iso(NOW), books: { fanduel: { player_receptions: { 'Travis Kelce': [6.5, -105, -115] as [number, number, number] } } } };
  const out = applyFetch(held, fresh, { id: 'kc', near: true, full: false, markets: ['player_receptions'] });
  assert.deepEqual(out.open, { fanduel: { player_receptions: { 'Travis Kelce': [5.5, -110, -110] } } });
});

test('openers survive a re-list', () => {
  const held = { ...quoted(60, 10, KELCE([57.5, -110, -110])), open: KELCE([54.5, -115, -105]) };
  const merged = mergeListing(
    payloadWith({ kc: held }),
    [{ id: 'kc', commence_time: held.commence, home_team: held.home, away_team: held.away }],
    NOW,
  );
  assert.deepEqual(merged.kc!.open, KELCE([54.5, -115, -105]));
});

test('the opening fetch is off by default and once per game when on', () => {
  const p = payloadWith({ tomorrow: event(20 * 60), later: event(30 * 60) });
  assert.deepEqual(dueEvents(p, FREE, NOW), [], 'free tier: no early fetch');
  const early = { ...FREE, openLeadHours: 24 };
  assert.equal(FREE.openLeadHours, 0);
  assert.deepEqual(dueEvents(p, early, NOW).map((d) => [d.id, d.near]), [['tomorrow', false]]);
  const fetched = payloadWith({ tomorrow: event(20 * 60, 30) });
  assert.deepEqual(dueEvents(fetched, early, NOW), [], 'already opened');
  const window = payloadWith({ soon: event(60, 20 * 60) });
  assert.deepEqual(dueEvents(window, early, NOW).map((d) => d.id), ['soon'], 'the near fetch still follows');
  const reserve = { ...early, creditReserve: 100 };
  assert.deepEqual(selectFetches(dueEvents(p, reserve, NOW), reserve, 50), [], 'the reserve holds it back');
});

// --------------------------------------------------------------------------
// The tick, end to end, against fakes

function fakeKV(initial?: OddsPayload) {
  const store = new Map<string, string>();
  if (initial) store.set(ODDS_KEY, JSON.stringify(initial));
  let puts = 0;
  const kv = {
    async get(key: string, type?: string) {
      const value = store.get(key) ?? null;
      return value !== null && type === 'json' ? JSON.parse(value) : value;
    },
    async put(key: string, value: string) {
      puts += 1;
      store.set(key, value);
    },
  };
  return {
    kv: kv as unknown as KVNamespace,
    read: () => JSON.parse(store.get(ODDS_KEY)!) as OddsPayload,
    closed: () => (store.has(CLOSED_KEY) ? (JSON.parse(store.get(CLOSED_KEY)!) as ClosedPayload) : null),
    puts: () => puts,
  };
}

function fakeApi(handler: (url: URL) => { status?: number; body: unknown; remaining?: number }) {
  const calls: URL[] = [];
  globalThis.fetch = (async (input: string) => {
    const url = new URL(input);
    calls.push(url);
    const { status = 200, body, remaining = 400 } = handler(url);
    return new Response(JSON.stringify(body), {
      status,
      headers: { 'x-requests-remaining': String(remaining) },
    });
  }) as typeof fetch;
  return calls;
}

const listing = [
  { id: 'soon', commence_time: iso(NOW + 60 * MIN), home_team: 'Kansas City Chiefs', away_team: 'Denver Broncos' },
  { id: 'later', commence_time: iso(NOW + 400 * MIN), home_team: 'Buffalo Bills', away_team: 'Miami Dolphins' },
];

test('a tick lists events, fetches only what is due, and writes once', async () => {
  const kv = fakeKV();
  const calls = fakeApi((url) =>
    url.pathname.endsWith('/events')
      ? { body: listing, remaining: 400 }
      : { body: { ...listing[0], bookmakers: [] }, remaining: 393 },
  );
  const env = { MISMATCH_STORE: kv.kv, ODDS_API_KEY: 'k', ODDS_ENABLED: 'true' } as OddsEnv;

  const report = await pollOdds(env, NOW);
  assert.equal(report.listed, true);
  assert.deepEqual(report.fetched, ['soon']);
  assert.equal(kv.puts(), 1);
  assert.equal(kv.read().credits_remaining, 393);

  const oddsCall = calls.find((u) => u.pathname.endsWith('/odds'))!;
  assert.equal(oddsCall.searchParams.get('bookmakers'), 'fanduel,draftkings,espnbet,betmgm');
  assert.equal(oddsCall.searchParams.get('markets'), ODDS_MARKETS.join(','));
  assert.equal(oddsCall.searchParams.get('oddsFormat'), 'american');

  // Five minutes later: nothing is due, the listing is fresh, so no write.
  const again = await pollOdds(env, NOW + 5 * MIN);
  assert.deepEqual(again.fetched, []);
  assert.equal(again.wrote, false);
  assert.equal(kv.puts(), 1);
});

test('a tick asks only for the markets lines.json lists, and skips games without cards', async () => {
  const kv = fakeKV();
  await kv.kv.put(LINES_KEY, JSON.stringify({
    games: [
      { id: 'g1', home: 'KC', away: 'DEN', kickoff: iso(NOW + 60 * MIN), markets: ['player_rush_yds', 'player_anytime_td'] },
      { id: 'g2', home: 'MIA', away: 'BUF', kickoff: iso(NOW + 70 * MIN), markets: [] },
    ],
  }));
  const soonish = [
    listing[0]!,
    { id: 'empty', commence_time: iso(NOW + 70 * MIN), home_team: 'Miami Dolphins', away_team: 'Buffalo Bills' },
  ];
  const calls = fakeApi((url) =>
    url.pathname.endsWith('/events')
      ? { body: soonish, remaining: 400 }
      : { body: { ...listing[0], bookmakers: [] }, remaining: 398 },
  );
  const env = { MISMATCH_STORE: kv.kv, ODDS_API_KEY: 'k', ODDS_ENABLED: 'true' } as OddsEnv;
  const report = await pollOdds(env, NOW);
  assert.deepEqual(report.fetched, ['soon']);
  const oddsCalls = calls.filter((u) => u.pathname.endsWith('/odds'));
  assert.equal(oddsCalls.length, 1);
  assert.equal(oddsCalls[0]!.searchParams.get('markets'), 'player_rush_yds,player_anytime_td');
  assert.deepEqual(kv.read().events.soon!.markets, ['player_rush_yds', 'player_anytime_td']);
});

test('a bad key is recorded once, not written every tick', async () => {
  const kv = fakeKV();
  fakeApi(() => ({ status: 401, body: { message: 'invalid key' } }));
  const env = { MISMATCH_STORE: kv.kv, ODDS_API_KEY: 'bad', ODDS_ENABLED: 'true' } as OddsEnv;

  await pollOdds(env, NOW);
  assert.match(kv.read().last_error ?? '', /HTTP 401/);
  assert.doesNotMatch(kv.read().last_error ?? '', /apiKey|bad/, 'the key never lands in state');
  await pollOdds(env, NOW + 5 * MIN);
  assert.equal(kv.puts(), 1);
});

test('off, or without a key, it spends nothing', async () => {
  const calls = fakeApi(() => ({ body: [] }));
  const kv = fakeKV();
  const off = await pollOdds({ MISMATCH_STORE: kv.kv, ODDS_API_KEY: 'k' } as OddsEnv, NOW);
  const keyless = await pollOdds({ MISMATCH_STORE: kv.kv, ODDS_ENABLED: 'true' } as OddsEnv, NOW);
  assert.ok(off.skipped && keyless.skipped);
  assert.equal(calls.length, 0);
});

test('kicked-off games with lines are kept as closing lines; old ones expire', () => {
  const closed = emptyClosed();
  const fetched = { ...event(-10, 80), books: { fanduel: { player_rush_yds: { 'A B': [59.5, -110, -110] } } } } as OddsEvent;
  assert.equal(closeEvents(closed, { g1: fetched, g2: event(-10) }, NOW), true);
  assert.deepEqual(Object.keys(closed.events), ['g1'], 'a game never fetched has nothing to keep');
  assert.equal(closeEvents(closed, { g1: fetched }, NOW), false, 'already held: no rewrite');
  const later = NOW + (CLOSED_KEEP_DAYS * 24 * 60 + 1) * MIN;
  assert.equal(closeEvents(closed, {}, later), true);
  assert.deepEqual(closed.events, {});
});

test('a tick moves a fetched game to the closed key at kickoff', async () => {
  const held = payloadWith({ done: { ...event(-5, 85), books: { fanduel: {} } }, soon: event(200) });
  held.events_listed_at = iso(NOW);
  const kv = fakeKV(held);
  fakeApi(() => ({ body: [] }));
  const env = { MISMATCH_STORE: kv.kv, ODDS_API_KEY: 'k', ODDS_ENABLED: 'true' } as OddsEnv;
  const report = await pollOdds(env, NOW);
  assert.deepEqual(report.closed, ['done']);
  assert.deepEqual(Object.keys(kv.closed()!.events), ['done']);
  assert.deepEqual(Object.keys(kv.read().events), ['soon'], 'odds.json drops it as before');
  assert.equal(kv.puts(), 2);
  // Nothing new kicks off on the next tick: no read or write of the closed key.
  await pollOdds(env, NOW + 5 * MIN);
  assert.equal(kv.puts(), 2);
});

// --------------------------------------------------------------------------

async function main(): Promise<void> {
  let failures = 0;
  for (const [name, run] of tests) {
    try {
      await run();
      console.log(`  ok   ${name}`);
    } catch (error) {
      failures += 1;
      console.error(`  FAIL ${name}\n       ${error instanceof Error ? error.message : error}`);
    }
  }
  console.log(`\n${tests.length - failures}/${tests.length} passed`);
  process.exit(failures ? 1 : 0);
}

void main();
