import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';

import { useMemory } from '../../../features/coach/MemoryProvider';
import { MemoryEditSheet } from '../../../features/coach/MemoryView';
import type { MemoryKind } from '../../../features/coach/memory';
import { useFlags } from '../../../flags/FlagsProvider';

// Add a line by hand to what the coach knows (Training preferences with the Coach off), or edit the one
// named by `id`. Typed by the runner, so it's kept straight away (no card); the server's limits apply and its words say why not.
export default function YouMemoryEdit() {
  const { kind, id, text: start } = useLocalSearchParams<{ kind?: MemoryKind; id?: string; text?: string }>();
  const memory = useMemory();
  const { flags } = useFlags();
  const router = useRouter();
  // The line as it was when the sheet opened: a refresh behind it never changes what is being typed.
  const [line] = useState(() => (id ? memory.lines?.find((l) => l.id === id) ?? null : null));
  return (
    <MemoryEditSheet coach={flags.coach_enabled} line={line} defaultKind={kind} defaultText={start}
      onSave={async (k, text) => {
        const said = line ? await memory.change(line.id, k, text) : await memory.add(k, text);
        if (said.ok) { router.back(); return null; }
        return said.message;
      }}
      onCancel={() => router.back()} />
  );
}
