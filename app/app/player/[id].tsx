import { ScrollView, Text, View } from 'react-native';
import { Stack, useLocalSearchParams } from 'expo-router';

import { useProps } from '../../src/api/queries';
import type { GameLog, GameLogGame } from '../../src/api/schemas';
import { Card, Empty, Loading, SectionTitle, TeamPill } from '../../src/components/common';
import { MARKETS } from '../../src/domain/markets';
import {
  average,
  figure,
  lineSummary,
  opponentLabel,
  overLine,
  tableColumns,
  type LogColumn,
} from '../../src/gamelog';
import { useTheme, type Theme } from '../../src/theme';

const ROW = 36;
const WEEK_W = 40;
const OPP_W = 64;
const RESULT_W = 76;
const STAT_W = 62;
const SNAP_W = 56;

/**
 * Every game this season for the player behind a prop: opponent, result, his
 * stats and snap share. Opened from the prop screen, which passes the market
 * (its column is highlighted) and the line (cells that cleared it are green).
 * Week and opponent stay put while the stats scroll sideways.
 */
export default function GameLogScreen() {
  const theme = useTheme();
  const { id, market, line } = useLocalSearchParams<{ id: string; market?: string; line?: string }>();
  const picks = useProps();
  const log = picks.data?.game_logs?.[decodeURIComponent(String(id))];

  if (!log) {
    return picks.isLoading ? (
      <Loading what="his game log" />
    ) : (
      <Empty title="No game log in this build" detail="It appears once the data next refreshes." />
    );
  }

  const def = market ? MARKETS[market] : undefined;
  const columns = tableColumns(log, def?.columns ?? [], def?.unit ?? '');
  const propColumn = columns.find((c) => c.prop);
  const threshold = line !== undefined && line !== '' ? Number(line) : null;
  const summary = lineSummary(log, propColumn, threshold);
  const played = log.games.filter((g) => g.played !== false).length;
  const missed = log.games.length - played;

  return (
    <>
      <Stack.Screen options={{ title: `${log.name} · game log` }} />
      <ScrollView style={{ flex: 1, backgroundColor: theme.bg }} contentContainerStyle={{ paddingBottom: 40 }}>
        <Card>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <TeamPill id={log.team} />
            <Text style={{ color: theme.text, fontWeight: '700', fontSize: 17, flex: 1 }}>{log.name}</Text>
            <Text style={{ color: theme.muted }}>{log.position}</Text>
          </View>
          <Text style={{ color: theme.muted, marginTop: 6 }}>
            {played} game{played === 1 ? '' : 's'} played
            {missed ? `, ${missed} missed` : ''}
            {def ? ` · ${def.label} highlighted` : ''}
          </Text>
          {summary ? (
            <Text style={{ color: theme.text, marginTop: 4, fontWeight: '600' }}>{summary}</Text>
          ) : null}
        </Card>

        <SectionTitle>This season</SectionTitle>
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
                  <GameRow key={g.week} theme={theme} game={g} columns={columns} line={threshold} />
                ))}
                <AverageRow theme={theme} log={log} columns={columns} />
              </View>
            </ScrollView>
          </View>
        </Card>
        {threshold !== null && propColumn ? (
          <Text style={{ color: theme.faint, fontSize: 12, marginHorizontal: 16, marginTop: 6 }}>
            Green: cleared {threshold}. Scroll sideways for more columns.
          </Text>
        ) : null}
      </ScrollView>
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
