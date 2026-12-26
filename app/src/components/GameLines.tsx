import { Pressable, Text, View } from 'react-native';
import { useRouter } from 'expo-router';

import type { GameLine, GameLines } from '../api/schemas';
import { team as lookupTeam } from '../domain/teams';
import { formatChance, formatKickoff, formatLine, formatPrice, profitPer100, trim } from '../format';
import { useTheme } from '../theme';
import { Card, SectionTitle, TeamPill } from './common';

/**
 * Game lines, as agreed after the backtest: the market's own chances with the
 * vig removed (moneyline favorites won as often as their prices said), spreads
 * and totals as the near coin flips they are, and the model's line only as
 * context. No picks and no edge badges: nothing beat the closing line.
 *
 * nflverse's spread is the home margin (positive: home favored), so the home
 * team's line is its negative.
 */

const MINUS = '−';

function signed(points: number): string {
  const rounded = Math.round(points * 10) / 10;
  if (rounded === 0) return '0';
  return rounded > 0 ? `+${trim(rounded)}` : `${MINUS}${trim(-rounded)}`;
}

/** "KC −2.5" for whichever side the line favors; "PK" when even. */
function favorite(game: GameLine, homeMargin: number): string {
  if (Math.round(homeMargin * 10) === 0) return 'PK';
  return homeMargin > 0
    ? `${game.home} ${formatLine(-homeMargin)}`
    : `${game.away} ${formatLine(homeMargin)}`;
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  const theme = useTheme();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'baseline', marginTop: 8 }}>
      <Text style={{ color: theme.faint, fontSize: 12, width: 56 }}>{label}</Text>
      <View style={{ flex: 1, flexDirection: 'row', flexWrap: 'wrap', columnGap: 14 }}>{children}</View>
    </View>
  );
}

function Bit({ strong, soft }: { strong: string; soft?: string }) {
  const theme = useTheme();
  return (
    <Text style={{ color: theme.text, fontSize: 14, fontWeight: '600' }}>
      {strong}
      {soft ? <Text style={{ color: theme.muted, fontWeight: '400' }}> {soft}</Text> : null}
    </Text>
  );
}

/** One game in the Lines tab; tapping it opens the matchup's Lines tab. */
export function GameLineCard({ game }: { game: GameLine }) {
  const theme = useTheme();
  const router = useRouter();
  const { market, chances, model } = game;
  const final = game.status === 'final' && game.home_score != null;

  return (
    <Pressable
      onPress={() => router.push({ pathname: '/matchup/[gameId]', params: { gameId: game.id, tab: 'lines' } })}
      style={({ pressed }) => ({ opacity: pressed ? 0.7 : 1 })}
    >
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <TeamPill id={game.away} />
            <Text style={{ color: theme.faint }}>@</Text>
            <TeamPill id={game.home} />
          </View>
          <Text style={{ color: final ? theme.text : theme.muted, fontSize: 12, fontWeight: final ? '700' : '400' }}>
            {final ? `Final ${game.away_score}–${game.home_score}` : formatKickoff(game.kickoff)}
          </Text>
        </View>

        {chances.home_win != null && chances.away_win != null ? (
          <Row label="Win">
            <Bit
              strong={`${game.away} ${formatChance(chances.away_win)}`}
              soft={market.away_ml != null ? formatPrice(market.away_ml) : undefined}
            />
            <Bit
              strong={`${game.home} ${formatChance(chances.home_win)}`}
              soft={market.home_ml != null ? formatPrice(market.home_ml) : undefined}
            />
          </Row>
        ) : null}

        {market.spread != null || market.total != null ? (
          <Row label="Line">
            {market.spread != null ? <Bit strong={favorite(game, market.spread)} soft="≈50%" /> : null}
            {market.total != null ? <Bit strong={`O/U ${market.total}`} soft="≈50%" /> : null}
          </Row>
        ) : null}

        <Row label="Model">
          <Text style={{ color: theme.muted, fontSize: 13 }}>
            {favorite(game, model.spread)} · total {trim(model.total)}
          </Text>
        </Row>

        {game.teaser ? (
          <Text style={{ color: theme.accent, fontSize: 12, marginTop: 8, fontWeight: '600' }}>
            Teaser leg: {game.teaser.team} {formatLine(game.teaser.from)} → {formatLine(game.teaser.line)}
          </Text>
        ) : null}
      </Card>
    </Pressable>
  );
}

