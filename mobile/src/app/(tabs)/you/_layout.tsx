// You's stack (build prompt, section 4): You, then Connections and Source priority,
// with the trust sheets, the widgets setup, What the coach knows (Training preferences with the Coach off) with its sheets,
// then Activities, settings (units, notifications), privacy, help and Sign out. You itself has no app bar; its screens keep the native header;
// navigation in the text colour, never brand.
import { Stack } from 'expo-router';
import { Platform } from 'react-native';

import { ConnectionsProvider } from '../../../features/connections/ConnectionsProvider';
import { useTheme } from '../../../theme/ThemeProvider';

// A sheet opened straight from a link sits over the tab's first screen, not on its own.
export const unstable_settings = { anchor: 'index' };

export default function YouLayout() {
  const { colors } = useTheme();
  const sheet = {
    presentation: 'formSheet' as const, sheetGrabberVisible: true, sheetAllowedDetents: [0.6, 1],
    sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false, contentStyle: { backgroundColor: colors.surface },
  };
  return (
    <ConnectionsProvider>
      <Stack screenOptions={{
        headerShadowVisible: false, headerStyle: { backgroundColor: colors.bg }, headerTintColor: colors.text,
        headerTitleStyle: { color: colors.text }, contentStyle: { backgroundColor: colors.bg },
      }}>
        {/* The restyle: You draws its own header (the runner's initial and name), no app bar. */}
        <Stack.Screen name="index" options={{ title: 'You', headerShown: false }} />
        <Stack.Screen name="connections" options={{ title: 'Connections', headerBackTitle: 'You' }} />
        <Stack.Screen name="priority" options={{ title: 'Source priority', headerBackTitle: 'Connections' }} />
        <Stack.Screen name="widgets" options={{ title: 'Widgets', headerBackTitle: 'You' }} />
        <Stack.Screen name="see" options={sheet} />
        <Stack.Screen name="trouble" options={sheet} />
        <Stack.Screen name="request" options={{ ...sheet, sheetAllowedDetents: 'fitToContents' }} />
        <Stack.Screen name="feedback" options={{ ...sheet, sheetAllowedDetents: [0.85, 1] }} />
        <Stack.Screen name="memory" options={{ title: 'What the coach knows', headerBackTitle: 'You' }} />
        <Stack.Screen name="memory-edit" options={{ ...sheet, sheetAllowedDetents: [0.7, 1] }} />
        <Stack.Screen name="memory-clear" options={{ ...sheet, sheetAllowedDetents: 'fitToContents' }} />
        <Stack.Screen name="activities" options={{ title: 'Activities', headerBackTitle: 'You' }} />
        <Stack.Screen name="run/[id]" options={{ title: 'Run', headerBackTitle: 'Activities' }} />
        <Stack.Screen name="notifications" options={{ title: 'Notifications', headerBackTitle: 'You' }} />
        <Stack.Screen name="training" options={{ title: 'Training settings', headerBackTitle: 'You' }} />
        <Stack.Screen name="account" options={{ title: 'Settings and account', headerBackTitle: 'You' }} />
        <Stack.Screen name="privacy" options={{ title: 'Privacy', headerBackTitle: 'Account' }} />
        <Stack.Screen name="help" options={{ title: 'Help', headerBackTitle: 'Account' }} />
        <Stack.Screen name="sign-out" options={{ ...sheet, sheetAllowedDetents: 'fitToContents' }} />
        <Stack.Screen name="debug" options={{ title: 'Debug', headerBackTitle: 'Account' }} />
        <Stack.Screen name="components" options={{ title: 'Components', headerBackTitle: 'Debug' }} />
      </Stack>
    </ConnectionsProvider>
  );
}
