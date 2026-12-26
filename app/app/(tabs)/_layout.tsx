import { Link, Tabs } from 'expo-router';
import { Pressable, Text, type ColorValue } from 'react-native';

import { useTheme } from '../../src/theme';

/**
 * Expo Go compatible, so no native icon package: the tab glyphs are text.
 */
function Glyph({ label, color, size = 18 }: { label: string; color: ColorValue; size?: number }) {
  return <Text style={{ color, fontSize: size }}>{label}</Text>;
}

export default function TabsLayout() {
  const theme = useTheme();
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: theme.card },
        headerTintColor: theme.text,
        headerTitleStyle: { fontWeight: '700' },
        tabBarStyle: { backgroundColor: theme.card, borderTopColor: theme.border },
        tabBarActiveTintColor: theme.accent,
        tabBarInactiveTintColor: theme.faint,
        headerRight: () => (
          <Link href="/settings" asChild>
            <Pressable hitSlop={12} style={{ paddingHorizontal: 16 }}>
              <Text style={{ color: theme.accent, fontSize: 18 }}>⚙</Text>
            </Pressable>
          </Link>
        ),
        sceneStyle: { backgroundColor: theme.bg },
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: 'Props',
          tabBarIcon: ({ color }) => <Glyph label="◆" color={color} />,
        }}
      />
      <Tabs.Screen
        name="week"
        options={{
          title: 'This Week',
          tabBarIcon: ({ color }) => <Glyph label="▤" color={color} />,
        }}
      />
      <Tabs.Screen
        name="lines"
        options={{
          title: 'Lines',
          tabBarIcon: ({ color }) => <Glyph label="±" color={color} size={20} />,
        }}
      />
      <Tabs.Screen
        name="teams"
        options={{
          title: 'Explore',
          tabBarIcon: ({ color }) => <Glyph label="⌕" color={color} size={26} />,
        }}
      />
    </Tabs>
  );
}
