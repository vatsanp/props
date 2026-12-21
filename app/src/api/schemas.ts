import { z } from 'zod';

/**
 * The payloads are validated at the boundary so bad data throws a typed error
 * somewhere we can show a message, rather than rendering a white screen three
 * components deep.
 */

const nullableNumber = z.number().nullable();

/**
 * Set when a teammate who carried real weight is out and this player's usage
 * was rebuilt: from the games since (`without`) or by estimate (`estimated`).
 * Optional so payloads from before it parse.
 */
const usageBasisSchema = z.object({
  kind: z.string(),
  without: z.array(z.string()),
  since_week: nullableNumber,
  games: z.number(),
});

export const manifestSchema = z.object({
  schema_version: z.number(),
  generated_at: z.string(),
  season: z.number(),
  current_week: z.number().nullable(),
  season_type: z.string(),
  in_season: z.boolean(),
  next_kickoff: z.string().nullable(),
  files: z.record(
    z.string(),
    z.object({ hash: z.string(), bytes: z.number(), changed: z.boolean().optional() }),
  ),
  sources: z.record(
    z.string(),
    z.object({ ok: z.boolean(), fetched_at: z.string(), error: z.string().optional() }).loose(),
  ),
});

export const teamStatSchema = z.object({
  rank: z.number(),
  tied: z.boolean(),
  pct: z.number(),
  season: nullableNumber,
  last3: nullableNumber,
  last1: nullableNumber,
  home: nullableNumber,
  away: nullableNumber,
  prev_season: nullableNumber,
  prev_rank: z.number().nullable().optional(),
});

export const statsSchema = z.object({
  season: z.number(),
  prev_season: z.number(),
  generated_at: z.string(),
  stats: z.array(
    z.object({
      id: z.string(),
      label: z.string(),
      short: z.string(),
      unit: z.string(),
      phrase: z.string(),
      mirror: z.string(),
      higher_is_better: z.boolean(),
      max_rank: z.number(),
      teams: z.record(z.string(), teamStatSchema),
    }),
  ),
});

export const gameSchema = z.object({
  id: z.string(),
  espn_id: z.string().nullable(),
  type: z.string(),
  week: z.number(),
  kickoff: z.string().nullable(),
  away: z.string(),
  home: z.string(),
  away_score: z.number().nullable(),
  home_score: z.number().nullable(),
  status: z.string(),
  neutral: z.boolean(),
  div_game: z.boolean(),
  spread: nullableNumber,
  total: nullableNumber,
  venue: z.string().nullable(),
  stadium_id: z.string().nullish(),
  /** This week's games: the kickoff forecast outdoors, just the roof indoors. */
  weather: z
    .object({
      roof: z.string(),
      wind_mph: z.number().optional(),
      gust_mph: nullableNumber.optional(),
      temp_f: nullableNumber.optional(),
      precip_in: nullableNumber.optional(),
    })
    .optional(),
});

export const scheduleSchema = z.object({
  season: z.number(),
  current_week: z.number().nullable(),
  games: z.array(gameSchema),
  byes: z.record(z.string(), z.array(z.string())),
});

export const recordsSchema = z.object({
  season: z.number(),
  teams: z.record(
    z.string(),
    z.object({
      w: z.number(),
      l: z.number(),
      t: z.number(),
      games: z.number(),
      pf: z.number(),
      pa: z.number(),
      streak: z.string(),
      home: z.string(),
      away: z.string(),
      div: z.string(),
      conf: z.string(),
      last5: z.string(),
    }),
  ),
});

export const h2hSummarySchema = z.object({
  since: z.number(),
  include_relocations: z.boolean(),
  pairs: z.record(
    z.string(),
    z.object({
      teams: z.array(z.string()),
      games: z.number(),
      wins: z.record(z.string(), z.number()),
      ties: z.number(),
      streak: z.string().nullable(),
    }),
  ),
});

const splitSchema = z.object({ w: z.number(), l: z.number(), t: z.number() });