/** This week's 6-point teaser legs, with how such legs have done. */
export function TeaserLegs({ payload }: { payload: GameLines }) {
  const theme = useTheme();
  // Only games still to be played: a leg is something you can still bet.
  const legs = payload.games.filter((g) => g.teaser && g.status === 'scheduled');
  const { teaser } = payload;
  const breakeven = teaser.breakeven['-120'];
  const won = Object.values(teaser.by_period).reduce((sum, p) => sum + p.won, 0);

  return (
    <>
      <SectionTitle>Teaser legs · {teaser.points} points</SectionTitle>
      <Card>
        {legs.length === 0 ? (
          <Text style={{ color: theme.muted, fontSize: 13 }}>
            No game this week sits on a number a {teaser.points}-point tease carries across both 3 and 7.
          </Text>
        ) : (
          legs.map((game) => {
            const leg = game.teaser!;
            const opponent = leg.team === game.home ? game.away : game.home;
            return (
              <View key={game.id} style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 4 }}>
                <Text style={{ color: theme.text, fontSize: 15, fontWeight: '700' }}>
                  {leg.team} {formatLine(leg.line)}
                  <Text style={{ color: theme.muted, fontWeight: '400' }}>
                    {'  '}from {formatLine(leg.from)} {leg.team === game.home ? 'vs' : '@'} {opponent}
                  </Text>
                </Text>
                <Text style={{ color: theme.muted, fontSize: 12 }}>{formatKickoff(game.kickoff)}</Text>
              </View>
            );
          })
        )}
        <Text style={{ color: theme.muted, fontSize: 12, marginTop: 10, lineHeight: 17 }}>
          Legs like these won {formatChance(teaser.hit_rate)} of the time ({won} of {teaser.legs}, 2016–2026). A
          two-team teaser needs each leg to win {formatChance(breakeven)} at −120, so take one only at −120 or
          better. These are the one bet here with a historical record above breakeven.
        </Text>
      </Card>
    </>
  );
}

function SideRow({
  team,
  line,
  price,
  chance,
}: {
  team: string;
  line?: string;
  price: number | null;
  chance: number | null;
}) {
  const theme = useTheme();
  return (
    <View style={{ flexDirection: 'row', alignItems: 'baseline', paddingVertical: 5 }}>
      <Text style={{ color: theme.text, fontSize: 15, fontWeight: '700', flex: 1 }}>
        {team}
        {line ? ` ${line}` : ''}
        {price != null ? <Text style={{ color: theme.muted, fontWeight: '400' }}> {formatPrice(price)}</Text> : null}
      </Text>
      {price != null ? (
        <Text style={{ color: theme.faint, fontSize: 12, marginRight: 12 }}>$100 wins ${profitPer100(price)}</Text>
      ) : null}
      <Text style={{ color: theme.text, fontSize: 15, fontWeight: '800', minWidth: 44, textAlign: 'right' }}>
        {chance != null ? formatChance(chance) : '—'}
      </Text>
    </View>
  );
}

function Note({ children }: { children: React.ReactNode }) {
  const theme = useTheme();
  return <Text style={{ color: theme.muted, fontSize: 12, marginTop: 6, lineHeight: 17 }}>{children}</Text>;
}

