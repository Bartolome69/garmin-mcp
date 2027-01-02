// The app's root: theme (dark only), fonts, flags and the local database, then the tabs.
// The fonts are Geist and Geist Mono (theme/typography.ts), shipped as assets: they load with the JS, before the splash lifts.
import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useMemo, useState } from 'react';
import { Platform } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';

import { accessToken, getJson, postJson } from '../api/client';
import { firstScreenLoaded } from '../data/launch';
import { applyLaunchUpdate } from '../data/launchUpdate';
import { setAnalyticsSink } from '../analytics/analytics';
import { useAppOpened } from '../analytics/appOpened';
import { startInstall } from '../analytics/install';
import { ScreenViews } from '../analytics/screens';
import { serverSink } from '../analytics/serverSink';
import { fixtureEnv, resolveSampleData, sampleData, useSampleData } from '../data/sample';
import { openDb } from '../db/expo';
import { DbContext, useDb } from '../db/DbContext';
import { ONBOARDED_KEY } from '../features/onboarding/OnboardingProvider';
import { kv } from '../db/kv';
import type { Db } from '../db/types';
import { FlagsProvider, type CoachChoiceStore, type FlagsFetcher, type FlagsStore } from '../flags/FlagsProvider';
import { samplePro } from '../features/pro/pro';
import { ProProvider, type ProFetcher, type ProStore } from '../features/pro/ProProvider';
import { StrengthProvider } from '../features/strength/StrengthProvider';
import { Not100Provider, Not100Toast } from '../features/today/Not100Provider';
import { WatchToast } from '../features/watch/WatchToast';
import { WatchProvider } from '../features/watch/WatchProvider';
import { ThemeProvider, useTheme } from '../theme/ThemeProvider';
import { FONT_FILES } from '../theme/typography';
import { StatusBarScrim } from '../ui/safeArea';
import { SPLASH_FADE_MS, SPLASH_MAX_MS, splashWait } from '../ui/splash';
import { AppFrame, SessionGate } from '../ui/SessionGate';

SplashScreen.preventAutoHideAsync().catch(() => {});
SplashScreen.setOptions({ duration: SPLASH_FADE_MS, fade: true });
// When this launch's JS started: the splash stays up at least SPLASH_MIN_MS from here (ui/splash.ts).
const launchedAt = Date.now();
// Started with the bundle, so the update check runs while the database opens.
const launchUpdate = applyLaunchUpdate();

const FLAGS_KEY = 'flags';
const COACH_OFF_KEY = 'coach:off';
const PRO_KEY = 'pro';

// The server's flags for this person: GET /app/api/features. Any answer turns the Coach on (it is
// on for every signed-in person, flags/flags.ts parseFlags). Null when signed out or offline, so
// the cached answer stands. A development build can force the Coach on.
// Sample data (data/sample.ts) is the persona's, who has the Coach (the runner can switch it off in You).
const flagsFetcher: FlagsFetcher = () => (sampleData() || (__DEV__ && process.env.EXPO_PUBLIC_DAASH_COACH === '1')
  ? Promise.resolve({ coach_enabled: true })
  : getJson<unknown>('/app/api/features').catch(() => null));

// What this person has of Daash Pro (features/pro). Sample data has none, unless the screenshot harness asks for a state.
const proFetcher: ProFetcher = () => (sampleData() ? Promise.resolve({ pro: samplePro() }) : getJson<unknown>('/app/api/pro').catch(() => null));
const tellPro = (card: string, action: string) => (sampleData() ? Promise.resolve() : postJson('/app/api/pro/trial', { card, action }));
const tellTeaser = () => (sampleData() ? Promise.resolve() : postJson('/app/api/pro/teaser', {}));

