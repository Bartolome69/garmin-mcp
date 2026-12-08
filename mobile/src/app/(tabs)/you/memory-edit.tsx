import { useLocalSearchParams, useRouter } from 'expo-router';

import { useMemory } from '../../../features/coach/MemoryProvider';
import { MemoryEditSheet } from '../../../features/coach/MemoryView';
import type { MemoryKind } from '../../../features/coach/memory';
import { useFlags } from '../../../flags/FlagsProvider';

// Add a line by hand to what the coach knows (Training preferences with the Coach off). Typed by the
// runner, so it's kept straight away (no card); the server's limits apply and its words say why not.
export default function YouMemoryEdit() {
  const { kind } = useLocalSearchParams<{ kind?: MemoryKind }>();
  const memory = useMemory();
  const { flags } = useFlags();
  const router = useRouter();
  return (
    <MemoryEditSheet coach={flags.coach_enabled} defaultKind={kind}
      onSave={async (k, text) => {
        const said = await memory.add(k, text);
        if (said.ok) { router.back(); return null; }
        return said.message;
      }}
      onCancel={() => router.back()} />
  );
}
