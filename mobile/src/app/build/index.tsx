// The builder opens here: what it was opened with, then step 1, the runner's own numbers. From (`from`) Today,
// Plan, Change this plan (`replace=1`: in place of the plan running now) or the Coach (`coach=1`, with the race as
// far as the message named it), or Today's race card (`race`, the calendar race's key). A server without the builder answers 404: the shorter first-run steps are used.
import { Redirect, Stack, useFocusEffect, useIsFocused, useLocalSearchParams, useRouter } from 'expo-router';
import { useCallback, useEffect } from 'react';
import { Pressable, View } from 'react-native';

import { useBuild, useLeaveBuild, type OpenWith } from '../../features/planBuilder/BuildProvider';
import { StepFrame } from '../../features/planBuilder/parts';
import { calendarName, RunningStep } from '../../features/planBuilder/steps';
import { DISTS, stepNumber } from '../../features/planBuilder/model';
import { assistantNote } from '../../features/planBuilder/sendWords';
import { sourceName } from '../../features/source';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { LoadState } from '../../ui/StateViews';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';

export default function BuildStart() {
  const params = useLocalSearchParams<OpenWith>();
  const b = useBuild();
  const router = useRouter();
  const leave = useLeaveBuild();
  // Behind an open sheet, or another step, its button loses its fill.
  const brand = useIsFocused();
  const { open, enter } = b;
  const { from, replace, coach, dist, date, month, name, race } = params;
  useEffect(() => { open({ from, replace, coach, dist, date, month, name, race }); }, [open, from, replace, coach, dist, date, month, name, race]);
  const ready = !!b.answers;
  useFocusEffect(useCallback(() => { if (ready) enter('1'); }, [ready, enter]));

  if (b.closed) {
    return <Redirect href={{ pathname: '/onboarding/goal', params: { from: 'plan', ...(coach === '1' ? { coach, race_name: name, race_km: DISTS.find((d) => d.key === dist)?.km.toString(), race_date: date } : {}) } }} />;
  }
  const cancel = (
    <Stack.Screen options={{ headerLeft: () => (
      <Pressable testID="build-cancel" accessibilityRole="button" onPress={leave} style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, justifyContent: 'center' }}>
        <Text variant="t15">Cancel</Text>
      </Pressable>
    ) }} />
  );
  const { answers: a, inputs: i } = b;
  if (!a || !i) {
    return (
      <>
        {cancel}
        <LoadState what="your running" failure={b.failure?.kind ?? null} error={b.failure?.message ?? null} provider={b.failure?.provider} onRetry={b.retry} testID="build" />
      </>
    );
  }
  const typing = !!i.none && !(a.avg_km > 0);
  const edit = () => router.push('/build/numbers');
  return (
    <>
      {cancel}
      <StepFrame testID="build-1" n={stepNumber('1')} title="Your running lately"
        sub={i.none ? `${sourceName()} hasn’t sent any running from you yet. Set your usual week and the plan starts from there.` : `From ${sourceName()}, last 4 weeks. Change anything that looks off.`}
        footer={typing ? <Button label="Set my numbers" kind="inverse" brand={brand} onPress={edit} /> : (
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            <Button label="Change" onPress={edit} style={{ flexGrow: 1 }} />
            <Button label="Looks right" kind="inverse" brand={brand} onPress={() => router.push('/build/2')} style={{ flexGrow: 2 }} />
          </View>
        )}>
        {b.resumed && a.reached > 2 ? (
          <TextLink testID="build-resume" label={a.reached >= 7 ? 'Back to your plan' : `Carry on from step ${a.reached}`} onPress={() => { b.did('jump', { to: String(a.reached) }); router.push(`/build/${a.reached}`); }} />
        ) : null}
        {a.reached >= 2 ? <TextLink testID="build-start-again" label="Start again" chevron={false} hint="Clears your answers so far" onPress={b.startAgain} /> : null}
        <RunningStep a={a} i={i} onEdit={edit} />
        <Text testID="build-assistant" variant="t12" tone="muted">{assistantNote(calendarName())}</Text>
      </StepFrame>
    </>
  );
}