export default function RootLayout() {
  const [db, setDb] = useState<Db | null>(null);
  const [dbFailed, setDbFailed] = useState(false);
  // Whether this launch shows sample data, read before any provider asks (data/sample.ts).
  const [sampleKnown, setSampleKnown] = useState(false);

  useEffect(() => { resolveSampleData().finally(() => setSampleKnown(true)); }, []);
  useEffect(() => {
    openDb()
      .then((opened) => setDb(opened))
      .catch(() => setDbFailed(true));
  }, []);

  // A font that fails to load leaves the system sans in its place: the app still opens.
  const [fontsLoaded, fontError] = useFonts(FONT_FILES);
  const ready = (db !== null || dbFailed) && sampleKnown && (fontsLoaded || !!fontError);
  // The splash lifts once the app is current and Today has its answer, after SPLASH_MIN_MS and no later than SPLASH_MAX_MS.
  useEffect(() => {
    if (!ready) return undefined;
    const hide = () => { SplashScreen.hideAsync().catch(() => {}); };
    let timer = setTimeout(hide, splashWait(launchedAt, Date.now(), SPLASH_MAX_MS));
    let live = true;
    void Promise.all([launchUpdate, firstScreenLoaded]).then(() => {
      if (!live) return;
      clearTimeout(timer);
      timer = setTimeout(hide, splashWait(launchedAt, Date.now()));
    });
    return () => { live = false; clearTimeout(timer); };
  }, [ready]);

  // Sample data is never kept on the phone (db/DbContext.tsx): its flags and Coach choice aren't either.
  const sample = useSampleData();
  const flagsStore = useMemo<FlagsStore | undefined>(() => db && !sample
    ? { load: () => kv(db).get(FLAGS_KEY), save: (raw) => kv(db).set(FLAGS_KEY, raw) }
    : undefined, [db, sample]);
  const proStore = useMemo<ProStore | undefined>(() => db && !sample
    ? { load: () => kv(db).get(PRO_KEY), save: (raw) => kv(db).set(PRO_KEY, raw) }
    : undefined, [db, sample]);
  const coachChoice = useMemo<CoachChoiceStore | undefined>(() => db && !sample
    ? { load: () => kv(db).get<boolean>(COACH_OFF_KEY), save: (off) => kv(db).set(COACH_OFF_KEY, off) }
    : undefined, [db, sample]);

  if (!ready) return null;
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <DbContext.Provider value={db}>
        <ThemeProvider>
          {/* Sample data on or off (a sign-in, a sign-out): everything below starts again, in the new mode. */}
          <SessionGate>
            <FlagsProvider store={flagsStore} fetcher={flagsFetcher} choice={coachChoice}>
              <ProProvider store={proStore} fetcher={proFetcher} tell={tellPro} tellTeaser={tellTeaser}>
              <WatchProvider>
                {/* Not feeling 100%'s change, toast and Retry: over Today and Plan alike (a session's screen opens it too). */}
                <Not100Provider>
                  {/* The strength workout in progress and the saved ones: they outlive the screen they are on. */}
                  <StrengthProvider>
                    <Root />
                  </StrengthProvider>
                </Not100Provider>
              </WatchProvider>
              </ProProvider>
            </FlagsProvider>
          </SessionGate>
        </ThemeProvider>
      </DbContext.Provider>
    </GestureHandlerRootView>
  );
}

function Root() {
  const { colors } = useTheme();
  // Opens and Coach visits go to Daash's server (analytics/serverSink.ts), for the real app only:
  // sample data is nobody's use. Both stop with this screen; nothing runs in the background.
  // A sample-data build (EXPO_PUBLIC_DAASH_FIXTURE) sends nothing, even once someone signs in on it.
  const sample = useSampleData();
  const counting = !sample && !fixtureEnv();
  const db = useDb();
  // Screens are counted once the sink is in place (this effect runs after the children's).
  const [live, setLive] = useState(false);
  useEffect(() => {
    if (!counting) return undefined;
    setAnalyticsSink(serverSink());
    // The install id first, and on a new install its first open (analytics/install.ts), so the welcome
    // step that follows can go before sign-in too.
    let on = true;
    const ready = db
      ? startInstall(kv(db), async () => !!(await kv(db).get<boolean>(ONBOARDED_KEY)) || !!(await accessToken()))
      : Promise.resolve();
    void ready.then(() => { if (on) setLive(true); });
    return () => { on = false; setAnalyticsSink(null); setLive(false); };
  }, [counting, db]);
  useAppOpened(counting);
  return (
    <AppFrame>
      <StatusBar style="light" />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.bg } }}>
        <Stack.Screen name="(tabs)" />
        <Stack.Screen name="onboarding" options={{ gestureEnabled: false }} />
        <Stack.Screen name="build" options={{ gestureEnabled: false }} />
        {/* The strength workout, over the tabs: closing it leaves it running (features/strength). */}
        <Stack.Screen name="strength" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom', gestureEnabled: false }} />
        <Stack.Screen name="discard-workout" options={{ presentation: 'transparentModal', animation: 'fade', contentStyle: { backgroundColor: 'transparent' } }} />
        {/* The watch confirm, over whichever tab asked: a sheet with a grabber. */}
        <Stack.Screen name="watch/confirm" options={{
          presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: 'fitToContents',
          sheetCornerRadius: Platform.OS === 'android' ? 28 : undefined, contentStyle: { backgroundColor: colors.surface },
        }} />
      </Stack>
      {/* Android is edge to edge: whatever scrolls up goes under the status bar's colour, not under its clock. */}
      <StatusBarScrim />
      <ScreenViews enabled={live && counting} />
      <WatchToast />
      <Not100Toast />
    </AppFrame>
  );
}
