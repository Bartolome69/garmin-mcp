// The workout editor, from Plan's "New workout" (the iOS button, the Android FAB), from a
// session's Edit (its workout opens in the editor; saving replaces it) and from a workout the
// Coach proposed (?coach=<message id>: the same editor when it can hold it, else the steps
// listed as they are). Cancel on the left on iOS, the back arrow on Android, and no top-right
// action (build prompt, section 5.7). Save and send stages the change and opens the watch
// confirm, which lists exactly the steps Garmin receives; once it's confirmed the editor closes.
import { Stack, useIsFocused, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { Platform, Pressable } from 'react-native';

import { TEMPLATES } from '../../../features/builder/editor';
import { EditorView } from '../../../features/builder/EditorView';
import { buildProposal } from '../../../features/builder/model';
import { useEditor } from '../../../features/builder/useEditor';
import { useCoachOptional } from '../../../features/coach/CoachProvider';
import { findSession } from '../../../features/plan/model';
import { usePlan } from '../../../features/plan/PlanProvider';
import { useWatch } from '../../../features/watch/WatchProvider';
import { useFlags } from '../../../flags/FlagsProvider';
import { MIN_TOUCH } from '../../../ui/Button';
import { Text } from '../../../ui/Text';
import { localToday } from '../../../data/today';

export default function BuilderScreen() {
  const { id, coach: coachId, start } = useLocalSearchParams<{ id?: string; coach?: string; start?: string }>();
  const plan = usePlan();
  const watch = useWatch();
  const coach = useCoachOptional();
  const { flags } = useFlags();
  const router = useRouter();
  const focused = useIsFocused();
  const vm = plan.shown;
  const replacing = id && vm ? findSession(vm, id) : null;
  const message = coachId ? coach?.messages.find((m) => m.id === coachId) ?? null : null;
  const ed = useEditor({
    vm, today: vm?.today ?? localToday(), replacing, ops: watch.ops,
    // ?start=intervals opens on that type's template (a link from Today or a test), else the types are shown first.
    start: TEMPLATES.find((k) => k === start) ?? null,
    review: message?.workout ? { workout: message.workout, date: message.date ?? null } : null,
  });
  const [submitted, setSubmitted] = useState<string | null>(null);
  const closed = useRef(false);

  // Confirmed: the change is in the watch queue, so the editor's job is done.
  useEffect(() => {
    if (!submitted || closed.current) return;
    if (watch.ops.some((o) => o.batch.startsWith(`${submitted}@`))) { closed.current = true; router.back(); }
  }, [submitted, watch.ops, router]);

  const save = () => {
    const built = ed.save();
    if (!built) return;
    const p = buildProposal(built, { id: `built-${Date.now().toString(36)}`, date: ed.day, replacing });
    watch.stage(p);
    setSubmitted(p.id);
    // The Coach's card follows this proposal through the watch queue, and is settled once Garmin has it.
    if (message) coach?.linkProposal(message.id, p.id);
    router.push({ pathname: '/watch/confirm', params: { id: p.id } });
  };

  return (
    <>
      <Stack.Screen options={{
        title: replacing ? 'Edit workout' : 'New workout',
        ...(Platform.OS === 'ios' ? {
          headerBackVisible: false,
          headerLeft: () => (
            <Pressable accessibilityRole="button" onPress={() => router.back()}
              style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, justifyContent: 'center' }}>
              <Text variant="t15">Cancel</Text>
            </Pressable>
          ),
        } : {}),
      }} />
      <EditorView
        ed={ed}
        coach={flags.coach_enabled}
        onAskCoach={() => router.push({ pathname: '/coach', params: { draft: 'Make me a workout: ', entry: 'plan' } })}
        onSave={save}
        brand={focused}
      />
    </>
  );
}
