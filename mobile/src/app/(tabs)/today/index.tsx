import { useIsFocused, useRouter } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { useWindowDimensions } from 'react-native';

import { freshness } from '../../../data/freshness';
import { sampleData } from '../../../data/sample';
import { localToday } from '../../../data/today';
import { coachNote, noteContext } from '../../../features/today/coachNote';
import { doneFromRun, todayRunId, todayType } from '../../../features/today/todayRun';
import { useNot100 } from '../../../features/today/Not100Provider';
import { useToday } from '../../../features/today/TodayProvider';
import { updatingFor } from '../../../features/today/UpdatingBar';
import { useTodayRun } from '../../../features/today/useTodayRun';
import { useRunFeel } from '../../../features/coach/useRunFeel';
import { TodayEmpty, TodayView, type TodayActions } from '../../../features/today/TodayView';
import { BrokenConnection, ProTeaser, TrialCardOnToday } from '../../../features/pro/ProNotice';
import { ConfidenceCard, useConfidenceCard } from '../../../features/progress/ConfidenceCard';
import { RaceSlot } from '../../../features/today/RaceCard';
import { fillProposal } from '../../../features/onboarding/week1';
import { strengthOf } from '../../../features/strength/watch';
import { useTodayStrength } from '../../../features/strength/useTodayStrength';
import { applyToToday } from '../../../features/watch/apply';
import { useWatch } from '../../../features/watch/WatchProvider';
import { useFlags } from '../../../flags/FlagsProvider';
import { useStable, useStableActions } from '../../../ui/hooks';
import { useBottomBar, useScreenInsets } from '../../../ui/safeArea';

function useNow(everyMs = 60000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), everyMs); return () => clearInterval(t); }, [everyMs]);
  return now;
}

