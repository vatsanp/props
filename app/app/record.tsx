import { useMemo } from 'react';
import { ScrollView, Text, View } from 'react-native';

import { useResults } from '../src/api/queries';
import { Card, Empty, ErrorNote, Loading, SectionTitle } from '../src/components/common';
import { bookShort, formatAmerican } from '../src/domain/odds';
import { MIN_CALIBRATION_BETS, summarize, type Bucket, type GradedBet } from '../src/domain/record';
import { trim } from '../src/format';
import { useTheme } from '../src/theme';

/** Below this many graded bets, the bands are anecdotes, and the screen says so. */
const MEANINGFUL = 100;

/**
 * How the ratings have done: every card frozen at kickoff with its lines,
 * settled against the box score, re-scored with today's scoring code
 * (src/domain/record.ts). One unit a bet on the over (or yes) at the best
 * book's price.
 */
export default function RecordScreen() {
  const theme = useTheme();
  const results = useResults();
  const summary = useMemo(() => (results.data ? summarize(results.data) : null), [results.data]);

  if (results.isLoading) return <Loading what="the track record" />;
  if (results.error) return <ErrorNote error={results.error} />;
  if (!summary) {
    return <Empty title="No record yet" detail="It starts with the first games after this update." />;
  }

  const recent = [...summary.bets].sort((a, b) => b.week - a.week || b.score - a.score).slice(0, 12);

  return (
    <ScrollView style={{ flex: 1, backgroundColor: theme.bg }} contentContainerStyle={{ paddingBottom: 40 }}>
      <SectionTitle>{summary.season} season</SectionTitle>
      <Card>
        <Text style={{ color: theme.text, fontSize: 15, fontWeight: '700' }}>
          {summary.bets.length} graded bet{summary.bets.length === 1 ? '' : 's'}
        </Text>
        <Text style={{ color: theme.muted, fontSize: 12, marginTop: 4, lineHeight: 18 }}>
          {summary.noLine.length} cards had no line · {summary.pending} waiting on results ·{' '}
          {summary.voided} void (did not play)
        </Text>
        {summary.bets.length < MEANINGFUL ? (
          <Text style={{ color: theme.warn, fontSize: 12, marginTop: 8, lineHeight: 18 }}>
            Too early to judge: {summary.bets.length} graded bets. A band needs a few hundred
            bets before its hit rate means much.
          </Text>
        ) : null}
      </Card>

      <SectionTitle>By score</SectionTitle>
      <BucketTable rows={[summary.all, ...summary.byScore]} />

      {summary.byCap.length > 1 ? (
        <>
          <SectionTitle>Capped at the price</SectionTitle>
          <BucketTable rows={summary.byCap} />
        </>
      ) : null}

      <SectionTitle>By market</SectionTitle>
      <BucketTable rows={summary.byMarket} />

      {summary.byMove.length ? (
        <>
          <SectionTitle>Line movement</SectionTitle>
          <BucketTable rows={summary.byMove} />
        </>
      ) : null}

      {summary.byClv.length ? (
        <>
          <SectionTitle>Against the closing line</SectionTitle>
          <BucketTable rows={summary.byClv} />
        </>
      ) : null}

      {summary.bets.length >= MIN_CALIBRATION_BETS && summary.byChance.length ? (
        <>
          <SectionTitle>Our chance vs how often it hit</SectionTitle>
          <BucketTable rows={summary.byChance} calibration />
        </>
      ) : null}

      {summary.noLine.length ? (
        <>
          <SectionTitle>No line: beat his average?</SectionTitle>
          <BucketTable rows={summary.noLineByScore} bets={false} />
        </>
      ) : null}

      {recent.length ? (
        <>
          <SectionTitle>Latest</SectionTitle>
          <Card>
            {recent.map((bet, index) => (
              <BetRow key={bet.id} bet={bet} first={index === 0} />
            ))}
          </Card>
        </>
      ) : null}

      <Text
        style={{
          color: theme.faint,
          fontSize: 11,
          textAlign: 'center',
          marginHorizontal: 32,
          marginTop: 10,
          lineHeight: 16,
        }}
      >
        Each card is frozen at the last update before kickoff, with the lines then, and
        re-scored with today's scoring. One unit on the over (or yes) at the best book's
        price; a push returns the stake.
      </Text>
    </ScrollView>
  );
}

