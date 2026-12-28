import { Redirect, Stack, useIsFocused, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable } from 'react-native';

import { track } from '../../../../analytics/analytics';
import { DAYS, parseDate, weekday } from '../../../../domain/format';
import { defaultEfforts, efforts } from '../../../../domain/paces';
import { fromWorkout } from '../../../../features/builder/editor';
import { findSession } from '../../../../features/plan/model';
import { usePlan } from '../../../../features/plan/PlanProvider';
import { SessionDetailView } from '../../../../features/plan/SessionDetailView';
import { useTodayReadiness } from '../../../../features/today/TodayProvider';
import { PlannedCard } from '../../../../features/strength/cards';
import { aboutLine, plannedNote, sessionLastDone } from '../../../../features/strength/words';
import { plannedFrom } from '../../../../features/strength/planned';
import { useStrength } from '../../../../features/strength/StrengthProvider';
import { replacedBy } from '../../../../features/watch/apply';
import { sendProposal, skipProposal, unwatchProposal } from '../../../../features/watch/proposals';
import { useWatch } from '../../../../features/watch/WatchProvider';
import { useFlags } from '../../../../flags/FlagsProvider';
import { Screen } from '../../../../ui/Screen';
import { MIN_TOUCH } from '../../../../ui/Button';
import { Text } from '../../../../ui/Text';

const dayLabel = (iso: string) => `${DAYS[weekday(iso)]} ${parseDate(iso).d}`;

export default function SessionScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const plan = usePlan();
  const watch = useWatch();
  const { flags } = useFlags();
  const router = useRouter();
  const focused = useIsFocused();
  const [step, setStep] = useState(0);
  const lifting = useStrength();
  // After Easier / Harder went through, the plan fetched next has the new version under a new
  // id: this screen follows it there rather than saying the session has gone.
  const session = plan.shown ? findSession(plan.shown, id) ?? replacedBy(plan.shown, watch.ops, id) : null;
  const readiness = useTodayReadiness(session?.date);
  const sid = session?.id ?? id;
  const op = watch.opFor(sid);
  // run_purpose_seen: once for each session opened, not per render, and not for one already run.
  const purposeLabel = session?.done ? null : session?.detail?.purposeLabel;
  useEffect(() => { if (purposeLabel) track('run_purpose_seen', { kind: purposeLabel }); }, [id, purposeLabel]);
  const confirm = (p: Parameters<typeof watch.stage>[0]) => { watch.stage(p); router.push({ pathname: '/watch/confirm', params: { id: p.id } }); };
  // New targets, once sent, are what's on the watch: the steps go back to as planned.
  useEffect(() => { if (op?.batch.startsWith('adjust:')) setStep(0); }, [op?.batch]);
  // One Easier / Harder at a time: while one is sending or waiting to retry, and once it's through
  // until the plan has the server's new version (a new id, not adjustable), there's no second
  // one to send. A refusal ends it, and the row comes back.
  const adjusting = watch.ops.some((o) => o.sessionId === sid && o.batch.startsWith('adjust:')
    && (o.state !== 'failed' || o.nextAttemptAt != null));

  // The editor holds the sessions it can give back exactly: a running session whose workout (as Garmin has it)
  // fits its shape. Not a recorded run, a rest day, strength, or one the server sent no steps for.
  const basis = plan.shown?.basis ?? null;
  const editable = !!session && !session.done && session.type !== 'rest' && session.type !== 'strength' && !!session.detail?.workout
    && fromWorkout(session.detail.workout, basis ? efforts(basis.raceKm, basis.raceSeconds) : defaultEfforts(), session.type) != null;

  if (!session) {
    return <Screen testID="session-missing"><Text variant="t15" tone="muted">This session isn’t in your plan any more.</Text></Screen>;
  }
  // Strength logged on this phone: the workout, not the plan of it (Today's week strip and an old link come here by the session's id).
  if (session.loggedId && focused) return <Redirect href={{ pathname: '/plan/strength/[id]', params: { id: session.loggedId } }} />;
  const planned = session.done ? null : plannedFrom(session, lifting.saved);
  const strength = planned?.exercises.length ? {
    about: [aboutLine(planned, lifting.saved, lifting.settings.defaultRest), sessionLastDone(lifting.saved, planned.title)].filter(Boolean).join(' · '),
    list: <PlannedCard p={planned} saved={lifting.saved} unit={lifting.unit} />,
    note: plannedNote(planned, lifting.saved, lifting.settings.defaultRest),
    // Only ever one workout in progress: with one open, this goes back to it.
    startLabel: lifting.active ? 'Resume workout' : 'Start workout',
    onStart: () => { lifting.start(planned); router.push('/strength'); },
  } : null;
  return (
    <>
      {/* Edit opens the builder with the session in it; saving replaces it. No other top-right action. */}
      <Stack.Screen options={{ headerRight: editable ? () => (
        <Pressable accessibilityRole="button" onPress={() => router.push({ pathname: '/plan/builder', params: { id: sid } })}
          style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, alignItems: 'center', justifyContent: 'center' }}>
          <Text variant="t15">Edit</Text>
        </Pressable>
      ) : undefined }} />
      <SessionDetailView
        session={session}
        basis={plan.shown!.basis}
        coach={flags.coach_enabled}
        step={flags.session_adjust ? step : 0}
        onStep={setStep}
        adjust={flags.session_adjust}
        adjusting={adjusting}
        device={watch.connection.device}
        error={op?.state === 'failed' ? op.error : null}
        retrying={op?.state === 'failed' && op.nextAttemptAt != null}
        readiness={readiness}
        brand={focused}
        strength={strength}
        actions={{
          send: () => {
            const pace = session.detail?.steps.some((s) => (s.kind === 'repeat' ? s.steps : [s]).some((r) => r.target.kind === 'pace'));
            confirm(sendProposal(session, step, pace ? 'pace /km' : 'as planned'));
          },
          resend: () => watch.ops.filter((o) => o.sessionId === sid && o.state === 'failed').forEach((o) => watch.resend(o.id)),
          remove: () => confirm(unwatchProposal([session])),
          trouble: () => router.push('/you/trouble'),
          ask: () => router.push({ pathname: '/coach', params: { session: sid, label: `${dayLabel(session.date)} · ${session.title}`, entry: 'plan' } }),
          share: () => router.push({ pathname: '/plan/share', params: { id: sid, source: 'session' } }),
          move: () => router.push({ pathname: '/plan/move', params: { id: sid } }),
          not100: () => router.push({ pathname: '/plan/not100', params: { id: sid } }),
          swap: () => router.push({ pathname: '/plan/move', params: { id: sid, mode: 'swap' } }),
          skip: () => {
            const p = skipProposal(session);
            watch.stage(p);
            router.push({ pathname: '/plan/new-week', params: { id: p.id } });
          },
        }}
      />
    </>
  );
}
