// A screen's Sign in / Connect Garmin / Reconnect button: runs Daash's sign-in (api/auth.ts),
// says what went wrong in a line when it didn't finish, and carries on (`after`) when it did.
import { useCallback, useEffect, useRef, useState } from 'react';

import { signIn, SIGN_IN_WORDS, type SignInResult } from './auth';

export type SignInStart = (opts?: { back?: string; after?: () => void | Promise<void> }) => Promise<SignInResult>;

export function useSignIn(): { busy: boolean; problem: string | null; start: SignInStart; clear: () => void } {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const live = useRef(true);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  const start = useCallback<SignInStart>(async (opts = {}) => {
    setBusy(true);
    setProblem(null);
    const r = await signIn({ back: opts.back });
    if (live.current) {
      setBusy(false);
      setProblem(r === 'ok' ? null : SIGN_IN_WORDS[r]);
    }
    if (r === 'ok') await opts.after?.();
    return r;
  }, []);
  const clear = useCallback(() => setProblem(null), []);
  return { busy, problem, start, clear };
}
