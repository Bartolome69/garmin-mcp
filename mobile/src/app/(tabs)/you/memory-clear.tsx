import { Redirect, useRouter } from 'expo-router';
import { useState } from 'react';

import { useMemory } from '../../../features/coach/MemoryProvider';
import { MemoryClearSheet } from '../../../features/coach/MemoryView';
import { useFlags } from '../../../flags/FlagsProvider';

// Clear memory asks first: the plan, runs and the conversation stay. It's the Coach's
// only (Training preferences have no Clear), so with the Coach off it isn't there.
// The server's list is cleared; one it couldn't clear stays, and the sheet says so.
export default function YouMemoryClear() {
  const memory = useMemory();
  const router = useRouter();
  const { flags } = useFlags();
  const [failed, setFailed] = useState(false);
  if (!flags.coach_enabled) return <Redirect href="/you/memory" />;
  return <MemoryClearSheet failed={failed} onClear={() => { memory.clear().then((ok) => (ok ? router.back() : setFailed(true))); }} onKeep={() => router.back()} />;
}
