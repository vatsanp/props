import { Pressable, Text, View } from 'react-native';

import type { GameLog } from '../api/schemas';
import type { MarketDef } from '../domain/markets';
import { figure, hitRecord, lineSteps, overLine, type LogColumn } from '../gamelog';
import { useTheme } from '../theme';
import { Toggle } from './common';

const HEIGHT = 140;
/** Room a bar's number takes above it, label plus margin. */
const LABEL = 14;

/**
 * Over or under a line, game by game: one bar per game, green over, red under,
 * grey on a push, with the line drawn across. Plain Views, no chart library
 * (the app stays Expo Go compatible). The market chips and the line stepper
 * live here; the screen owns the state so the game log below can follow it.
 */
export function HitChart({
  log,
  markets,
  market,
  onMarket,
  column,
  line,
  onLine,
  bookLine,
}: {
  log: GameLog;
  markets: MarketDef[];
  market: MarketDef;
  onMarket: (id: string) => void;
  column: LogColumn | undefined;
  line: number;
  onLine: (line: number) => void;
  bookLine: number | null;
}) {
  const theme = useTheme();
  const record = hitRecord(log, column, line);
  const values = log.games.map((g) => (column ? column.value(g) : null));
  const top = Math.max(1, line, ...values.filter((v): v is number => v != null)) * 1.1;
  const lineY = (Math.max(0, line) / top) * HEIGHT;
  const pct = record.games ? Math.round((record.over / record.games) * 100) : 0;

  return (
    <View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
        {markets.map((m) => (
          <Toggle key={m.id} label={m.label} active={m.id === market.id} onPress={() => onMarket(m.id)} />
        ))}
      </View>

      <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: 12, gap: 6 }}>
        <Text style={{ color: theme.muted, flex: 1 }}>
          Line <Text style={{ color: theme.text, fontWeight: '700' }}>{line}</Text> {market.unit}
        </Text>
        {lineSteps(market).map((step) => (
          <Pressable
            key={step}
            hitSlop={6}
            onPress={() => onLine(Math.max(0.5, line + step))}
            style={{
              paddingHorizontal: 10,
              paddingVertical: 6,
              borderRadius: 8,
              borderWidth: 1,
              borderColor: theme.border,
            }}
          >
            <Text style={{ color: theme.accent, fontWeight: '700' }}>{step > 0 ? `+${step}` : step}</Text>
          </Pressable>
        ))}
        {bookLine != null && bookLine !== line ? (
          <Pressable hitSlop={6} onPress={() => onLine(bookLine)}>
            <Text style={{ color: theme.accent, fontWeight: '600', marginLeft: 4 }}>Book {bookLine}</Text>
          </Pressable>
        ) : null}
      </View>

      <Text style={{ color: theme.text, fontWeight: '700', marginTop: 10 }}>
        {record.games
          ? `Over ${record.over} · Under ${record.under}${record.push ? ` · Push ${record.push}` : ''} (${pct}% over)`
          : 'No games played yet'}
      </Text>
      {record.last5.games ? (
        <Text style={{ color: theme.muted, marginTop: 2 }}>
          Last {record.last5.games}: over in {record.last5.over}
        </Text>
      ) : null}

      <View style={{ height: HEIGHT, marginTop: 14, flexDirection: 'row', alignItems: 'flex-end', gap: 3 }}>
        <View
          pointerEvents="none"
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: lineY,
            borderTopWidth: 1,
            borderStyle: 'dashed',
            borderColor: theme.text,
            opacity: 0.6,
          }}
        />
        {log.games.map((game, i) => {
          const value = values[i] ?? null;
          if (value == null) {
            return (
              <View key={game.week} style={{ flex: 1, alignItems: 'center', justifyContent: 'flex-end' }}>
                <Text style={{ color: theme.faint, fontSize: 8 }}>DNP</Text>
              </View>
            );
          }
          const cleared = overLine(value, line);
          const color = cleared === true ? theme.good : cleared === false ? theme.bad : theme.faint;
          const barHeight = Math.max(2, (Math.max(0, value) / top) * HEIGHT);
          // A bar ending just under the line would put its number across the
          // line; the number goes inside the top of the bar instead.
          const inside = barHeight < lineY && lineY - barHeight < LABEL && barHeight >= LABEL;
          const label = (
            <Text
              style={{
                color: inside ? '#FFFFFF' : theme.muted,
                fontSize: 9,
                fontWeight: inside ? '700' : '400',
                marginBottom: inside ? 0 : 2,
                marginTop: inside ? 2 : 0,
              }}
              numberOfLines={1}
            >
              {figure(value)}
            </Text>
          );
          return (
            <View key={game.week} style={{ flex: 1, alignItems: 'center', justifyContent: 'flex-end' }}>
              {inside ? null : label}
              <View
                style={{
                  width: '100%',
                  height: barHeight,
                  alignItems: 'center',
                  backgroundColor: color,
                  borderTopLeftRadius: 3,
                  borderTopRightRadius: 3,
                }}
              >
                {inside ? label : null}
              </View>
            </View>
          );
        })}
      </View>
      <View style={{ flexDirection: 'row', gap: 3, marginTop: 4 }}>
        {log.games.map((game) => (
          <Text key={game.week} style={{ flex: 1, textAlign: 'center', color: theme.faint, fontSize: 9 }}>
            {game.week}
          </Text>
        ))}
      </View>
      <Text style={{ color: theme.faint, fontSize: 11, marginTop: 2, textAlign: 'center' }}>Week</Text>
    </View>
  );
}
