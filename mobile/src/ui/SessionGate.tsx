// What changes when sample data turns on or off (data/sample.ts decides it again on every
// sign-in, sign-out or refused token, not only at launch):
//
//   SessionGate  remounts everything under it, so no provider keeps the other mode's state
//                in memory: the watch queue and its stand-in Garmin, the flags, the Coach
//                and its memory, Today, Plan, Connections. Going to sample data also clears
//                what the phone kept for the runner and the Coach's conversation, so the
//                sample starts clean. Nothing sample is ever written to the phone (db/
//                DbContext.tsx answers no database while it shows), so signing in has nothing
//                of the sample to clear; a copy an earlier build made is cleared once
//                (purgeLegacySample).
//   AppFrame     the "Sample data" strip, on every screen while the sample shows, and nowhere
//                once a token is on the phone. The screenshot harness's Pixel insets (ui/simInsets.ts,
//                web and sample data only) draw without the strip, as a signed-in phone does.
import { Fragment, useContext, useEffect, useLayoutEffect, useState, type ReactNode } from 'react';
import { useWindowDimensions, View } from 'react-native';
import { SafeAreaFrameContext, SafeAreaInsetsContext, SafeAreaProvider, useSafeAreaInsets } from 'react-native-safe-area-context';

import { clearRunnerData } from '../api/session';
import { useSampleData } from '../data/sample';
import { DbContext } from '../db/DbContext';
import { kv } from '../db/kv';
import type { Db } from '../db/types';
import { resetCoachApi } from '../features/coach/source';
import { useTheme } from '../theme/ThemeProvider';
import { simulatedInsets } from './simInsets';
import { simulatedUnits } from './simUnits';
import { setUnits } from '../domain/units';
import { SampleDataLabel } from './StateViews';

/** The version of what the phone caches: a cache an older build wrote (sample answers under the runner's keys) is dropped once. */
export const CACHE_SCHEMA_KEY = 'cache.schema';
export const CACHE_SCHEMA = 2;
const CACHED = ['today:%', 'plan:%', 'run:%', 'connections', 'coach:thread'];

/**
 * Builds before this one cached sample answers under the same keys as a runner's own. When
 * the phone has no marker, the screens' cached copies go (they are fetched again), and a
 * phone showing the sample starts from nothing, since all it holds is the sample's.
 */
export async function purgeLegacySample(db: Db, sample: boolean): Promise<void> {
  const k = kv(db);
  if ((await k.get<number>(CACHE_SCHEMA_KEY).catch(() => null)) === CACHE_SCHEMA) return;
  if (sample) {
    await clearRunnerData(db).catch(() => {});
  } else {
    for (const like of CACHED) await db.run('DELETE FROM kv WHERE key LIKE ?', [like]).catch(() => {});
  }
  await k.set(CACHE_SCHEMA_KEY, CACHE_SCHEMA).catch(() => {});
}

export function SessionGate({ children }: { children: ReactNode }) {
  const sample = useSampleData();
  const db = useContext(DbContext);
  const [seen, setSeen] = useState(sample);
  const [epoch, setEpoch] = useState(0);
  // The mode changed: a new tree from this very render, so nothing draws a frame of the other mode.
  if (sample !== seen) {
    setSeen(sample);
    setEpoch((e) => e + 1);
  }
  useEffect(() => { if (db) void purgeLegacySample(db, sample); }, [db]); // eslint-disable-line react-hooks/exhaustive-deps
  // Once per change, after the new tree is up.
  const [done, setDone] = useState(sample);
  useEffect(() => {
    if (done === sample) return;
    setDone(sample);
    resetCoachApi();
    if (sample && db) void clearRunnerData(db).catch(() => {});
  }, [sample, done, db]);
  return <Fragment key={epoch}>{children}</Fragment>;
}

/** "Sample data", over the whole app while the sample shows. */
export function SampleBanner() {
  const sample = useSampleData();
  const { derived } = useTheme();
  const insets = useSafeAreaInsets();
  if (!sample) return null;
  return (
    <View testID="sample-banner" style={{ paddingTop: insets.top + 4, paddingBottom: 6, alignItems: 'center', backgroundColor: derived.band }}>
      <SampleDataLabel inline />
    </View>
  );
}

/** The strip above the app and its own safe area under it, so a screen's header isn't pushed down twice. */
export function AppFrame({ children }: { children: ReactNode }) {
  const sample = useSampleData();
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const { colors } = useTheme();
  const simulated = simulatedInsets(sample);
  // The screenshot harness's `?units=mi` (web with sample data only): the sample runner reads miles.
  const miles = simulatedUnits(sample);
  useLayoutEffect(() => { if (miles) setUnits(miles); }, [miles]);
  if (simulated) {
    return (
      <SafeAreaFrameContext.Provider value={{ x: 0, y: 0, width, height }}>
        <SafeAreaInsetsContext.Provider value={simulated}>{children}</SafeAreaInsetsContext.Provider>
      </SafeAreaFrameContext.Provider>
    );
  }
  if (!sample) return <>{children}</>;
  return (
    <View style={{ flex: 1, backgroundColor: colors.bg }}>
      <SampleBanner />
      <SafeAreaProvider style={{ flex: 1 }}
        initialMetrics={{ frame: { x: 0, y: 0, width, height }, insets: { top: 0, left: insets.left, right: insets.right, bottom: insets.bottom } }}>
        {children}
      </SafeAreaProvider>
    </View>
  );
}
