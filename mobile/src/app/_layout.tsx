// The app's root: theme, flags, Plus, fonts and the local database, then the tabs.
// One font file: the serif for words the Coach wrote (theme/typography.ts); everything else is
// the system sans. Imported by its own path: the package's index pulls in every weight (about
// 60 font files in each update a phone downloads).
import { SourceSerif4_400Regular } from '@expo-google-fonts/source-serif-4/400Regular';
import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useMemo, useState } from 'react';
import { Platform } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';

import { getJson } from '../api/client';
import { resolveSampleData, sampleData, useSampleData } from '../data/sample';
import { openDb } from '../db/expo';
import { DbContext } from '../db/DbContext';
import { kv } from '../db/kv';
import type { Db } from '../db/types';
import { FlagsProvider, type CoachChoiceStore, type FlagsFetcher, type FlagsStore } from '../flags/FlagsProvider';
import { EntitlementsProvider } from '../features/plus/EntitlementsProvider';
import { WatchToast } from '../features/watch/WatchToast';
import { WatchProvider } from '../features/watch/WatchProvider';
import { ThemeProvider, useTheme, type Appearance } from '../theme/ThemeProvider';
import { AppFrame, SessionGate } from '../ui/SessionGate';

SplashScreen.preventAutoHideAsync().catch(() => {});

const APPEARANCE_KEY = 'appearance';
const FLAGS_KEY = 'flags';
const COACH_OFF_KEY = 'coach:off';

// The server's flags for this person: GET /app/api/features (the chat pilot's, on main:
// {"chat": true} for the Coach's people, {} for everyone else). Null when signed out or
// offline, so the cached answer stands. A development build can force the Coach on.
// TODO(server): the v1 answer adds plus, coach_daily_limit and the rest of section 10.
// Sample data (data/sample.ts) is the persona's, who has the Coach (the runner can switch it off in You).
const flagsFetcher: FlagsFetcher = () => (sampleData() || (__DEV__ && process.env.EXPO_PUBLIC_DAASH_COACH === '1')
  ? Promise.resolve({ coach_enabled: true })
  : getJson<unknown>('/app/api/features').catch(() => null));

export default function RootLayout() {
  const [fontsLoaded, fontError] = useFonts({ SourceSerif4_400Regular });
  const [db, setDb] = useState<Db | null>(null);
  const [appearance, setAppearance] = useState<Appearance | null>(null);
  // Whether this launch shows sample data, read before any provider asks (data/sample.ts).
  const [sampleKnown, setSampleKnown] = useState(false);

  useEffect(() => { resolveSampleData().finally(() => setSampleKnown(true)); }, []);
  useEffect(() => {
    openDb()
      .then(async (opened) => {
        setAppearance((await kv(opened).get<Appearance>(APPEARANCE_KEY)) ?? 'system');
        setDb(opened);
      })
      .catch(() => setAppearance('system'));
  }, []);

  const ready = (fontsLoaded || !!fontError) && appearance !== null && sampleKnown;
  useEffect(() => { if (ready) SplashScreen.hideAsync().catch(() => {}); }, [ready]);

  // Sample data is never kept on the phone (db/DbContext.tsx): its flags and Coach choice aren't either.
  const sample = useSampleData();
  const flagsStore = useMemo<FlagsStore | undefined>(() => db && !sample
    ? { load: () => kv(db).get(FLAGS_KEY), save: (raw) => kv(db).set(FLAGS_KEY, raw) }
    : undefined, [db, sample]);
  const coachChoice = useMemo<CoachChoiceStore | undefined>(() => db && !sample
    ? { load: () => kv(db).get<boolean>(COACH_OFF_KEY), save: (off) => kv(db).set(COACH_OFF_KEY, off) }
    : undefined, [db, sample]);

  if (!ready) return null;
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <DbContext.Provider value={db}>
        <ThemeProvider initial={appearance} onChange={(a) => { if (db) kv(db).set(APPEARANCE_KEY, a); }}>
          {/* Sample data on or off (a sign-in, a sign-out): everything below starts again, in the new mode. */}
          <SessionGate>
            <FlagsProvider store={flagsStore} fetcher={flagsFetcher} choice={coachChoice}>
              <EntitlementsProvider>
                <WatchProvider>
                  <Root />
                </WatchProvider>
              </EntitlementsProvider>
            </FlagsProvider>
          </SessionGate>
        </ThemeProvider>
      </DbContext.Provider>
    </GestureHandlerRootView>
  );
}

function Root() {
  const { scheme, colors } = useTheme();
  return (
    <AppFrame>
      <StatusBar style={scheme === 'light' ? 'dark' : 'light'} />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.bg } }}>
        <Stack.Screen name="(tabs)" />
        <Stack.Screen name="onboarding" options={{ gestureEnabled: false }} />
        {/* The watch confirm, over whichever tab asked: a sheet with a grabber. */}
        <Stack.Screen name="watch/confirm" options={{
          presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents',
          sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, contentStyle: { backgroundColor: colors.surface },
        }} />
        {/* Daash Plus, over whichever tab asked, and its trial sheet over it. */}
        <Stack.Screen name="plus/index" options={{ presentation: Platform.OS === 'ios' ? 'modal' : 'card' }} />
        <Stack.Screen name="plus/trial" options={{
          presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents',
          sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, contentStyle: { backgroundColor: colors.surface },
        }} />
      </Stack>
      <WatchToast />
    </AppFrame>
  );
}
