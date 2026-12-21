import { Pressable, ScrollView, Text, View } from 'react-native';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';

import { useDvp, useProps, useSchedule, useUsage } from '../../src/api/queries';
import type { Recommendation, UsagePlayer } from '../../src/api/schemas';
import { Card, Chip, Empty, Loading, SectionTitle } from '../../src/components/common';
import { basisSummary, lineupNote, ordinal, outlierNote, projectionSteps, scoreOutOf100, trim } from '../../src/format';
import { MARKETS } from '../../src/domain/markets';
import { ago, bookName, formatAmerican, type Lines } from '../../src/domain/odds';
import type { LiveScore } from '../../src/domain/score';
import { team as lookupTeam } from '../../src/domain/teams';
import { rankTone, useTheme } from '../../src/theme';
import { useLiveCards } from '../../src/useLines';

/**
 * The case for one recommendation: what the defense gives up across every
 * metric for the position, what this player actually does, and how the three
 * score components combined. A pick you cannot interrogate is a pick you
 * should not act on.
 */
export default function PropDetailScreen() {
  const theme = useTheme();
  const { id } = useLocalSearchParams<{ id: string }>();
  const picks = useProps();
  const { cards } = useLiveCards(picks.data);

  const entry = cards.find((c) => c.card.id === decodeURIComponent(String(id)));

  if (!entry) {
    return picks.isLoading ? (
      <Loading what="this prop" />
    ) : (
      <Empty
        title="This prop is no longer listed"
        detail="The data refreshed and this matchup dropped off. Go back for the current list."
      />
    );
  }

  const { card, lines, live } = entry;
  return (
    <>
      <Stack.Screen options={{ title: card.player.name }} />
      <ScrollView
        style={{ flex: 1, backgroundColor: theme.bg }}
        contentContainerStyle={{ paddingBottom: 40 }}
      >
        <Headline card={card} />
        {lines ? <TheLines card={card} lines={lines} /> : null}
        {picks.data?.game_logs?.[card.player.id ?? ''] ? (
          <GameLogLink card={card} lines={lines} />
        ) : null}
        <TheMatchup card={card} />
        <HisUsage card={card} />
        <TheScore card={card} live={live} lines={lines} />
        <Caveats card={card} hasLine={Boolean(lines)} />
        <GameLink card={card} />
      </ScrollView>
    </>
  );
}

function Headline({ card }: { card: Recommendation }) {
  const theme = useTheme();
  const { player, defense } = card;
  const worstness = 33 - defense.softness_rank;

  return (
    <Card>
      <Text style={{ color: theme.muted, fontSize: 13 }}>
        {lookupTeam(player.team).name} {player.position} · vs {lookupTeam(defense.team).short}
      </Text>
      <Text style={{ color: theme.text, fontSize: 24, fontWeight: '800', marginTop: 2 }}>
        {player.name}
      </Text>

      <View
        style={{
          flexDirection: 'row',
          alignItems: 'flex-end',
          gap: 8,
          marginTop: 14,
        }}
      >
        <Text style={{ color: theme.accent, fontSize: 38, fontWeight: '800', lineHeight: 42 }}>
          {trim(player.per_game)}
        </Text>
        <Text style={{ color: theme.muted, fontSize: 15, marginBottom: 6 }}>
          {player.unit} per game
        </Text>
      </View>
      <Text style={{ color: theme.text, fontSize: 15, fontWeight: '600' }}>
        {card.market_label} · {player.position}
      </Text>

      <Text style={{ color: theme.muted, fontSize: 14, lineHeight: 20, marginTop: 12 }}>
        {card.rationale}
      </Text>

      <View style={{ flexDirection: 'row', gap: 6, marginTop: 12, flexWrap: 'wrap' }}>
        <Chip
          text={`${lookupTeam(defense.team).short} ${worstness}${ordinal(worstness)} vs ${player.position}`}
          tone={worstness >= 26 ? 'bad' : 'muted'}
        />
        <Chip text={player.role} />
        {player.status !== 'active' ? <Chip text={player.status} tone="warn" /> : null}
      </View>
    </Card>
  );
}

