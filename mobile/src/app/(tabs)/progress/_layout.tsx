// Progress's stack: the tab draws its own title, so no native header there. Goal confidence, and Strength's list,
// histories and saved workouts, open from their cards as screens of their own,
// and a run opens from the Longest run tile.
import { Stack } from 'expo-router';

import { useTheme } from '../../../theme/ThemeProvider';

export const unstable_settings = { anchor: 'index' };

export default function ProgressLayout() {
  const { colors } = useTheme();
  return (
    <Stack screenOptions={{
      headerShadowVisible: false,
      headerStyle: { backgroundColor: colors.bg },
      headerTintColor: colors.text,
      headerTitleStyle: { color: colors.text },
      contentStyle: { backgroundColor: colors.bg },
    }}>
      <Stack.Screen name="index" options={{ title: 'Progress', headerShown: false }} />
      <Stack.Screen name="confidence" options={{ title: 'Goal confidence', headerBackTitle: 'Progress' }} />
      <Stack.Screen name="exercises" options={{ title: '', headerBackTitle: 'Progress' }} />
      <Stack.Screen name="exercise" options={{ title: '', headerBackTitle: 'Back' }} />
      <Stack.Screen name="strength/[id]" options={{ title: '', headerBackTitle: 'Progress' }} />
      <Stack.Screen name="run/[id]" options={{ title: '', headerBackTitle: 'Progress' }} />
    </Stack>
  );
}
