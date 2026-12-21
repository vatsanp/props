import { useMemo, useState } from 'react';
import { FlatList, Pressable, Text, TextInput, View } from 'react-native';
import { useRouter } from 'expo-router';

import { useProps, usePlayers } from '../api/queries';
import type { PlayerProfile } from '../api/schemas';
import { matchesSearch } from '../gamelog';
import { useTheme } from '../theme';
import { Chip, Empty, ErrorNote, Loading, TeamPill, Toggle } from './common';

const POSITIONS = ['QB', 'RB', 'WR', 'TE'] as const;

/**
 * Every QB, RB, WR and TE who has played this season (players.json), searchable
 * by name and filterable by position. With nothing typed, players with a prop
 * this week come first, best score first, then the busiest by his bigger share
 * of the team's targets or carries.
 */
export function PlayerSearch() {
  const theme = useTheme();
  const router = useRouter();
  const players = usePlayers();
  const picks = useProps();
  const [query, setQuery] = useState('');
  const [position, setPosition] = useState<string | null>(null);

  // Player id -> his best card's score this week.
  const carded = useMemo(() => {
    const best = new Map<string, number>();
    for (const c of picks.data?.recommendations ?? []) {
      if (c.player.id) best.set(c.player.id, Math.max(best.get(c.player.id) ?? 0, c.score));
    }
    return best;
  }, [picks.data]);
  const list = useMemo(() => {
    const all = players.data?.players ?? [];
    // His bigger share, targets or carries: a WR1 and an RB1 rank alike.
    const busy = (p: PlayerProfile) => Math.max(p.shares.targets ?? 0, p.shares.carries ?? 0);
    return all
      .filter((p) => (position ? p.position === position : true))
      .filter((p) => (query ? matchesSearch(p.name, query) : true))
      .sort(
        (a, b) =>
          (carded.get(b.id) ?? -1) - (carded.get(a.id) ?? -1) ||
          busy(b) - busy(a) ||
          a.name.localeCompare(b.name),
      );
  }, [players.data, query, position, carded]);

  return (
    <View style={{ flex: 1 }}>
      <View style={{ paddingHorizontal: 12, paddingTop: 4, gap: 8 }}>
        <TextInput
          value={query}
          onChangeText={setQuery}
          placeholder="Search players"
          placeholderTextColor={theme.faint}
          autoCorrect={false}
          autoCapitalize="words"
          clearButtonMode="while-editing"
          returnKeyType="search"
          style={{
            backgroundColor: theme.card,
            borderWidth: 1,
            borderColor: theme.border,
            borderRadius: theme.radius,
            paddingHorizontal: 12,
            paddingVertical: 10,
            color: theme.text,
            fontSize: 16,
          }}
        />
        <View style={{ flexDirection: 'row', gap: 6 }}>
          <Toggle label="All" active={position === null} onPress={() => setPosition(null)} />
          {POSITIONS.map((p) => (
            <Toggle key={p} label={p} active={position === p} onPress={() => setPosition(p)} />
          ))}
        </View>
      </View>

      {players.error && !players.data ? <ErrorNote error={players.error} /> : null}
      {!players.data ? (
        players.isLoading || players.isPending ? <Loading what="players" /> : null
      ) : (
        <FlatList
          data={list}
          keyExtractor={(p) => p.id}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="on-drag"
          contentContainerStyle={{ padding: 12, paddingBottom: 32 }}
          ListEmptyComponent={<Empty title="No players match" detail="Check the spelling, or clear the position filter." />}
          renderItem={({ item }) => (
            <Pressable
              onPress={() => router.push({ pathname: '/player/[id]', params: { id: item.id } })}
              style={({ pressed }) => ({
                opacity: pressed ? 0.7 : 1,
                flexDirection: 'row',
                alignItems: 'center',
                gap: 10,
                paddingVertical: 10,
                paddingHorizontal: 12,
                marginBottom: 6,
                backgroundColor: theme.card,
                borderWidth: 1,
                borderColor: theme.border,
                borderRadius: theme.radius,
              })}
            >
              <View style={{ width: 52 }}>
                <TeamPill id={item.team} />
              </View>
              <View style={{ flex: 1 }}>
                <Text style={{ color: theme.text, fontWeight: '600' }} numberOfLines={1}>
                  {item.name}
                </Text>
                <Text style={{ color: theme.muted, fontSize: 12 }}>
                  {item.position} · {item.games.filter((g) => g.played !== false).length} games
                </Text>
              </View>
              {item.status && item.status !== 'active' ? <Chip text={item.status} tone="warn" /> : null}
              {carded.has(item.id) ? <Chip text="Prop" tone="good" /> : null}
              <Text style={{ color: theme.faint, fontSize: 18 }}>›</Text>
            </Pressable>
          )}
        />
      )}
    </View>
  );
}