/**
 * Every book's number for this prop, the best one marked, set against what the
 * pipeline projects. Pregame only: the section disappears at kickoff.
 */
function TheLines({ card, lines }: { card: Recommendation; lines: Lines }) {
  const theme = useTheme();

  const verdict = betVerdict(card, lines);

  return (
    <>
      <SectionTitle>The lines</SectionTitle>
      <Card>
        <View style={{ flexDirection: 'row', paddingBottom: 6 }}>
          <Text style={{ flex: 1, color: theme.faint, fontSize: 11, fontWeight: '700' }}>BOOK</Text>
          {lines.isTd ? null : (
            <Text style={{ width: 56, textAlign: 'right', color: theme.faint, fontSize: 11, fontWeight: '700' }}>
              LINE
            </Text>
          )}
          <Text style={{ width: 60, textAlign: 'right', color: theme.faint, fontSize: 11, fontWeight: '700' }}>
            {lines.isTd ? 'YES' : 'OVER'}
          </Text>
          <Text style={{ width: 60, textAlign: 'right', color: theme.faint, fontSize: 11, fontWeight: '700' }}>
            {lines.isTd ? 'NO' : 'UNDER'}
          </Text>
        </View>
        {lines.books.map((b) => {
          const isBest = lines.best?.book === b.book;
          return (
            <View
              key={b.book}
              style={{
                flexDirection: 'row',
                alignItems: 'center',
                paddingVertical: 8,
                borderTopWidth: 1,
                borderTopColor: theme.border,
              }}
            >
              <Text style={{ flex: 1, color: theme.text, fontWeight: isBest ? '700' : '500' }}>
                {bookName(b.book)}
                {isBest ? <Text style={{ color: theme.accent, fontSize: 11 }}>  BEST</Text> : null}
              </Text>
              {lines.isTd ? null : (
                <Text style={{ width: 56, textAlign: 'right', color: theme.text, fontWeight: '700' }}>
                  {b.line === null ? '—' : trim(b.line)}
                </Text>
              )}
              <Text
                style={{
                  width: 60,
                  textAlign: 'right',
                  color: isBest ? theme.accent : theme.text,
                  fontWeight: isBest ? '700' : '500',
                }}
              >
                {formatAmerican(b.over)}
              </Text>
              <Text style={{ width: 60, textAlign: 'right', color: theme.muted }}>
                {formatAmerican(b.under)}
              </Text>
            </View>
          );
        })}
        {lines.move && lines.best ? (
          <Text style={{ color: theme.muted, fontSize: 13, lineHeight: 19, marginTop: 10 }}>
            {moveSummary(lines)}
          </Text>
        ) : null}
        {verdict ? (
          <Text style={{ color: theme.text, fontSize: 13, lineHeight: 19, marginTop: 10 }}>
            {verdict}
          </Text>
        ) : null}
        <Text style={{ color: theme.faint, fontSize: 11, marginTop: 8, lineHeight: 16 }}>
          {lines.best?.ev != null
            ? 'Best = the highest expected value for the ' + (lines.isTd ? 'yes. ' : 'over. ')
            : lines.isTd
              ? 'Best = the longest yes price. '
              : 'Best over = the lowest line, then the best price. '}
          Updated {ago(lines.fetchedAt) ?? 'recently'}; lines move, so confirm in the app before betting.
        </Text>
      </Card>
    </>
  );
}

/** "FanDuel opened 52.5 −110, now 54.5 −115: moved toward the over." */
function moveSummary(lines: Lines): string {
  const move = lines.move!;
  const best = lines.best!;
  const quote = (line: number | null, price: number | null) =>
    lines.isTd ? `yes ${formatAmerican(price)}` : `${line === null ? '—' : trim(line)} ${formatAmerican(price)}`;
  const side = lines.isTd ? (move.toward === 'over' ? 'a touchdown' : 'no touchdown') : `the ${move.toward}`;
  return (
    `${bookName(best.book)} opened ${quote(move.open[0], move.open[1])}, now ${quote(best.line, best.over)}` +
    (move.toward ? `: moved toward ${side}.` : '.')
  );
}