export const h2hTeamSchema = z.object({
  team: z.string(),
  since: z.number(),
  opponents: z.record(
    z.string(),
    z.object({
      games: z.number(),
      wins: z.number(),
      losses: z.number(),
      ties: z.number(),
      streak: z.string().nullable(),
      splits: z.record(z.string(), splitSchema),
      eras: z.array(
        z.object({
          codes: z.array(z.string()),
          wins: z.record(z.string(), z.number()),
          ties: z.number(),
          games: z.number(),
        }),
      ),
      recent: z.array(
        z.object({
          date: z.string(),
          season: z.number(),
          week: z.number(),
          type: z.string(),
          home: z.string(),
          away: z.string(),
          home_score: z.number(),
          away_score: z.number(),
          winner: z.string().nullable(),
          neutral: z.boolean(),
        }),
      ),
    }),
  ),
});

export const lineModelSchema = z.object({
  ev_scale: z.number(),
  fair_ceiling: z.number(),
  model_weight: z.number(),
  hit_prior_games: z.number(),
  yards_cv: z.record(z.string(), z.number()),
  // Added with the 2025-fitted model; absent in older payloads.
  spread_prior_games: z.number().optional(),
  count_dispersion: z.record(z.string(), z.number()).optional(),
});

export const recommendationSchema = z.object({
  id: z.string(),
  game_id: z.string(),
  week: z.number(),
  kickoff: z.string().nullable(),
  market: z.string(),
  market_label: z.string(),
  metric: z.string(),
  position: z.string(),
  player: z.object({
    id: z.string().nullable(),
    name: z.string(),
    team: z.string(),
    position: z.string(),
    role: z.string(),
    depth: z.number(),
    status: z.string(),
    games: z.number(),
    share: z.number(),
    share_of: z.string(),
    per_game: z.number(),
    unit: z.string(),
    /** Plus this market's season figures, to show season -> now. */
    basis: usageBasisSchema
      .extend({ season_per_game: z.number(), season_share: z.number() })
      .optional(),
    /** Receiving yards: what his targets and air yards are usually worth. */
    expected_per_game: z.number().optional(),
    /** Backs' carries and rushing yards: carries weighted toward recent games. */
    recent_carries: z.number().optional(),
    season_carries: z.number().optional(),
    /** Anytime TD: touchdowns a game his carries and targets were worth. */
    expected_tds: z.number().optional(),
    /** Share of his team's offensive snaps: season, and weighted to recent games. */
    snap_share: z.object({ season: z.number(), recent: z.number(), games: z.number() }).optional(),
  }),
  defense: z.object({
    team: z.string(),
    allowed_per_game: z.number(),
    softness_rank: z.number(),
    games: z.number(),
    blend_weight: z.number(),
    current: nullableNumber,
    prior: nullableNumber,
  }),
  /** Per-game average stretched by the matchup; what a line is judged against. */
  projection: nullableNumber.optional(),
  /** His per-game number before the matchup stretch, and what it came from. */
  projection_base: z.number().optional(),
  projection_basis: z.enum(['average', 'opportunity', 'recent', 'expected_tds']).optional(),
  /** The defense's stretch, at this market's strength. */
  matchup_factor: z.number().optional(),
  /** Vegas's implied total for his team against its usual, where it applies. */
  game_script: z.object({ implied: z.number(), usual: z.number(), factor: z.number() }).optional(),
  /** Recent snap share over season, where the projection uses it. */
  snap_factor: z.number().optional(),
  // A fresh backup at quarterback, and his toll on this market (1 = none).
  qb_change: z.object({ starter: z.string(), usual: z.string(), factor: z.number() }).optional(),
  // Listed questionable, and its toll on this market (pipeline STATUS_FACTOR).
  status_factor: z.number().optional(),
  // Pulled toward the market's typical base (pipeline REGRESSION).
  regression: z
    .object({
      factor: z.number(),
      games: z.number(),
      typical: z.number().optional(),
      // His own last season, where it is part of the prior.
      prior: z
        .object({ per_game: z.number(), games: z.number(), season: z.number().nullable() })
        .optional(),
    })
    .optional(),
  /** His games weighted toward this week's lineup (pipeline usage.py `lineup`). */
  lineup: z
    .object({
      factor: z.number(),
      effective_games: z.number(),
      changes: z.array(
        z.object({
          role: z.enum(['qb', 'teammate']),
          name: z.string(),
          games: z.number(),
          weight: z.number(),
          now: z.enum(['in', 'out']).optional(),
          others: z.array(z.string()).optional(),
        }),
      ),
    })
    .optional(),
  /** One game propping up his average (`log[index]`); shown, not used. */
  outlier: z
    .object({ value: z.number(), index: z.number(), average: z.number(), without: z.number() })
    .optional(),
  /** The kickoff forecast at an outdoor stadium, and its toll on this market. */
  weather: z.object({ wind_mph: z.number(), temp_f: nullableNumber, factor: z.number() }).optional(),
  /** This market's value in each game `per_game` was averaged from. */
  log: z.array(z.number()).optional(),
  /** Anytime-TD markets only: P(at least one TD). */
  td_prob: nullableNumber.optional(),
  score: z.number(),
  components: z.record(z.string(), z.number()),
  rationale: z.string(),
});

