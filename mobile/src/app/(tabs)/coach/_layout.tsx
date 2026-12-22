// The Coach's stack: the one conversation (its own in-content header, design N08: no
// native title bar), its sheets (menu, filter, clear, and what was wrong after a thumbs-down) and the shared diff a proposal
// opens. Navigation uses the text colour, never the accent.
import { Stack } from 'expo-router';
import { Platform } from 'react-native';

import { useTheme } from '../../../theme/ThemeProvider';

// A sheet opened straight from a link sits over the conversation, not on its own.
export const unstable_settings = { anchor: 'index' };

export default function CoachLayout() {
  const { colors } = useTheme();
  const sheet = {
    presentation: 'formSheet' as const, sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents' as const,
    sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false, contentStyle: { backgroundColor: colors.surface },
  };
  return (
    <Stack screenOptions={{
      headerShadowVisible: false, headerStyle: { backgroundColor: colors.bg }, headerTintColor: colors.text,
      headerTitleStyle: { color: colors.text }, contentStyle: { backgroundColor: colors.bg },
    }}>
      <Stack.Screen name="index" options={{ title: 'Coach', headerShown: false }} />
      <Stack.Screen name="menu" options={sheet} />
      <Stack.Screen name="filter" options={sheet} />
      <Stack.Screen name="clear" options={sheet} />
      <Stack.Screen name="why" options={sheet} />
      <Stack.Screen name="consent" options={sheet} />
      <Stack.Screen name="new-week" options={{ title: 'New week', headerBackTitle: 'Coach' }} />
    </Stack>
  );
}
