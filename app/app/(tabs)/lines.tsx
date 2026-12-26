import { ScrollView, Text } from 'react-native';

import { useGameLines } from '../../src/api/queries';
import { Card, Empty, ErrorNote, Loading, SectionTitle } from '../../src/components/common';
import { GameLineCard, TeaserLegs } from '../../src/components/GameLines';
import { useTheme } from '../../src/theme';

/**
 * This week's game lines: teaser legs first (the one bet with a record above
 * breakeven), then every game's win chances and lines. Compare, which had
 * this slot, lives in Explore now.
 */
export default function LinesScreen() {
  const theme = useTheme();
  const lines = useGameLines();

  if (lines.isLoading && !lines.data) return <Loading what="game lines" />;
  if (lines.error && !lines.data) return <ErrorNote error={lines.error} />;
  if (!lines.data || lines.data.games.length === 0) {
    return <Empty title="No lines yet" detail="Game lines appear once this week's games are on the board." />;
  }

  const games = lines.data.games;
  return (
    <ScrollView style={{ flex: 1, backgroundColor: theme.bg }} contentContainerStyle={{ paddingBottom: 40 }}>
      <Card style={{ marginTop: 12 }}>
        <Text style={{ color: theme.muted, fontSize: 12, lineHeight: 17 }}>
          Win chances come from each moneyline with the book's cut removed. Spreads and totals are priced as coin
          flips, and nothing we tested beat them, so the model's line is shown as context, not as a pick.
        </Text>
      </Card>
      <TeaserLegs payload={lines.data} />
      <SectionTitle>Week {lines.data.week} games</SectionTitle>
      {games.map((game) => (
        <GameLineCard key={game.id} game={game} />
      ))}
    </ScrollView>
  );
}