/**
 * One carded player's games this season (pipeline transform/gamelog.py).
 * `stats` lines up with `columns`; a game he missed has `played: false` and
 * no stats.
 */
export const gameLogGameSchema = z.object({
  week: z.number(),
  team: z.string(),
  opponent: z.string().nullable(),
  home: z.boolean().nullable(),
  result: z.string().nullable(),
  snap_pct: z.number().nullable().optional(),
  stats: z.array(z.number()).optional(),
  played: z.boolean().optional(),
});
export const gameLogSchema = z.object({
  name: z.string(),
  team: z.string(),
  position: z.string(),
  columns: z.array(z.string()),
  games: z.array(gameLogGameSchema),
});

export const propsSchema = z.object({
  week: z.number().nullable(),
  max_softness_rank: z.number(),
  weights: z.record(z.string(), z.number()),
  // Applied on-device once a sportsbook line is known (src/domain/score.ts).
  // Optional so a payload from before odds existed still parses.
  line_weight: z.number().nullish(),
  value_scale: z.number().nullish(),
  /** How a line becomes a score (src/domain/chance.ts, score.ts). */
  line_model: lineModelSchema.nullish(),
  note: z.string(),
  recommendations: z.array(recommendationSchema),
  /** Player id -> his game log. Optional: payloads before game logs have none. */
  game_logs: z.record(z.string(), gameLogSchema).optional(),
});

/**
 * The track record (pipeline/props/results.py): each card as it stood at
 * kickoff, every book's quote then, and what he actually did. The scoring
 * parameters are frozen per week, beside the cards.
 */
export const resultsSchema = z.object({
  season: z.number(),
  weeks: z.record(
    z.string(),
    z.object({
      weights: z.record(z.string(), z.number()).nullish(),
      line_weight: z.number().nullish(),
      line_model: lineModelSchema.nullish(),
      cards: z.record(
        z.string(),
        z.object({
          card: recommendationSchema.omit({ rationale: true }),
          quotes: z.record(z.string(), z.tuple([nullableNumber, nullableNumber, nullableNumber])),
          quotes_at: z.string().nullish(),
          /** The last quotes before kickoff (the Worker's closed lines). */
          close_quotes: z
            .record(z.string(), z.tuple([nullableNumber, nullableNumber, nullableNumber]))
            .optional(),
          close_at: z.string().nullish(),
          /** Each book's opening quote, for the books whose quote had moved. */
          open_quotes: z
            .record(z.string(), z.tuple([nullableNumber, nullableNumber, nullableNumber]))
            .optional(),
          snapshot_at: z.string(),
          result: z.object({
            status: z.enum(['pending', 'final', 'void']),
            actual: nullableNumber,
          }),
        }),
      ),
    }),
  ),
});

/**
 * Sportsbook lines, polled by the Worker (worker/src/odds.ts) -- not part of
 * the pipeline or the manifest. A quote is [line, over, under] in American
 * odds; anytime-TD quotes are [null, yes, no].
 */
const quoteSchema = z.tuple([nullableNumber, nullableNumber, nullableNumber]);

