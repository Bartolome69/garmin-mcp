// Progress's stack: the one screen, with its title in the content (the design's 28 pt title and the
// caps label above it), so no native header is drawn there. Strength's list,
// histories and saved workouts open from its card.
import { Stack } from 'expo-router';

import { useTheme } from '../../../theme/ThemeProvider';

export const unstable_settings = { anchor: 'index' };

export default function ProgressLayout() {
  const { colors } = useTheme();
  return (
    <Stack screenOptions={{
      headerShadowVisible: false, headerStyle: { backgroundColor: colors.bg }, headerTintColor: colors.text, headerTitleStyle: { color: colors.text },
      contentStyle: { backgroundColor: colors.bg },
    }}>
      <Stack.Screen name="index" options={{ title: 'Progress', headerShown: false }} />
      <Stack.Screen name="exercises" options={{ title: '', headerBackTitle: 'Progress' }} />
      <Stack.Screen name="exercise" options={{ title: '', headerBackTitle: 'Back' }} />
      <Stack.Screen name="strength/[id]" options={{ title: '', headerBackTitle: 'Progress' }} />
    </Stack>
  );
}