const pct = (p: number) => `${Math.round(p * 100)}%`;
const signedPct = (x: number) => `${x >= 0 ? '+' : '−'}${Math.abs(Math.round(x * 100))}%`;

/**
 * The bet at the best book, in one paragraph: how often he has cleared it, our
 * chance against the book's, and what that is worth at the price.
 */
function betVerdict(card: Recommendation, lines: Lines): string | null {
  const best = lines.best;
  if (!best?.chance || best.pBook === null || best.ev === null) {
    return card.projection != null && lines.consensus !== null && !lines.isTd
      ? `Projected ${trim(card.projection)} ${card.player.unit} against a consensus line of ${trim(lines.consensus)}.`
      : null;
  }
  const { hits, games } = best.chance;
  const record = games
    ? lines.isTd
      ? `Scored in ${trim(hits)} of his ${games} games. `
      : `Cleared ${trim(best.line ?? 0)} in ${trim(hits)} of his ${games} games. `
    : '';
  const what = lines.isTd ? 'to score' : `over ${trim(best.line ?? 0)}`;
  return (
    record +
    `Our chance ${what}: ${pct(best.chance.p)}; ${bookName(best.book)}'s: ${pct(best.pBook)}. ` +
    `Leaning toward the book's, ${pct(best.pWin ?? 0)} at ${formatAmerican(best.over)} is ` +
    `${signedPct(best.ev)} expected value per bet.`
  );
}

/** Everything the defense gives up to this position, not just this one metric. */
function TheMatchup({ card }: { card: Recommendation }) {
  const theme = useTheme();
  const dvp = useDvp();
  const { defense } = card;
  const position = card.position;
  const market = MARKETS[card.market];

  const metrics = dvp.data?.defenses?.[defense.team]?.[position];

  return (
    <>
      <SectionTitle>
        What {lookupTeam(defense.team).location} gives up to {position}s
      </SectionTitle>
      <Card>
        {!metrics ? (
          <Text style={{ color: theme.muted, fontSize: 13 }}>
            {dvp.isLoading ? 'Loading the defensive profile…' : 'No profile available.'}
          </Text>
        ) : (
          Object.entries(metrics).map(([metric, cell], index) => {
            const worstness = 33 - cell.softness_rank;
            const tone = rankTone(cell.softness_rank, theme);
            const isThisProp = metric === card.metric;
            return (
              <View
                key={metric}
                style={{
                  flexDirection: 'row',
                  alignItems: 'center',
                  paddingVertical: 9,
                  borderTopWidth: index === 0 ? 0 : 1,
                  borderTopColor: theme.border,
                }}
              >
                <Text
                  style={{
                    flex: 1,
                    color: isThisProp ? theme.text : theme.muted,
                    fontSize: 13,
                    fontWeight: isThisProp ? '700' : '400',
                  }}
                >
                  {metricLabel(metric)}
                  {isThisProp ? '  ←' : ''}
                </Text>
                <Text
                  style={{
                    width: 64,
                    textAlign: 'right',
                    color: theme.text,
                    fontWeight: '600',
                  }}
                >
                  {trim(cell.allowed_per_game)}
                </Text>
                <Text
                  style={{
                    width: 58,
                    textAlign: 'right',
                    color: tone.fg,
                    fontWeight: '700',
                    fontSize: 13,
                  }}
                >
                  {worstness}
                  {ordinal(worstness)}
                </Text>
              </View>
            );
          })
        )}
        <Text style={{ color: theme.faint, fontSize: 11, marginTop: 8, lineHeight: 16 }}>
          Per game allowed, and where that ranks among 32 defenses.
        </Text>
      </Card>

      {defense.prior != null && defense.current != null ? (
        <Card>
          <Text style={{ color: theme.faint, fontSize: 11, fontWeight: '700' }}>
            HOW THIS NUMBER WAS REACHED
          </Text>
          <View style={{ flexDirection: 'row', marginTop: 10, gap: 16 }}>
            <Figure
              label={`This season (${defense.games}g)`}
              value={trim(defense.current)}
            />
            <Figure label="Last season" value={trim(defense.prior)} />
            <Figure
              label={`Blend (${Math.round(defense.blend_weight * 100)}% current)`}
              value={trim(defense.allowed_per_game)}
              emphasis
            />
          </View>
          <Text style={{ color: theme.muted, fontSize: 12, marginTop: 10, lineHeight: 17 }}>
            {market?.noun ?? 'Production'} allowed early in a season swings wildly on one
            game, so this season is weighted against last season by how much has
            actually been played.
          </Text>
        </Card>
      ) : null}
    </>
  );
}