/** Everything about one game's lines: the matchup page's Lines tab. */
export function GameLineDetail({ game, payload }: { game: GameLine; payload: GameLines }) {
  const theme = useTheme();
  const { market, chances, model } = game;
  const home = lookupTeam(game.home);
  const away = lookupTeam(game.away);
  const bt = payload.backtest;
  const hit = (sides: Record<string, number>) => {
    const values = Object.values(sides);
    return `${formatChance(Math.min(...values))}–${formatChance(Math.max(...values))}`;
  };

  return (
    <>
      <SectionTitle>Moneyline</SectionTitle>
      <Card>
        <SideRow team={game.away} price={market.away_ml} chance={chances.away_win} />
        <SideRow team={game.home} price={market.home_ml} chance={chances.home_win} />
        <Note>
          Each team's chance to win is its price with the book's cut removed. Over 2016–2026, favorites won about
          as often as these chances said, so this is the honest read on who wins. Whether it's worth betting
          depends on the price, not on the chance alone.
        </Note>
      </Card>

      {market.spread != null ? (
        <>
          <SectionTitle>Spread</SectionTitle>
          <Card>
            <SideRow
              team={game.away}
              line={formatLine(market.spread)}
              price={market.away_spread_odds}
              chance={chances.away_cover}
            />
            <SideRow
              team={game.home}
              line={formatLine(-market.spread)}
              price={market.home_spread_odds}
              chance={chances.home_cover}
            />
            <Note>The spread is set so each side is close to a coin flip, and in the backtest it stayed one.</Note>
          </Card>
        </>
      ) : null}

      {market.total != null ? (
        <>
          <SectionTitle>Total</SectionTitle>
          <Card>
            <SideRow team="Over" line={String(market.total)} price={market.over_odds} chance={chances.over} />
            <SideRow team="Under" line={String(market.total)} price={market.under_odds} chance={chances.under} />
            {market.home_team_total != null && market.away_team_total != null ? (
              <Note>
                Team totals implied by the spread and total: {game.away} {market.away_team_total} · {game.home}{' '}
                {market.home_team_total}. Each is about 50/50 too.
              </Note>
            ) : null}
          </Card>
        </>
      ) : null}

      {game.teaser ? (
        <>
          <SectionTitle>Teaser leg</SectionTitle>
          <Card>
            <Text style={{ color: theme.text, fontSize: 15, fontWeight: '700' }}>
              {game.teaser.team} {formatLine(game.teaser.from)} → {formatLine(game.teaser.line)}
            </Text>
            <Note>
              A {payload.teaser.points}-point tease here crosses both 3 and 7. Legs like this won{' '}
              {formatChance(payload.teaser.hit_rate)} of the time; take a two-team teaser at −120 or better.
            </Note>
          </Card>
        </>
      ) : null}

      <SectionTitle>The model's line</SectionTitle>
      <Card>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
          <View>
            <Text style={{ color: theme.faint, fontSize: 12 }}>Market</Text>
            <Text style={{ color: theme.text, fontSize: 15, fontWeight: '700' }}>
              {market.spread != null ? favorite(game, market.spread) : '—'} · {market.total ?? '—'}
            </Text>
          </View>
          <View style={{ alignItems: 'flex-end' }}>
            <Text style={{ color: theme.faint, fontSize: 12 }}>Model</Text>
            <Text style={{ color: theme.text, fontSize: 15, fontWeight: '700' }}>
              {favorite(game, model.spread)} · {trim(model.total)}
            </Text>
          </View>
        </View>
        <Text style={{ color: theme.muted, fontSize: 12, marginTop: 4 }}>
          Model score: {game.away} {trim(model.away_points)}, {game.home} {trim(model.home_points)}
        </Text>

        <Text style={{ color: theme.faint, fontSize: 12, marginTop: 12, fontWeight: '700' }}>WHAT MOVES THE SPREAD</Text>
        {model.spread_factors.map((f) => (
          <View key={f.label} style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 2 }}>
            <Text style={{ color: theme.text, fontSize: 13 }}>{f.label}</Text>
            <Text style={{ color: theme.muted, fontSize: 13 }}>
              {Math.abs(f.points) < 0.05 ? '—' : `${f.points > 0 ? game.home : game.away} ${signed(Math.abs(f.points))}`}
            </Text>
          </View>
        ))}
        <Text style={{ color: theme.faint, fontSize: 12, marginTop: 10, fontWeight: '700' }}>WHAT MOVES THE TOTAL</Text>
        {model.total_factors.map((f) => (
          <View key={f.label} style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 2 }}>
            <Text style={{ color: theme.text, fontSize: 13 }}>{f.label}</Text>
            <Text style={{ color: theme.muted, fontSize: 13 }}>{Math.abs(f.points) < 0.05 ? '—' : signed(f.points)}</Text>
          </View>
        ))}
        <Note>
          Context, not a pick. The model rates teams on play-by-play efficiency adjusted for opponents, then adds
          the starting QBs, rest, home field and weather. Against {bt.margin.games.toLocaleString()} closing lines
          its side covered {hit(bt.margin.model_side_hit)} of the time and its total side hit about{' '}
          {hit(bt.total.model_side_hit)}. The market missed final margins by {bt.margin.mae_market} points on
          average, the model by {bt.margin.mae_model}.
        </Note>
      </Card>

      <SectionTitle>Quarterbacks</SectionTitle>
      <Card>
        {(['away', 'home'] as const).map((side) => {
          const qb = game.qbs[side];
          const team = side === 'home' ? home : away;
          return (
            <View key={side} style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 4 }}>
              <Text style={{ color: theme.text, fontSize: 14, fontWeight: '600' }}>
                {team.id} · {qb.name ?? 'Not announced'}
              </Text>
              <Text style={{ color: theme.muted, fontSize: 13 }}>
                {Math.abs(qb.points) < 0.3 ? 'their usual level' : `${signed(qb.points)} pts vs usual`}
              </Text>
            </View>
          );
        })}
        <Note>Points are against the QB play behind each team's ratings, from EPA per dropback.</Note>
      </Card>

      <SectionTitle>Starters out</SectionTitle>
      <Card>
        {(['away', 'home'] as const).map((side) => {
          const out = game.injuries[side];
          return (
            <View key={side} style={{ paddingVertical: 4 }}>
              <Text style={{ color: theme.text, fontSize: 14, fontWeight: '600' }}>{game[side]}</Text>
              <Text style={{ color: theme.muted, fontSize: 13, marginTop: 2 }}>
                {out.length === 0
                  ? 'No starters ruled out'
                  : out.map((p) => `${p.name} (${p.position}, ${p.status.toLowerCase()})`).join(', ')}
              </Text>
            </View>
          );
        })}
        <Note>
          Starters are players on at least 60% of snaps in two of the last three games, listed out or doubtful.
          Shown for context: in the backtest, counting them didn't improve the line.
        </Note>
      </Card>

      <SectionTitle>Weather</SectionTitle>
      <Card>
        <Text style={{ color: theme.text, fontSize: 14 }}>
          {!game.weather.outdoor
            ? 'Indoors'
            : game.weather.wind_mph == null && game.weather.temp_f == null
              ? 'No forecast yet'
              : [
                  game.weather.wind_mph != null ? `Wind ${Math.round(game.weather.wind_mph)} mph` : null,
                  game.weather.temp_f != null ? `${Math.round(game.weather.temp_f)}°F` : null,
                ]
                  .filter(Boolean)
                  .join(' · ')}
        </Text>
      </Card>
    </>
  );
}
