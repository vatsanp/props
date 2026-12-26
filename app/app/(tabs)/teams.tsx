import { useState } from 'react';
import { View } from 'react-native';

import { CompareTeams } from '../../src/components/CompareTeams';
import { PlayerSearch } from '../../src/components/PlayerSearch';
import { TeamsGrid } from '../../src/components/TeamsGrid';
import { Toggle } from '../../src/components/common';
import { useTheme } from '../../src/theme';

/**
 * The Explore tab: search any player, browse the teams, or compare any two.
 * Opens on players.
 * The file keeps its old name, so nothing that links here has to change.
 */
export default function ExploreScreen() {
  const theme = useTheme();
  const [side, setSide] = useState<'players' | 'teams' | 'compare'>('players');

  return (
    <View style={{ flex: 1, backgroundColor: theme.bg }}>
      <View style={{ flexDirection: 'row', gap: 8, paddingHorizontal: 12, paddingTop: 10, paddingBottom: 6 }}>
        <Toggle grow label="Players" active={side === 'players'} onPress={() => setSide('players')} />
        <Toggle grow label="Teams" active={side === 'teams'} onPress={() => setSide('teams')} />
        <Toggle grow label="Compare" active={side === 'compare'} onPress={() => setSide('compare')} />
      </View>
      {side === 'players' ? <PlayerSearch /> : side === 'teams' ? <TeamsGrid /> : <CompareTeams />}
    </View>
  );
}