export const oddsSchema = z.object({
  schema_version: z.literal(1),
  updated_at: z.string().nullable(),
  events_listed_at: z.string().nullable(),
  credits_remaining: nullableNumber,
  last_error: z.string().nullable(),
  books: z.array(z.string()),
  events: z.record(
    z.string(),
    z.object({
      home: z.string(),
      away: z.string(),
      commence: z.string(),
      fetched_at: z.string().nullable(),
      /** The markets requested so far (the Worker fetches only those with cards). */
      markets: z.array(z.string()).optional(),
      // book -> Odds API market -> player (as the book spells it) -> quote
      books: z.record(z.string(), z.record(z.string(), z.record(z.string(), quoteSchema))),
      /** Same shape: each quote as it was before it first moved. */
      open: z.record(z.string(), z.record(z.string(), z.record(z.string(), quoteSchema))).optional(),
    }),
  ),
});

/** What a defense allows per game to one position, for one metric. */
export const dvpCellSchema = z.object({
  allowed_per_game: z.number(),
  current: nullableNumber,
  prior: nullableNumber,
  games: z.number(),
  blend_weight: z.number(),
  softness_rank: z.number(),
  softness_pct: z.number(),
});

export const dvpSchema = z.object({
  season: z.number().nullable(),
  prior_season: z.number().nullable(),
  blend_prior_games: z.number(),
  note: z.string(),
  defenses: z.record(
    z.string(),
    z.record(z.string(), z.record(z.string(), dvpCellSchema)),
  ),
});

export const usageSchema = z.object({
  season: z.number().nullable(),
  week: z.number().nullable(),
  /** Per position: receiving yards per target and per air yard, this season. */
  expected_yards: z
    .record(z.string(), z.object({ targets: z.number(), air_yards: z.number(), rows: z.number() }))
    .optional(),
  teams: z.record(
    z.string(),
    z.record(
      z.string(),
      z.array(
        z.object({
          id: z.string().nullable(),
          name: z.string(),
          team: z.string(),
          position: z.string(),
          games: z.number(),
          shares: z.record(z.string(), z.number()),
          per_game: z.record(z.string(), z.number()),
          status: z.string(),
          depth: z.record(z.string(), z.number()),
          roles: z.record(z.string(), z.string()),
          basis: usageBasisSchema.optional(),
          season_shares: z.record(z.string(), z.number()).optional(),
          season_per_game: z.record(z.string(), z.number()).optional(),
          expected_per_game: z.record(z.string(), z.number()).optional(),
          recent_per_game: z.record(z.string(), z.number()).optional(),
        }),
      ),
    ),
  ),
});

export type Manifest = z.infer<typeof manifestSchema>;
export type GameLog = z.infer<typeof gameLogSchema>;
export type GameLogGame = z.infer<typeof gameLogGameSchema>;
export type Dvp = z.infer<typeof dvpSchema>;
export type DvpCell = z.infer<typeof dvpCellSchema>;
export type Usage = z.infer<typeof usageSchema>;
export type UsagePlayer = Usage['teams'][string][string][number];
export type UsageBasis = z.infer<typeof usageBasisSchema>;
export type Stats = z.infer<typeof statsSchema>;
export type Game = z.infer<typeof gameSchema>;
export type Schedule = z.infer<typeof scheduleSchema>;
export type Records = z.infer<typeof recordsSchema>;
export type H2HSummary = z.infer<typeof h2hSummarySchema>;
export type H2HTeam = z.infer<typeof h2hTeamSchema>;
export type PropsPayload = z.infer<typeof propsSchema>;
export type LineModel = z.infer<typeof lineModelSchema>;
export type Results = z.infer<typeof resultsSchema>;
export type ResultsWeek = Results['weeks'][string];
export type ResultsEntry = ResultsWeek['cards'][string];
export type Odds = z.infer<typeof oddsSchema>;
export type OddsEvent = Odds['events'][string];
export type Quote = z.infer<typeof quoteSchema>;
export type Recommendation = z.infer<typeof recommendationSchema>;
export type TeamStat = z.infer<typeof teamStatSchema>;
