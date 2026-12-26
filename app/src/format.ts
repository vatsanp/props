/**
 * Display formatting. Pure text, no React, so it can be unit tested.
 */

/** Every per-game figure reads to one decimal, so a column of them lines up. */
export function trim(value: number): string {
  return value.toFixed(1);
}

/** The score is stored 0-1 and shown out of 100. */
export function scoreOutOf100(score: number): number {
  return Math.round(score * 100);
}

export function ordinal(n: number): string {
  if (n % 100 >= 10 && n % 100 <= 20) return 'th';
  return { 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] ?? 'th';
}

/**
 * Sharing a line with the matchup leaves roughly sixteen characters for the
 * name on a narrow phone, and a fifth of the league is longer than that. The
 * first name becomes an initial before the surname is allowed to truncate,
 * because the surname is the part that identifies him.
 */
export function shortName(name: string): string {
  if (name.length <= 16) return name;
  const [first, ...rest] = name.split(' ');
  if (rest.length === 0 || !first) return name;
  return `${first[0]}. ${rest.join(' ')}`;
}

/**
 * Kickoffs arrive in UTC, where every night game has already rolled over to
 * the next day. Games are grouped by the local calendar day instead, the same
 * clock their kickoff times are shown in.
 */
export function localDayKey(iso: string): string {
  const date = new Date(iso);
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
}

/** A `localDayKey` as a heading: "Thursday, Sep 24". */
export function formatGameDay(key: string): string {
  const [year, month, day] = key.split('-').map(Number);
  return new Date(year, month - 1, day).toLocaleDateString(undefined, {
    weekday: 'long',
    month: 'short',
    day: 'numeric',
  });
}

/** "Thu 8:15 PM", in local time. */
export function formatKickoff(iso: string | null): string {
  if (!iso) return 'TBD';
  return new Date(iso).toLocaleString(undefined, {
    weekday: 'short',
    hour: 'numeric',
    minute: '2-digit',
  });
}

