// Progress's stack: the tab draws its own title, so no native header. Goal confidence is a
// screen of its own, with the same header and back title as You's nested screens.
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
    </Stack>
  );
}