/** His full production line, not only the metric this prop is about. */
function HisUsage({ card }: { card: Recommendation }) {
  const theme = useTheme();
  const usage = useUsage();
  const { player } = card;

  const entry: UsagePlayer | undefined = usage.data?.teams?.[player.team]?.[
    player.position
  ]?.find((p) => (player.id ? p.id === player.id : p.name === player.name));
  // A teammate is out: the numbers are his bigger role, with the season beside.
  const basis = player.basis;
  const season = entry?.season_per_game;
  const targets = entry?.per_game.targets ?? 0;
  const adot = targets > 0 ? (entry?.per_game.receiving_air_yards ?? 0) / targets : null;

  return (
    <>
      <SectionTitle>
        {basis ? `${player.name}'s role now` : `${player.name}'s season`}
      </SectionTitle>
      <Card>
        {basis ? (
          <Text
            style={{
              color: theme.accent,
              fontSize: 13,
              lineHeight: 19,
              fontWeight: '600',
              marginBottom: 8,
            }}
          >
            {basisSummary(basis)}
          </Text>
        ) : null}
        <Projection card={card} adot={adot} />
        {!entry ? (
          <Text style={{ color: theme.muted, fontSize: 13 }}>
            {usage.isLoading ? 'Loading his production…' : 'No production data available.'}
          </Text>
        ) : (
          <>
            {Object.entries(entry.per_game)
              .filter(([, value]) => value > 0)
              .map(([column, value], index) => (
                <View
                  key={column}
                  style={{
                    flexDirection: 'row',
                    paddingVertical: 7,
                    borderTopWidth: index === 0 ? 0 : 1,
                    borderTopColor: theme.border,
                  }}
                >
                  <Text style={{ flex: 1, color: theme.muted, fontSize: 13 }}>
                    {metricLabel(column)}
                  </Text>
                  {season && season[column] !== undefined && season[column] !== value ? (
                    <Text style={{ color: theme.faint, fontSize: 12, marginRight: 10 }}>
                      season {trim(season[column]!)}
                    </Text>
                  ) : null}
                  <Text style={{ color: theme.text, fontWeight: '600' }}>{trim(value)}</Text>
                </View>
              ))}

            <View style={{ flexDirection: 'row', gap: 16, marginTop: 14 }}>
              <Figure
                label={shareLabel(player.share_of)}
                value={
                  basis && Math.round(basis.season_share * 100) !== Math.round(player.share * 100)
                    ? `${Math.round(basis.season_share * 100)}% → ${Math.round(player.share * 100)}%`
                    : `${Math.round(player.share * 100)}%`
                }
              />
              <Figure
                label="Depth chart"
                value={`${player.position}${player.depth}`}
              />
              <Figure label="Games" value={String(entry.games)} />
            </View>
            {player.snap_share ? (
              <View style={{ flexDirection: 'row', gap: 16, marginTop: 14 }}>
                <Figure
                  label="Snap share"
                  value={
                    Math.round(player.snap_share.recent * 100) !== Math.round(player.snap_share.season * 100)
                      ? `${Math.round(player.snap_share.season * 100)}% → ${Math.round(player.snap_share.recent * 100)}%`
                      : `${Math.round(player.snap_share.season * 100)}%`
                  }
                />
              </View>
            ) : null}
          </>
        )}
      </Card>
    </>
  );
}

/**
 * How the projection a line is judged against was built: his average, what it
 * leans toward (targets and air yards, or recent carries), and the matchup.
 */