/** "A", "A and B", "A, B and C". */
export function listNames(names: string[]): string {
  if (names.length <= 1) return names[0] ?? '';
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

/**
 * Where a player's numbers come from when a teammate is out (see the pipeline's
 * usage.py): the games since he went down, or an estimate.
 */
export function basisSummary(basis: {
  kind: string;
  without: string[];
  since_week: number | null;
  games: number;
}): string {
  const who = `${listNames(basis.without)} ${basis.without.length > 1 ? 'are' : 'is'} out`;
  const games = `${basis.games} game${basis.games === 1 ? '' : 's'}`;
  if (basis.kind === 'without') {
    return `${who}: these are his ${games} since week ${basis.since_week}.`;
  }
  const from = basis.since_week
    ? `his ${games} since week ${basis.since_week}`
    : 'his season';
  return `${who}: estimated from ${from}, scaled up for the work left behind.`;
}

/**
 * One game propping up his average (the pipeline's `outlier`). Shown, not used:
 * capping such games did not make projections better in the backtest.
 */
export function outlierNote(
  outlier: { value: number; average: number; without: number },
  unit: string,
): string {
  const value = Number.isInteger(outlier.value) ? String(outlier.value) : outlier.value.toFixed(1);
  return `One big game: ${value} ${unit} in a single game lifts his average from ${trim(outlier.without)} to ${trim(outlier.average)}. His hit rate counts it as one game.`;
}

export interface LineupChange {
  role: 'qb' | 'teammate';
  name: string;
  games: number;
  weight: number;
  now?: 'in' | 'out';
  others?: string[];
}

/** "3 games with Wentz at QB count 75%"; mirrors the pipeline's lineup_phrase. */
export function lineupPhrase(change: LineupChange): string {
  const games = `${change.games} game${change.games === 1 ? '' : 's'}`;
  const weight = `count ${Math.round(change.weight * 100)}%`;
  if (change.role === 'qb') return `${games} with ${listNames((change.others ?? []).slice(0, 2))} at QB ${weight}`;
  return `${games} ${change.now === 'in' ? 'without' : 'with'} ${change.name} ${weight}`;
}

/** Why his games were weighted, for the prop screen's notes. */
export function lineupNote(lineup: { factor: number; changes: LineupChange[] }): string {
  const direction = lineup.factor > 1 ? 'up' : 'down';
  const pct = Math.round(Math.abs(lineup.factor - 1) * 100);
  return `Lineup: ${lineup.changes.map(lineupPhrase).join('; ')}, to match this week's. That moves his base ${direction} ${pct}%.`;
}

export interface ProjectionStep {
  label: string;
  value: string;
}

/** A step's factor, or nothing when it is too close to 1 to matter. */
function factorStep(label: string, factor: number): ProjectionStep[] {
  return Math.abs(factor - 1) >= 0.005 ? [{ label, value: `× ${factor.toFixed(2)}` }] : [];
}

/**
 * How a card's projection was built, step by step: his average, what it was
 * leaned toward (targets and air yards, recent carries, or expected
 * touchdowns), the matchup stretch and Vegas's game script. See the
 * pipeline's props.py.
 */
export function projectionSteps(card: {
  projection?: number | null;
  projection_base?: number;
  projection_basis?: 'average' | 'opportunity' | 'recent' | 'expected_tds';
  matchup_factor?: number;
  game_script?: { implied: number; usual: number; factor: number };
  snap_factor?: number;
  weather?: { wind_mph: number; factor: number };
  regression?: {
    factor: number;
    games: number;
    typical?: number;
    prior?: { per_game: number; season: number | null };
  };
  qb_change?: { starter: string; factor: number };
  status_factor?: number;
  lineup?: { factor: number };
  defense: { team: string };
  player: {
    status?: string;
    per_game: number;
    unit: string;
    expected_per_game?: number;
    recent_carries?: number;
    season_carries?: number;
    expected_tds?: number;
    snap_share?: { season: number; recent: number };
  };
}): ProjectionStep[] {
  const { player } = card;
  if (card.projection == null) return [];
  const unit = player.unit;
  // Touchdowns a game are fractions: one decimal would read 0.62 as 0.6.
  const fig = (value: number) => (unit === 'TD' ? value.toFixed(2) : trim(value));
  const steps: ProjectionStep[] = [{ label: 'His average', value: `${fig(player.per_game)} ${unit}` }];
  const base = card.projection_base ?? player.per_game;
  if (card.projection_basis === 'opportunity' && player.expected_per_game !== undefined) {
    steps.push({
      label: 'His targets and air yards are worth',
      value: `${trim(player.expected_per_game)} ${unit}`,
    });
    steps.push({ label: 'Halfway between', value: `${trim(base)} ${unit}` });
  } else if (card.projection_basis === 'recent' && player.recent_carries !== undefined) {
    steps.push({
      label: `Recent carries (season ${trim(player.season_carries ?? 0)})`,
      value: trim(player.recent_carries),
    });
    if (unit !== 'att') steps.push({ label: 'At his yards per carry', value: `${trim(base)} ${unit}` });
  } else if (card.projection_basis === 'expected_tds' && player.expected_tds !== undefined) {
    steps.push({ label: 'Where his touches happen, worth', value: `${fig(player.expected_tds)} ${unit}` });
    steps.push({ label: 'Leaning toward that', value: `${fig(base)} ${unit}` });
  }
  if (card.lineup) {
    steps.push(...factorStep("Games like this week's lineup", card.lineup.factor));
  }
  if (card.regression) {
    const { typical, prior, games } = card.regression;
    const his = prior ? `his ${prior.season ?? 'last season'} ${fig(prior.per_game)}` : null;
    const label =
      his && typical !== undefined
        ? `Toward ${his} and the typical ${fig(typical)} ${unit}`
        : his
          ? `Toward ${his} ${unit}`
          : typical !== undefined
            ? `Toward the typical ${fig(typical)} ${unit} (${games} games of his)`
            : 'Averages like his run high the next week';
    steps.push(...factorStep(label, card.regression.factor));
  }
  if (card.matchup_factor !== undefined) {
    steps.push(...factorStep(`Matchup vs ${card.defense.team}`, card.matchup_factor));
    const script = card.game_script;
    if (script) {
      steps.push(
        ...factorStep(
          `Vegas: ${script.implied.toFixed(1)} points vs usual ${script.usual.toFixed(1)}`,
          script.factor,
        ),
      );
    }
    const share = player.snap_share;
    if (card.snap_factor !== undefined && share) {
      steps.push(
        ...factorStep(
          `Snap share lately ${Math.round(share.recent * 100)}% (season ${Math.round(share.season * 100)}%)`,
          card.snap_factor,
        ),
      );
    }
    if (card.weather) {
      steps.push(...factorStep(`Wind ${Math.round(card.weather.wind_mph)} mph`, card.weather.factor));
    }
    if (card.qb_change) {
      steps.push(...factorStep(`Backup QB ${card.qb_change.starter} starting`, card.qb_change.factor));
    }
    if (card.status_factor !== undefined) {
      steps.push(...factorStep(`Listed ${(player.status ?? 'questionable').toLowerCase()}`, card.status_factor));
    }
  } else if (base > 0) {
    // Older payloads: one combined matchup factor.
    steps.push(...factorStep(`Matchup vs ${card.defense.team}`, card.projection / base));
  }
  steps.push({ label: 'Projection', value: `${fig(card.projection)} ${unit}` });
  return steps;
}


/** American odds as printed: "+150", "−110" (a true minus sign). */
export function formatPrice(price: number): string {
  return price > 0 ? `+${Math.round(price)}` : `−${Math.abs(Math.round(price))}`;
}

/** A team's line: "−6.5", "+2.5", "PK". */
export function formatLine(line: number): string {
  if (line === 0) return 'PK';
  return line > 0 ? `+${trimHalf(line)}` : `−${trimHalf(-line)}`;
}

/** Profit on a $100 stake at an American price: −300 → 33, +250 → 250. */
export function profitPer100(price: number): number {
  return Math.round(price > 0 ? price : 10000 / -price);
}

/** "71%". */
export function formatChance(p: number): string {
  return `${Math.round(p * 100)}%`;
}

/** 7 → "7", 6.5 → "6.5", 28.25 → "28.25": lines keep their halves and quarters. */
function trimHalf(value: number): string {
  return String(Math.round(value * 100) / 100);
}