const pct = (x: number | null) => (x === null ? '—' : `${Math.round(x * 100)}%`);
const signedPct = (x: number | null) =>
  x === null ? '—' : `${x >= 0 ? '+' : '−'}${Math.abs(Math.round(x * 100))}%`;

function BucketTable({
  rows,
  bets = true,
  calibration = false,
}: {
  rows: Bucket[];
  bets?: boolean;
  /** Rows are chance bands: the subline says what we and the books expected. */
  calibration?: boolean;
}) {
  const theme = useTheme();
  const head = { color: theme.faint, fontSize: 11, fontWeight: '700' as const, textAlign: 'right' as const };
  return (
    <Card>
      <View style={{ flexDirection: 'row', paddingBottom: 6 }}>
        <Text style={{ ...head, flex: 1, textAlign: 'left' }}>{bets ? 'BETS' : 'CARDS'}</Text>
        <Text style={{ ...head, width: 70 }}>W-L-P</Text>
        <Text style={{ ...head, width: 44 }}>HIT</Text>
        {bets ? <Text style={{ ...head, width: 52 }}>ROI</Text> : null}
      </View>
      {rows.map((row, index) => {
        const tone = !bets || row.roi === null ? theme.text : row.roi >= 0 ? theme.accent : theme.warn;
        return (
          <View
            key={row.label}
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              paddingVertical: 8,
              borderTopWidth: 1,
              borderTopColor: theme.border,
            }}
          >
            <View style={{ flex: 1 }}>
              <Text
                style={{ color: theme.text, fontWeight: index === 0 && bets && !calibration ? '700' : '500' }}
              >
                {row.label}
              </Text>
              <Text style={{ color: theme.faint, fontSize: 11 }}>
                {row.count}{' '}
                {calibration
                  ? `· we said ${pct(row.avgChance)}, books ${pct(row.avgBook)}`
                  : bets && row.avgEv !== null
                    ? `· model said ${signedPct(row.avgEv)}`
                    : ''}
              </Text>
            </View>
            <Text style={{ width: 70, textAlign: 'right', color: theme.muted, fontSize: 13 }}>
              {row.wins}-{row.losses}-{row.pushes}
            </Text>
            <Text style={{ width: 44, textAlign: 'right', color: theme.text, fontWeight: '600' }}>
              {pct(row.hitRate)}
            </Text>
            {bets ? (
              <Text style={{ width: 52, textAlign: 'right', color: tone, fontWeight: '700' }}>
                {signedPct(row.roi)}
              </Text>
            ) : null}
          </View>
        );
      })}
    </Card>
  );
}

function BetRow({ bet, first }: { bet: GradedBet; first: boolean }) {
  const theme = useTheme();
  const color = bet.outcome === 'win' ? theme.accent : bet.outcome === 'loss' ? theme.warn : theme.muted;
  const what = bet.line === null ? 'Yes' : `o${trim(bet.line)}`;
  return (
    <View
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        paddingVertical: 8,
        borderTopWidth: first ? 0 : 1,
        borderTopColor: theme.border,
        gap: 8,
      }}
    >
      <View style={{ flex: 1 }}>
        <Text style={{ color: theme.text, fontWeight: '600' }} numberOfLines={1}>
          {bet.player}
        </Text>
        <Text style={{ color: theme.faint, fontSize: 11 }} numberOfLines={1}>
          Wk {bet.week} · {bet.label} · {what} {formatAmerican(bet.price)} {bookShort(bet.book)} · had{' '}
          {trim(bet.actual)}
        </Text>
      </View>
      <Text style={{ color: theme.muted, fontSize: 13, width: 28, textAlign: 'right' }}>
        {Math.round(bet.score * 100)}
      </Text>
      <Text style={{ color, fontWeight: '800', width: 34, textAlign: 'right' }}>
        {bet.outcome === 'win' ? 'W' : bet.outcome === 'loss' ? 'L' : 'P'}
      </Text>
    </View>
  );
}