function Projection({ card, adot }: { card: Recommendation; adot: number | null }) {
  const theme = useTheme();
  const steps = projectionSteps(card);
  if (steps.length < 2) return null;
  return (
    <View style={{ marginBottom: 12, paddingBottom: 10, borderBottomWidth: 1, borderBottomColor: theme.border }}>
      <Text style={{ color: theme.faint, fontSize: 11, fontWeight: '700', marginBottom: 4 }}>
        PROJECTION
      </Text>
      {steps.map((step, index) => {
        const last = index === steps.length - 1;
        return (
          <View key={step.label} style={{ flexDirection: 'row', paddingVertical: 3 }}>
            <Text style={{ flex: 1, color: last ? theme.text : theme.muted, fontSize: 13, fontWeight: last ? '700' : '400' }}>
              {step.label}
              {card.projection_basis === 'opportunity' && index === 1 && adot !== null
                ? ` (${trim(adot)} air yds a target)`
                : ''}
            </Text>
            <Text style={{ color: last ? theme.accent : theme.text, fontWeight: last ? '800' : '600' }}>
              {step.value}
            </Text>
          </View>
        );
      })}
    </View>
  );
}

/** The score, decomposed, so it is arithmetic rather than an oracle. */
function TheScore({
  card,
  live,
  lines,
}: {
  card: Recommendation;
  live: LiveScore;
  lines: Lines | null;
}) {
  const theme = useTheme();
  const { weights, components } = live;

  const parts = [
    {
      key: 'softness',
      label: 'Matchup',
      detail: 'how generous this defense is to the position',
    },
    { key: 'usage', label: 'Usage', detail: "his share among everyone at the position" },
    {
      key: 'confidence',
      label: 'Confidence',
      detail: 'how many games either side rests on',
    },
  ];

  return (
    <>
      <SectionTitle>Why it scored {scoreOutOf100(live.score)}</SectionTitle>
      <Card>
        {parts.map((part, index) => {
          const value = components[part.key] ?? 0;
          const weight = weights[part.key] ?? 0;
          return (
            <View
              key={part.key}
              style={{
                paddingVertical: 10,
                borderTopWidth: index === 0 ? 0 : 1,
                borderTopColor: theme.border,
              }}
            >
              <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                <Text style={{ flex: 1, color: theme.text, fontWeight: '600' }}>
                  {part.label}
                </Text>
                <Text style={{ color: theme.muted, fontSize: 12 }}>
                  {Math.round(value * 100)} × {weight.toFixed(2)} ={' '}
                </Text>
                <Text style={{ color: theme.text, fontWeight: '700', width: 44, textAlign: 'right' }}>
                  {(value * weight * 100).toFixed(1)}
                </Text>
              </View>
              <View
                style={{
                  height: 5,
                  borderRadius: 3,
                  backgroundColor: theme.border,
                  marginTop: 7,
                  overflow: 'hidden',
                }}
              >
                <View
                  style={{
                    height: 5,
                    width: `${Math.min(100, value * 100)}%`,
                    backgroundColor: theme.accent,
                  }}
                />
              </View>
              <Text style={{ color: theme.faint, fontSize: 11, marginTop: 5 }}>
                {part.detail}
              </Text>
            </View>
          );
        })}
        <View
          style={{
            flexDirection: 'row',
            borderTopWidth: 1,
            borderTopColor: theme.border,
            paddingTop: 10,
            marginTop: 4,
          }}
        >
          <Text style={{ flex: 1, color: theme.text, fontWeight: live.withLine ? '600' : '700' }}>
            {live.withLine ? 'Matchup score' : 'Total'}
          </Text>
          <Text style={{ color: live.withLine ? theme.text : theme.accent, fontWeight: '800' }}>
            {(card.score * 100).toFixed(1)} / 100
          </Text>
        </View>
        {live.withLine ? (
          <>
            <View style={{ paddingTop: 10, marginTop: 6, borderTopWidth: 1, borderTopColor: theme.border }}>
              <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                <Text style={{ flex: 1, color: theme.text, fontWeight: '600' }}>Value at the price</Text>
                <Text
                  style={{
                    color: live.adjustment >= 0 ? theme.accent : theme.warn,
                    fontWeight: '700',
                  }}
                >
                  {live.adjustment >= 0 ? '+' : '−'}
                  {Math.abs(live.adjustment * 100).toFixed(1)}
                </Text>
              </View>
              <Text style={{ color: theme.faint, fontSize: 11, marginTop: 5 }}>
                {valueDetail(live, lines)}
              </Text>
            </View>
            {live.capped ? (
              <View style={{ paddingTop: 10, marginTop: 10, borderTopWidth: 1, borderTopColor: theme.border }}>
                <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                  <Text style={{ flex: 1, color: theme.text, fontWeight: '600' }}>Capped at the price</Text>
                  <Text style={{ color: theme.warn, fontWeight: '700' }}>
                    ≤ {(live.ceiling * 100).toFixed(0)}
                  </Text>
                </View>
                <Text style={{ color: theme.faint, fontSize: 11, marginTop: 5 }}>
                  {(live.ev ?? 0) > 0
                    ? 'only a small edge at this price, so the matchup alone cannot carry it higher'
                    : 'no real edge at this price, so however good the matchup, it cannot score higher'}
                </Text>
              </View>
            ) : null}
            <View
              style={{
                flexDirection: 'row',
                borderTopWidth: 1,
                borderTopColor: theme.border,
                paddingTop: 10,
                marginTop: 10,
              }}
            >
              <Text style={{ flex: 1, color: theme.text, fontWeight: '700' }}>Total</Text>
              <Text style={{ color: theme.accent, fontWeight: '800' }}>
                {(live.score * 100).toFixed(1)} / 100
              </Text>
            </View>
            <Text style={{ color: theme.faint, fontSize: 11, marginTop: 8, lineHeight: 16 }}>
              Expected value at the best price moves the score up to{' '}
              {Math.round(live.lineWeight * 100)} points either way, and caps it: with no edge a card
              tops out at {Math.round(live.fairCeiling * 100)}.
            </Text>
          </>
        ) : null}
      </Card>
    </>
  );
}

