// Steps 2 to 7 of the plan builder, and the page that says to get something looked at first. What each draws is in
// features/planBuilder; here is where its buttons go.
import { Redirect, useFocusEffect, useIsFocused, useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Linking } from 'react-native';

import { useBuild, useLeaveBuild } from '../../features/planBuilder/BuildProvider';
import { goalRace, removeRace, restoreRace, setDays, setInjury, setTier, stepNumber, STEPS, toggleOut, twoGoals, type PlanAnswer, type Preview, type StepId } from '../../features/planBuilder/model';
import { Caution, StepFrame } from '../../features/planBuilder/parts';
import { PreviewStep } from '../../features/planBuilder/preview';
import { sendLine } from '../../features/planBuilder/sendWords';
import { AmountStep, calendarName, DaysStep, GoalStep, InjuryStep, RacesStep, StyleStep } from '../../features/planBuilder/steps';
import { onGarmin } from '../../features/source';
import { Button } from '../../ui/Button';
import { LoadState, Skeleton } from '../../ui/StateViews';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';

const PHYSIO = 'https://www.csp.org.uk/public-patient/find-physio';

export default function BuildStep() {
  const { step: raw } = useLocalSearchParams<{ step: string }>();
  const step = raw as StepId;
  const b = useBuild();
  const router = useRouter();
  const leave = useLeaveBuild();
  // Behind an open sheet, or another step, its button loses its fill.
  const brand = useIsFocused();
  const [said, setSaid] = useState<string | null>(null);
  const { enter } = b;
  const known = (STEPS as readonly string[]).includes(step) && step !== '1';
  const ready = !!b.answers && known;
  useFocusEffect(useCallback(() => { if (ready) enter(step); }, [ready, step, enter]));
  // From the Coach, with a race it couldn't place on a day: Add a race opens with what is known.
  const { coachRace } = b;
  useEffect(() => { if (ready && step === '2' && coachRace) router.push('/build/race'); }, [ready, step, coachRace, router]);

  if (!known || b.closed) return <Redirect href="/build" />;
  const { answers: a, inputs: i, plan: p } = b;
  if (!a || !i) return <LoadState what="your running" failure={b.failure?.kind ?? null} error={b.failure?.message ?? null} provider={b.failure?.provider} onRetry={b.retry} testID="build-step" />;

  const go = (s: StepId) => { setSaid(null); router.push(`/build/${s}`); };
  const goal = goalRace(a, i);
  const start = p.start ?? null;
  const pickStart = () => router.push('/build/start');
  const n = stepNumber(step);
  // Opened again from the plan: one press back to it, whatever else was changed.
  const back = a.reached >= 7 && step !== '7' && step !== 'hurt'
    ? <TextLink testID="build-back-to-plan" label="Back to your plan" onPress={() => go('7')} style={{ alignSelf: 'center' }} /> : null;
  const next = (to: StepId, label = 'Continue', disabled = false) => (
    <>
      {said ? <Text testID="build-said" variant="t12" tone="warn" accessibilityLiveRegion="polite">{said}</Text> : null}
      <Button label={label} kind="inverse" brand={brand} disabled={disabled} onPress={() => go(to)} />
      {back}
    </>
  );
  const trouble = b.problem ? (
    <Caution testID="build-problem" action={<Button label="Try again" onPress={() => enter(step)} />}>{b.problem}</Caution>
  ) : null;
  const frame = (title: string, sub: string | undefined, body: ReactNode, footer?: ReactNode) => (
    <StepFrame testID={`build-${step}`} n={n} title={title} sub={sub} footer={footer}>{body}</StepFrame>
  );

  switch (step) {
    case '2': {
      const blocked = !!goal && !!(p.race_note || p.too_close);
      return frame('Your races', a.races.length ? `From ${calendarName()}. Mark one A: that’s the goal.` : a.removed ? 'No races in this plan. Add one, or pick a goal.' : `Nothing on ${calendarName()} in the next 6 months. Add one, or pick a goal.`,
        <>
          <RacesStep a={a} i={i} p={p} onTier={(id, t) => b.change(setTier(a, i, id, t), true)}
            onRemove={(id) => { b.did('remove race'); b.change(removeRace(a, i, id), true); }} onRestore={() => b.change(restoreRace(a, i), true)} onAdd={() => router.push('/build/race')}
            onGoal={(time) => b.change({ ...a, goal_time: time }, true)} onNoRace={() => { b.change({ ...a, open: true }); go('2c'); }} />
          {trouble}
        </>,
        next(goal ? '3' : '2c', twoGoals(a) ? 'Continue anyway' : 'Looks right', blocked));
    }
    case '2c':
      return frame('No race? Pick a goal', 'The plan runs 12 weeks, then you can plan the next.',
        <GoalStep a={a} onGoal={(g) => b.change({ ...a, open: true, open_goal: g })} onDist={(d) => b.change({ ...a, open: true, open_distance: d })} />, next('3'));
    case '3':
      return frame('Which days work', i.none ? 'Pick what fits your week.' : 'Filled in from the days you’ve run lately.',
        <>
          <DaysStep a={a} i={i} start={start} onStart={pickStart} onDays={(d) => { setSaid(null); b.change(setDays(a, d)); }} onLong={(d) => b.change({ ...a, long_day: d })}
            onOut={(d) => {
              const to = toggleOut(a, d);
              setSaid(to ? null : 'That leaves fewer days than you want to run. Pick fewer days first.');
              if (to) b.change(to);
            }} />
          {trouble}
        </>, next('4', 'Looks right'));
    case '4':
      return frame('How much to build', `You’re running ${a.avg_km} km a week. The line shows each option from now to its peak.`,
        trouble ?? <AmountStep a={a} p={p} onAmount={(v) => b.change({ ...a, amount: v })} />, next('5', 'Continue', !!b.problem || !p.amounts?.length));
    case '5':
      return frame('Anything hurting?', 'The plan builds more gently if something’s not right.',
        <InjuryStep a={a} onInjury={(v) => b.change(setInjury(a, v))} />, next(a.injury === 'hurts' ? 'hurt' : '6'));
    case '6':
      return frame('How you like to train', 'All of these get you there. They differ in how hard the hard days are.',
        <>
          <StyleStep a={a} i={i} p={p} onStyle={(s) => b.change({ ...a, style: s }, s === 'pick')} />
          {trouble}
        </>, next('7'));
    case 'hurt':
      return frame('Get it looked at first', 'A plan won’t help while something hurts. See a physio or your GP, and come back when you can run easy without pain. Your answers are saved.',
        null,
        <>
          <Button label="Find a physio near you" accessibilityHint="Opens the Chartered Society of Physiotherapy" onPress={() => { Linking.openURL(PHYSIO).catch(() => {}); }} />
          <Button label="Done for now" kind="inverse" brand={brand} onPress={leave} />
        </>);
    default: {
      const pv = p.preview;
      if (!pv) return trouble ? frame('Your plan', undefined, trouble) : <Skeleton testID="build-7-loading" label="Working out your plan" blocks={[90, 260, 200]} />;
      const waits = !!p.elsewhere && !b.existing;
      const send = async () => {
        const why = await b.send(false);
        setSaid(why);
        if (!why) router.push('/build/send');
      };
      const does = sendLine(p, { replacing: b.replace, existing: b.existing, where: onGarmin() ? 'your Garmin' : calendarName() });
      return frame(pv.title, pv.sub,
        <PreviewStep a={a} p={p as PlanAnswer & { preview: Preview }} start={start} replacing={b.replace} existing={b.existing} adult={b.adult}
          onStart={pickStart} onExisting={b.setExisting} onAdult={b.setAdult} onWeek={() => b.did('chart', {}, true)}
          // Back to the step already in the stack, so the way forward from it is the usual one.
          onJump={(s) => { b.did('why', { to: s }); router.dismissTo(s === '1' ? '/build' : `/build/${s}`); }} />,
        <>
          {said ? <Text testID="build-said" variant="t12" tone="warn" accessibilityLiveRegion="polite">{said}</Text> : null}
          {does ? <Text testID="build-does" variant="t15" style={{ textAlign: 'center' }}>{does}</Text> : null}
          <Button accessibilityHint={does ?? undefined} label={b.sending ? 'Starting…' : b.replace && p.replacing ? 'Replace my plan' : onGarmin() ? 'Put it on my Garmin' : 'Put it on my calendar'} kind="primary" brand={brand}
            disabled={!b.adult || waits || b.sending || b.asking || !!b.problem} onPress={() => { void send(); }} />
          <Text variant="t12" tone="muted" style={{ textAlign: 'center' }}>
            {!b.adult ? 'Tick “I’m 18 or over” above to send it.' : waits ? 'Say above what to do with the runs already there.' : 'Nothing goes to your watch until you tap this.'}
          </Text>
        </>);
    }
  }
}
