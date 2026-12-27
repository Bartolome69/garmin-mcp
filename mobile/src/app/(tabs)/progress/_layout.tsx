// Progress's stack: the one screen, with its title in the content (the design's 28 pt title and the
// caps label above it), so no native header is drawn.
import { Stack } from 'expo-router';

import { useTheme } from '../../../theme/ThemeProvider';

export const unstable_settings = { anchor: 'index' };

export default function ProgressLayout() {
  const { colors } = useTheme();
  return (
    <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.bg } }}>
      <Stack.Screen name="index" options={{ title: 'Progress' }} />
      <Stack.Screen name="confidence" options={{ title: 'Goal confidence', headerShown: true, headerBackTitle: 'Progress' }} />
    </Stack>
  );
}