function valueDetail(live: LiveScore, lines: Lines | null): string {
  const book = live.book;
  if (live.ev === null || !book || !lines) return 'what the bet is worth at the best price';
  const what = lines.isTd ? 'yes' : `o${trim(book.line ?? 0)}`;
  return `${what} ${formatAmerican(book.over)} at ${bookName(book.book)}: ${signedPct(live.ev)} expected value per bet`;
}

function Caveats({ card, hasLine }: { card: Recommendation; hasLine: boolean }) {
  const theme = useTheme();
  const { player, defense } = card;
  const notes: string[] = [];

  if (defense.blend_weight < 0.6) {
    notes.push(
      `The defense has played ${defense.games} game${defense.games === 1 ? '' : 's'}, so its number leans on last season.`,
    );
  }
  if (player.games <= 2) {
    notes.push(
      `${player.name} has played ${player.games} game${player.games === 1 ? '' : 's'}; his per-game figures can move a lot.`,
    );
  }
  if (player.status !== 'active') {
    notes.push(`He is listed ${player.status.toLowerCase()} — check before kickoff.`);
  }
  if (card.weather && card.weather.wind_mph >= 15) {
    notes.push(
      `Windy: ${Math.round(card.weather.wind_mph)} mph forecast at kickoff. Wind cuts passing; forecasts change, so check again closer to the game.`,
    );
  }
  if (card.qb_change) {
    const { starter, usual, factor } = card.qb_change;
    notes.push(
      factor < 1
        ? `Backup QB: ${starter} starts for ${usual}. Receivers have lost about ${Math.round((1 - factor) * 100)}% of this with a fresh backup, and the projection is trimmed to match.`
        : `Backup QB: ${starter} starts for ${usual}. For this market that has not mattered much in the past, so the projection is unchanged.`,
    );
  }
  if (card.lineup && Math.abs(card.lineup.factor - 1) >= 0.04) {
    notes.push(lineupNote(card.lineup));
  }
  if (card.outlier) {
    notes.push(outlierNote(card.outlier, player.unit));
  }
  if (player.basis?.kind === 'estimated') {
    notes.push(
      'His bigger role is an estimate: the work his injured teammates leave is shared out in proportion to what everyone else already gets. It costs the score some confidence.',
    );
  } else if (player.basis && player.basis.games <= 2) {
    notes.push(
      `His role without them rests on ${player.basis.games} game${player.basis.games === 1 ? '' : 's'}, so it can move a lot.`,
    );
  }
  notes.push(
    hasLine
      ? 'Lines come from the books listed above and can move before kickoff. They inform the score; they are not a prediction.'
      : 'No sportsbook line is posted for this prop yet, so the score is matchup and usage only.',
  );

  return (
    <>
      <SectionTitle>Worth knowing</SectionTitle>
      <Card>
        {notes.map((note) => (
          <Text
            key={note}
            style={{ color: theme.muted, fontSize: 13, lineHeight: 19, marginBottom: 6 }}
          >
            · {note}
          </Text>
        ))}
      </Card>
    </>
  );
}

