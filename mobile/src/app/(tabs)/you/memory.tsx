import { Stack, useIsFocused, useRouter } from 'expo-router';
import { useEffect } from 'react';

import { useMemory } from '../../../features/coach/MemoryProvider';
import { MemoryView } from '../../../features/coach/MemoryView';
import { useFlags } from '../../../flags/FlagsProvider';
import { useScreenInsets } from '../../../ui/safeArea';

// What the coach knows (Coach on) or Training preferences (Coach off): the same lines, the server's
// (build prompt, section 5.11; one screen since Dec 6). Read again each time it opens.
export default function YouMemory() {
  const memory = useMemory();
  const { flags } = useFlags();
  const router = useRouter();
  const focused = useIsFocused();
  const coach = flags.coach_enabled;
  const insets = useScreenInsets();
  const { refresh, refreshPlan } = memory;
  useEffect(() => { if (focused) refresh(); }, [focused, refresh]);
  useEffect(() => { if (focused) refreshPlan(); }, [focused, refreshPlan]);
  return (
    <>
      <Stack.Screen options={{ title: coach ? 'What the coach knows' : 'Training preferences' }} />
      <MemoryView bottomInset={insets.bottom} lines={memory.lines} failed={memory.failed} left={memory.left} plan={memory.plan} coach={coach} actions={{
        openPlan: () => router.navigate('/plan'),
        // The same words saved again: today's date, so it isn't asked about for another four weeks.
        keep: (line) => { memory.change(line.id, null, line.text); },
        example: (kind, text) => router.push({ pathname: '/you/memory-edit', params: { kind, text } }),
        edit: (id) => router.push({ pathname: '/you/memory-edit', params: { id } }),
        forget: (id) => { memory.forget(id); },
        forgetLeft: (id) => { memory.forgetLeft(id); },
        add: () => router.push('/you/memory-edit'),
        clear: () => router.push('/you/memory-clear'),
      }} />
    </>
  );
}
