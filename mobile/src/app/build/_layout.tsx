// The plan builder's stack, over the tabs: seven steps, three sheets and the send. Each step is a screen, so the
// header's Back, a swipe and Android's back all go to the step before. No way back once the plan is being sent.
import { Stack } from 'expo-router';
import { Platform } from 'react-native';

import { BuildProvider } from '../../features/planBuilder/BuildProvider';
import { useTheme } from '../../theme/ThemeProvider';

// A step opened straight from a link sits over the first one.
export const unstable_settings = { anchor: 'index' };

export default function BuildLayout() {
  const { colors } = useTheme();
  const sheet = {
    presentation: 'formSheet' as const, sheetGrabberVisible: true, sheetAllowedDetents: [0.7, 1],
    sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false, contentStyle: { backgroundColor: colors.surface },
  };
  return (
    <BuildProvider>
      <Stack screenOptions={{
        headerShadowVisible: false, headerStyle: { backgroundColor: colors.bg }, headerTintColor: colors.text,
        headerTitleStyle: { color: colors.text }, contentStyle: { backgroundColor: colors.bg }, title: '', headerBackTitle: 'Back',
      }}>
        <Stack.Screen name="index" />
        <Stack.Screen name="[step]" />
        <Stack.Screen name="start" options={sheet} />
        <Stack.Screen name="numbers" options={sheet} />
        <Stack.Screen name="race" options={{ ...sheet, sheetAllowedDetents: [0.85, 1] }} />
        <Stack.Screen name="send" options={{ headerShown: false, gestureEnabled: false }} />
      </Stack>
    </BuildProvider>
  );
}