/**
 * Opens his game log, with this prop's column highlighted and, when there is a
 * line, the games that cleared it marked. Anytime TD is judged at half a TD.
 */
function GameLogLink({ card, lines }: { card: Recommendation; lines: Lines | null }) {
  const theme = useTheme();
  const router = useRouter();
  const line = lines?.isTd ? 0.5 : (lines?.best?.line ?? lines?.consensus ?? null);

  return (
    <Pressable
      onPress={() =>
        router.push({
          pathname: '/player/[id]',
          params: {
            id: card.player.id ?? '',
            market: card.market,
            ...(line != null ? { line: String(line) } : {}),
          },
        })
      }
    >
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'center' }}>
          <View style={{ flex: 1 }}>
            <Text style={{ color: theme.text, fontWeight: '600' }}>Game log</Text>
            <Text style={{ color: theme.muted, fontSize: 12, marginTop: 2 }}>
              Every game this season, with snaps and results
            </Text>
          </View>
          <Text style={{ color: theme.faint, fontSize: 18 }}>›</Text>
        </View>
      </Card>
    </Pressable>
  );
}

function GameLink({ card }: { card: Recommendation }) {
  const theme = useTheme();
  const router = useRouter();
  const schedule = useSchedule();
  const game = schedule.data?.games.find((g) => g.id === card.game_id);

  return (
    <Pressable onPress={() => router.push(`/matchup/${card.game_id}`)}>
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'center' }}>
          <View style={{ flex: 1 }}>
            <Text style={{ color: theme.text, fontWeight: '600' }}>
              {game ? `${game.away} at ${game.home}` : 'The full matchup'}
            </Text>
            <Text style={{ color: theme.muted, fontSize: 12, marginTop: 2 }}>
              Team edges, head to head, and every stat
            </Text>
          </View>
          <Text style={{ color: theme.faint, fontSize: 18 }}>›</Text>
        </View>
      </Card>
    </Pressable>
  );
}

function Figure({
  label,
  value,
  emphasis,
}: {
  label: string;
  value: string;
  emphasis?: boolean;
}) {
  const theme = useTheme();
  return (
    <View style={{ flex: 1 }}>
      <Text style={{ color: theme.faint, fontSize: 11 }} numberOfLines={2}>
        {label}
      </Text>
      <Text
        style={{
          color: emphasis ? theme.accent : theme.text,
          fontSize: 18,
          fontWeight: '700',
          marginTop: 2,
        }}
      >
        {value}
      </Text>
    </View>
  );
}

function metricLabel(metric: string): string {
  return (
    {
      receiving_yards: 'Receiving yards',
      receptions: 'Receptions',
      targets: 'Targets',
      rushing_yards: 'Rushing yards',
      rushing_tds: 'Rushing TDs',
      receiving_tds: 'Receiving TDs',
      carries: 'Carries',
      attempts: 'Pass attempts',
      passing_yards: 'Passing yards',
      passing_tds: 'Passing TDs',
      rushing_tds_receiving_tds: 'Touchdowns',
      receiving_air_yards: 'Air yards',
      rush_td_exp: 'Expected rushing TDs',
      rec_td_exp: 'Expected receiving TDs',
    }[metric] ?? metric.replace(/_/g, ' ')
  );
}

function shareLabel(shareOf: string): string {
  if (shareOf === 'targets') return 'Target share';
  if (shareOf === 'carries') return 'Carry share';
  return 'Pass attempts';
}
