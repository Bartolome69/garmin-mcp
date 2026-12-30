// Plan's stack: the tab (its own in-content title "Plan", no native header: design N05),
// a session's detail, the Move sheet, the Change sheet (how a run counted), Not feeling 100% (the sheet Today's card opens too), the workout builder, and the steps that open from them.
// Navigation uses the text colour, never brand.
import { Stack } from 'expo-router';
import { Platform } from 'react-native';

import { PlanProvider } from '../../../features/plan/PlanProvider';
import { Not100Scope } from '../../../features/today/Not100Provider';
import { useTheme } from '../../../theme/ThemeProvider';

// A sheet opened straight from a link sits over the tab's first screen, not on its own.
export const unstable_settings = { anchor: 'index' };

export default function PlanLayout() {
  const { colors } = useTheme();
  return (
    <PlanProvider>
      <Not100Scope>
      <Stack screenOptions={{
        headerShadowVisible: false,
        headerStyle: { backgroundColor: colors.bg },
        headerTintColor: colors.text,
        headerTitleStyle: { color: colors.text },
        contentStyle: { backgroundColor: colors.bg },
      }}>
        <Stack.Screen name="index" options={{ title: 'Plan', headerShown: false }} />
        <Stack.Screen name="session/[id]" options={{ title: '', headerBackTitle: 'Plan' }} />
        <Stack.Screen name="day" options={{ title: '', headerBackTitle: 'Plan' }} />
        {/* Tall and scrolling (the card, two choices, Share): a modal on iOS and a card on Android. */}
        <Stack.Screen name="share" options={{ title: 'Share session', headerBackTitle: 'Plan', presentation: Platform.OS === 'ios' ? 'modal' : 'card' }} />
        <Stack.Screen name="move" options={{
          presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents',
          sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false,
          contentStyle: { backgroundColor: colors.surface },
        }} />
        <Stack.Screen name="life" options={{
          presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents',
          sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false,
          contentStyle: { backgroundColor: colors.surface },
        }} />
        <Stack.Screen name="not100" options={{
          presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents',
          sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false,
          contentStyle: { backgroundColor: colors.surface },
        }} />
        {/* How a run counted: Change on a matched row (matching version 2). */}
        <Stack.Screen name="change" options={{
          presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents',
          sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false,
          contentStyle: { backgroundColor: colors.surface },
        }} />
        <Stack.Screen name="new-week" options={{ title: 'New week', headerBackTitle: 'Plan' }} />
        <Stack.Screen name="builder" options={{ title: 'New workout', headerBackTitle: 'Plan' }} />
        <Stack.Screen name="run/[id]" options={{ title: '', headerBackTitle: 'Plan' }} />
        {/* New workout: strength or a run. */}
        <Stack.Screen name="new" options={{
          presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents',
          sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, headerShown: false,
          contentStyle: { backgroundColor: colors.surface },
        }} />
        <Stack.Screen name="strength/[id]" options={{ title: '', headerBackTitle: 'Plan' }} />
        <Stack.Screen name="exercise" options={{ title: '', headerBackTitle: 'Back' }} />
      </Stack>
      </Not100Scope>
    </PlanProvider>
  );
}
