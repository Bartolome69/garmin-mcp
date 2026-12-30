// What Today draws of the strength logger: the workout in progress, today's once it is saved, and the next session's
// exercises when it is strength. Kept the same object while nothing in it changed, so TodayView stays memoised.
import { useRouter } from 'expo-router';
import { useMemo } from 'react';

import type { TodayVM } from '../today/model';
import type { TodayStrength } from '../today/TodayView';
import { DoneStrengthCard, InProgressCard } from './cards';
import { aboutLine } from './words';
import { loggedFor } from './logged';
import type { Workout } from './model';
import { useSecond, useStrength } from './StrengthProvider';
import { usePlannedToday } from './usePlannedToday';

/** The card with its own clock, so a second passing redraws it and not Today. */
function Progressing({ w, brand, onResume, onDiscard }: { w: Workout; brand: boolean; onResume: () => void; onDiscard: () => void }) {
  const now = useSecond(w.runningSince != null);
  return <InProgressCard w={w} now={Math.max(now, w.runningSince ?? 0)} brand={brand} onResume={onResume} onDiscard={onDiscard} />;
}

export function useTodayStrength(vm: TodayVM | null, brand: boolean): TodayStrength & {
  /** The week strip with today's strength session done, when it was logged here. */
  week: TodayVM['week'] | null;
} {
  const router = useRouter();
  const { active, saved, settings, start, startEmpty, resume } = useStrength();
  const session = vm?.session ?? null;
  const planned = usePlannedToday(session, saved);
  const date = vm?.date ?? null;
  const logged = useMemo(() => (session ? loggedFor(session, saved) : null), [session, saved]);
  // Today's: the one for the session, else the last one saved today.
  const done = logged ?? saved.find((w) => w.date === date) ?? null;
  const today = session?.date === date;
  const week = useMemo(() => (vm && logged ? { ...vm.week, days: vm.week.days.map((d) => (d.date === logged.date && d.type === 'strength' && d.status === 'planned' ? { ...d, status: 'done' as const } : d)) } : null), [vm, logged]);
  return useMemo(() => {
    const open = () => router.push('/strength');
    return {
      week,
      inProgress: active ? <Progressing w={active} brand={brand} onResume={() => { resume(); open(); }} onDiscard={() => router.push('/discard-workout')} /> : null,
      done: done && done.date === date ? <DoneStrengthCard w={done} onOpen={() => router.push({ pathname: '/today/strength/[id]', params: { id: done.id } })} /> : null,
      replacesSession: !!logged || (!!active && !!session && active.sessionId === session.id),
      planned: planned ? { about: aboutLine(planned, saved, settings.defaultRest), exercises: planned.exercises,
        onStart: today && !active ? () => { start(planned); open(); } : undefined } : null,
      onLog: active || done?.date === date ? undefined : () => { startEmpty(); open(); },
    };
  }, [week, active, brand, resume, router, done, date, logged, session, planned, saved, settings.defaultRest, today, start, startEmpty]);
}
