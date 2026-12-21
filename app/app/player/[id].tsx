import { useMemo, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { Stack, useLocalSearchParams } from 'expo-router';

import { usePlayers, useProps } from '../../src/api/queries';
import type { GameLog, GameLogGame, PlayerProfile } from '../../src/api/schemas';
import { HitChart } from '../../src/components/HitChart';
import { Card, Chip, Empty, ErrorNote, Loading, SectionTitle, TeamPill } from '../../src/components/common';
import { MARKETS } from '../../src/domain/markets';
import {
  average,
  defaultLine,
  figure,
  marketsFor,
  opponentLabel,
  overLine,
  playerLog,
  seasonStats,
  tableColumns,
  type LogColumn,
} from '../../src/gamelog';
import { useTheme, type Theme } from '../../src/theme';
import { useLiveCards } from '../../src/useLines';

const ROW = 36;
const WEEK_W = 40;
const OPP_W = 64;
const RESULT_W = 76;
const STAT_W = 62;
const SNAP_W = 56;

/**
 * A player's profile: who he is and how much of the offense he gets, his
 * season stats, a chart of how often he cleared a line for the prop you pick,
 * and every game. Reached from Explore's search or a prop's screen, which
 * passes its market and best line to start the chart and highlight the log.
 */
export default function PlayerScreen() {
  const theme = useTheme();
  const params = useLocalSearchParams<{ id: string; market?: string; line?: string }>();
  const id = decodeURIComponent(String(params.id));
  const players = usePlayers();
  const picks = useProps();
  const { cards } = useLiveCards(picks.data);

  const profile = players.data?.players.find((p) => p.id === id);
  const log = playerLog(players.data, id);

  // His book lines this week, by market: half a TD for anytime TD.
  const bookLines = useMemo(() => {
    const out: Record<string, number> = {};
    for (const { card, lines } of cards) {
      if (card.player.id !== id || !lines) continue;
      const line = lines.isTd ? 0.5 : (lines.best?.line ?? lines.consensus);
      if (line != null) out[card.market] = line;
    }
    return out;
  }, [cards, id]);
  const cardMarkets = cards.filter((c) => c.card.player.id === id).map((c) => c.card.market);

  const [marketId, setMarketId] = useState<string | null>(null);
  const [lineOverride, setLineOverride] = useState<number | null>(null);

  if (!profile || !log) {
    if (players.error && !players.data) return <ErrorNote error={players.error} />;
    return players.isLoading || players.isPending ? (
      <Loading what="his profile" />
    ) : (
      <Empty title="No profile for this player" detail="He has not played this season, or the data has not refreshed yet." />
    );
  }

  const markets = marketsFor(profile.position);
  const market =
    MARKETS[marketId ?? ''] ??
    (params.market && MARKETS[params.market]?.position === profile.position ? MARKETS[params.market] : undefined) ??
    MARKETS[cardMarkets[0] ?? ''] ??
    markets[0];
  const fromParams =
    marketId === null && params.market === market?.id && params.line ? Number(params.line) : null;
  const bookLine = market ? (bookLines[market.id] ?? null) : null;
  const line =
    lineOverride ??
    (fromParams != null && Number.isFinite(fromParams) ? fromParams : null) ??
    (market ? defaultLine(log, market, bookLine) : null);

  const columns = tableColumns(log, market?.columns ?? [], market?.unit ?? '');
  const propColumn = columns.find((c) => c.prop);

  return (
    <>
      <Stack.Screen options={{ title: profile.name }} />
      <ScrollView style={{ flex: 1, backgroundColor: theme.bg }} contentContainerStyle={{ paddingBottom: 40 }}>
        <Header theme={theme} profile={profile} log={log} />
        <SeasonStats theme={theme} log={log} />

        {market && line != null ? (
          <>
            <SectionTitle>Over or under</SectionTitle>
            <Card>
              <HitChart
                log={log}
                markets={markets}
                market={market}
                onMarket={(next) => {
                  setMarketId(next);
                  setLineOverride(null);
                }}
                column={propColumn}
                line={line}
                onLine={setLineOverride}
                bookLine={bookLine}
              />
            </Card>
          </>
        ) : null}

        <SectionTitle>Game log</SectionTitle>
        <Card style={{ paddingHorizontal: 0, paddingVertical: 4 }}>
          <View style={{ flexDirection: 'row' }}>
            <View>
              <HeaderCell theme={theme} width={WEEK_W} label="Wk" />
              {log.games.map((g) => (
                <Cell key={g.week} theme={theme} width={WEEK_W} text={String(g.week)} muted />
              ))}
              <Cell theme={theme} width={WEEK_W} text="Avg" bold />
            </View>
            <View>
              <HeaderCell theme={theme} width={OPP_W} label="Opp" />
              {log.games.map((g) => (
                <Cell key={g.week} theme={theme} width={OPP_W} text={opponentLabel(g)} />
              ))}
              <Cell theme={theme} width={OPP_W} text="" />
            </View>
            <ScrollView horizontal showsHorizontalScrollIndicator={false}>
              <View>
                <View style={{ flexDirection: 'row' }}>
                  <HeaderCell theme={theme} width={RESULT_W} label="Result" />
                  {columns.map((c) => (
                    <HeaderCell key={c.key} theme={theme} width={STAT_W} label={c.label} highlight={c.prop} />
                  ))}
                  <HeaderCell theme={theme} width={SNAP_W} label="Snap%" />
                </View>
                {log.games.map((g) => (
                  <GameRow key={g.week} theme={theme} game={g} columns={columns} line={line} />
                ))}
                <AverageRow theme={theme} log={log} columns={columns} />
              </View>
            </ScrollView>
          </View>
        </Card>
        {line != null && propColumn ? (
          <Text style={{ color: theme.faint, fontSize: 12, marginHorizontal: 16, marginTop: 6 }}>
            {market?.label} highlighted; green cleared {line}. Scroll sideways for more columns.
          </Text>
        ) : null}
      </ScrollView>
    </>
  );
}

function pct(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function Header({ theme, profile, log }: { theme: Theme; profile: PlayerProfile; log: GameLog }) {
  const { played, missed } = seasonStats(log);
  const usage = [
    profile.shares.targets ? `${pct(profile.shares.targets)} of targets` : null,
    profile.shares.carries && profile.shares.carries >= 0.02 ? `${pct(profile.shares.carries)} of carries` : null,
    profile.snap_share ? `${pct(profile.snap_share.season)} of snaps` : null,
  ].filter(Boolean);
  return (
    <Card>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <TeamPill id={profile.team} />
        <Text style={{ color: theme.text, fontWeight: '700', fontSize: 18, flex: 1 }} numberOfLines={1}>
          {profile.name}
        </Text>
        {profile.status && profile.status !== 'active' ? <Chip text={profile.status} tone="warn" /> : null}
        <Text style={{ color: theme.muted, fontWeight: '600' }}>{profile.position}</Text>
      </View>
      <Text style={{ color: theme.muted, marginTop: 6 }}>
        {played} game{played === 1 ? '' : 's'} played{missed ? `, ${missed} missed` : ''}
      </Text>
      {usage.length ? <Text style={{ color: theme.muted, marginTop: 2 }}>{usage.join(' · ')}</Text> : null}
    </Card>
  );
}

function SeasonStats({ theme, log }: { theme: Theme; log: GameLog }) {
  const { played, rows } = seasonStats(log);
  if (!played) return null;
  return (
    <>
      <SectionTitle>Season stats</SectionTitle>
      <Card>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', rowGap: 12 }}>
          {rows.map((row) => (
            <View key={row.column} style={{ width: '25%' }}>
              <Text style={{ color: theme.muted, fontSize: 12 }}>{row.label}</Text>
              <Text style={{ color: theme.text, fontWeight: '700', fontSize: 17, fontVariant: ['tabular-nums'] }}>
                {row.perGame.toFixed(1)}
              </Text>
              <Text style={{ color: theme.faint, fontSize: 11 }}>{figure(row.total)} total</Text>
            </View>
          ))}
        </View>
        <Text style={{ color: theme.faint, fontSize: 11, marginTop: 10 }}>Per game, over {played} games played.</Text>
      </Card>
    </>
  );
}

function GameRow({
  theme,
  game,
  columns,
  line,
}: {
  theme: Theme;
  game: GameLogGame;
  columns: LogColumn[];
  line: number | null;
}) {
  const result = <Cell theme={theme} width={RESULT_W} text={game.result ?? '—'} muted />;
  if (game.played === false) {
    return (
      <View style={{ flexDirection: 'row' }}>
        {result}
        <Cell theme={theme} width={STAT_W * columns.length + SNAP_W} text="Did not play" muted italic />
      </View>
    );
  }
  return (
    <View style={{ flexDirection: 'row' }}>
      {result}
      {columns.map((c) => {
        const value = c.value(game);
        const cleared = c.prop ? overLine(value, line) : null;
        return (
          <Cell
            key={c.key}
            theme={theme}
            width={STAT_W}
            text={figure(value)}
            highlight={c.prop}
            bold={c.prop}
            color={cleared === true ? theme.good : cleared === false ? theme.muted : undefined}
          />
        );
      })}
      <Cell
        theme={theme}
        width={SNAP_W}
        text={game.snap_pct != null ? `${Math.round(game.snap_pct * 100)}%` : '—'}
        muted
      />
    </View>
  );
}

function AverageRow({ theme, log, columns }: { theme: Theme; log: GameLog; columns: LogColumn[] }) {
  const snaps = log.games.map((g) => g.snap_pct).filter((p): p is number => p != null);
  return (
    <View style={{ flexDirection: 'row' }}>
      <Cell theme={theme} width={RESULT_W} text="" />
      {columns.map((c) => {
        const value = average(log, c);
        return (
          <Cell
            key={c.key}
            theme={theme}
            width={STAT_W}
            text={value == null ? '—' : value.toFixed(1)}
            highlight={c.prop}
            bold
          />
        );
      })}
      <Cell
        theme={theme}
        width={SNAP_W}
        text={snaps.length ? `${Math.round((snaps.reduce((a, b) => a + b, 0) / snaps.length) * 100)}%` : '—'}
        bold
      />
    </View>
  );
}

function HeaderCell({
  theme,
  width,
  label,
  highlight,
}: {
  theme: Theme;
  width: number;
  label: string;
  highlight?: boolean;
}) {
  return (
    <View
      style={{
        width,
        height: ROW,
        justifyContent: 'center',
        paddingHorizontal: 6,
        borderBottomWidth: 1,
        borderBottomColor: theme.border,
        backgroundColor: highlight ? theme.border : undefined,
      }}
    >
      <Text
        numberOfLines={1}
        style={{ color: highlight ? theme.text : theme.muted, fontSize: 12, fontWeight: '700' }}
      >
        {label}
      </Text>
    </View>
  );
}

function Cell({
  theme,
  width,
  text,
  muted,
  bold,
  italic,
  highlight,
  color,
}: {
  theme: Theme;
  width: number;
  text: string;
  muted?: boolean;
  bold?: boolean;
  italic?: boolean;
  highlight?: boolean;
  color?: string;
}) {
  return (
    <View
      style={{
        width,
        height: ROW,
        justifyContent: 'center',
        paddingHorizontal: 6,
        backgroundColor: highlight ? theme.border : undefined,
      }}
    >
      <Text
        numberOfLines={1}
        style={{
          color: color ?? (muted ? theme.muted : theme.text),
          fontSize: 13,
          fontWeight: bold ? '700' : '400',
          fontStyle: italic ? 'italic' : 'normal',
          fontVariant: ['tabular-nums'],
        }}
      >
        {text}
      </Text>
    </View>
  );
}
