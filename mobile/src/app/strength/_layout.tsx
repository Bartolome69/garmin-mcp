// The strength workout, over the tabs: the one in progress, and what opens from it (add or swap an exercise, their order, the two
// menus, the question about open sets, finishing). Closing it leaves the workout running (StrengthProvider).
import { Stack } from 'expo-router';
import { Platform } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';

export const unstable_settings = { anchor: 'index' };

export default function StrengthLayout() {
  const { colors } = useTheme();
  const sheet = {
    presentation: 'formSheet' as const, sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents' as const,
    sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false, contentStyle: { backgroundColor: colors.surface },
  };
  return (
    <Stack screenOptions={{
      headerShadowVisible: false, headerStyle: { backgroundColor: colors.bg }, headerTintColor: colors.text, headerTitleStyle: { color: colors.text },
      contentStyle: { backgroundColor: colors.bg },
    }}>
      <Stack.Screen name="index" options={{ title: 'Workout', headerShown: false }} />
      <Stack.Screen name="add" options={{ title: '', headerBackTitle: 'Workout' }} />
      <Stack.Screen name="order" options={{ title: '', headerBackTitle: 'Workout' }} />
      <Stack.Screen name="exercise" options={sheet} />
      <Stack.Screen name="options" options={sheet} />
      <Stack.Screen name="unticked" options={{ presentation: 'transparentModal', animation: 'fade', headerShown: false, contentStyle: { backgroundColor: 'transparent' } }} />
      <Stack.Screen name="finish" options={{ title: '', headerBackTitle: 'Workout' }} />
    </Stack>
  );
}