export default function TodayScreen() {
  const today = useToday();
  const watch = useWatch();
  const n100 = useNot100();
  const { fetchedAt, error, refresh } = today;
  // Confirmed changes and the watch queue's state, over the server's last answer.
  // Kept the same object while what it draws is the same (a queue tick for another day doesn't redraw Today).
  const applied = useStable(today.data ? applyToToday(today.data, watch.applied, watch.ops, fetchedAt) : null);
  const { flags } = useFlags();
  // Today's run once it's recorded (the server's match): read back, it fills Done today with its own numbers.
  const runId = applied ? todayRunId(applied) : null;
  const read = useTodayRun(runId, flags.coach_enabled);
  const run = strengthOf(read) ? null : read;
  const data = useMemo(() => (applied && read && runId && !applied.done ? { ...applied, done: doneFromRun(read, runId) } : applied), [applied, read, runId]);
  const note = useMemo(() => (data ? coachNote(todayType(data), noteContext(data.plan, data.date), run, !!runId) : null), [data, run, runId]);
  // "How did that feel?" for today's run, in its Done today card with the coach's take (Dec 18).
  const felt = useRunFeel(runId, flags.coach_enabled);
  const feel = useMemo(() => (felt.feel && felt.save ? { value: felt.feel, save: felt.save } : null), [felt.feel, felt.save]);
  const insets = useScreenInsets();
  const bar = useBottomBar();
  const router = useRouter();
  // A screen behind an open sheet loses its accent fill (build prompt, section 2).
  const focused = useIsFocused();
  const { fontScale } = useWindowDimensions();
  const fresh = useStable(freshness(fetchedAt, useNow()));

  // Yesterday's copy, with today's on its way (or not coming): said in a bar over it. Never over sample data, whose day is its own.
  const updating = useStable(data && !sampleData() ? updatingFor(data.date, localToday(), today.refreshing, today.failure) : null);

  // The same actions across renders (each reads the latest day), so TodayView stays memoised.
  const actions = useStableActions<TodayActions>({
    signal: (key) => router.push({ pathname: '/today/readiness', params: { signal: key } }),
    how: () => router.push({ pathname: '/today/readiness', params: { signal: data!.readiness.signals.find((s) => s.status === 'low')?.key ?? 'sleep' } }),
    // Not feeling 100% (the web app's, ported): the server's choices for the next session, worded for its own day.
    options: () => router.push('/today/not100'),
    retryNot100: () => { if (data?.session) n100.retry(data.session.date).catch(() => {}); },
    dismissNot100: () => { if (data?.session) n100.dismissFailed(data.session.date); },
    share: () => data?.session && router.push({ pathname: '/plan/share', params: { id: data.session.id, source: 'today_card' } }),
    openSession: () => data?.session && router.push({ pathname: '/plan/session/[id]', params: { id: data!.session.id } }),
    // The Move sheet the Plan tab opens, for the next session.
    move: () => data?.session && router.push({ pathname: '/plan/move', params: { id: data!.session.id } }),
    // Offers this week's sessions until the plan starts: staged for the confirm, never sent from here.
    fillWeek: () => {
      if (!data?.planStart) return;
      const p = fillProposal(data.planStart);
      watch.stage(p);
      router.push({ pathname: '/today/new-week', params: { id: p.id } });
    },
    createPlan: () => router.push('/build?from=today'),
    openRun: (id) => router.push({ pathname: '/today/run/[id]', params: { id } }),
    // The coach card: today's run as the question's context once it's recorded, else today's session, else the Coach as it is.
    askCoach: () => {
      const id = data ? todayRunId(data) : null;
      if (id) {
        const label = ['Today', run?.name ?? data?.done?.title].filter(Boolean).join(' · ');
        router.push({ pathname: '/coach', params: { run: id, label, draft: run?.coach?.text ?? `How did today's run (${run?.name ?? data?.done?.title ?? 'my run'}) go against the plan?`, entry: 'today' } });
      } else if (data?.session && data.session.date === data.date) {
        router.push({ pathname: '/coach', params: { session: data.session.id, label: `Today · ${data.session.title}`, entry: 'today' } });
      } else {
        router.push({ pathname: '/coach', params: { entry: 'today' } });
      }
    },
    // The same screen the Plan tab opens. The next session's id is known here; any other day is found by its date in the plan stack.
    openPlanned: (date) => data?.session?.date === date
      ? router.push({ pathname: '/plan/session/[id]', params: { id: data.session.id } })
      : router.push({ pathname: '/plan/day', params: { date } }),
    // A pull asks the server for Garmin's latest, not its cached copy.
    refresh: () => refresh({ fresh: true }),
  });

  // A Not feeling 100% change Garmin refused, for the next session's day: its card says so, with Retry and Dismiss.
  const failedLabel = data?.session ? n100.failed.find((f) => f.day === data.session!.date)?.label ?? null : null;
  const not100Failed = useMemo(() => (failedLabel ? { label: failedLabel } : null), [failedLabel]);

  // Kept the same element, so TodayView stays memoised.
  const race = useMemo(() => (
    <>
      <BrokenConnection onDone={refresh} />
      <TrialCardOnToday place="above" visible={focused} onConfidence={() => router.push('/progress/confidence')} />
      <RaceSlot brand={focused} onBuild={(key) => router.push({ pathname: '/build', params: { from: 'race', race: key } })} />
    </>
  ), [focused, router, refresh]);

  const score = useConfidenceCard(focused);
  const under = useMemo(() => (
    <>
      <TrialCardOnToday place="below" visible={focused} onPro={() => router.push('/you')} />
      <ProTeaser onPro={() => router.push('/you')} />
      {score ? <ConfidenceCard answer={score} onOpen={() => router.push('/progress/confidence')} /> : null}
    </>
  ), [focused, router, score]);

  const strength = useTodayStrength(data, focused);

  if (!data) return <TodayEmpty error={error} failure={today.failure} provider={today.provider} onRetry={refresh} />;
  return (
    <>
      <TodayView
        vm={strength.week ? { ...data, week: strength.week } : data}
        coach={flags.coach_enabled}
        note={note}
        race={race}
        under={under}
        feel={feel}
        brand={focused}
        fontScale={fontScale}
        fresh={fresh}
        error={error}
        actions={actions}
        failure={today.failure}
        not100Failed={not100Failed}
        updating={updating}
        provider={today.provider}
        topInset={insets.top}
        bottomInset={insets.bottom + bar}
        strength={strength}
      />
    </>
  );
}
