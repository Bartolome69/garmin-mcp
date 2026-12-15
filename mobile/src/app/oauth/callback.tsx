// daash://oauth/callback, where Daash's sign-in comes back to (api/auth.ts).
//
// Usually the sign-in that opened the browser is still waiting in this process and finishes
// itself, and this screen is never shown (+native-intent.tsx keeps the router where it is).
// If Android stopped the app while the browser was open, the link starts it again here: the
// sign-in finishes from what was kept in SecureStore, then the app goes back to the step
// that asked (onboarding keeps its answers on the phone), or to Today.
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';

import { track } from '../../analytics/analytics';
import { finishSignIn, pendingSignIn, signInPending, SIGN_IN_WORDS, type SignInResult } from '../../api/auth';
import { form, REDIRECT_URI } from '../../api/base';
import { useDb } from '../../db/DbContext';
import { kv } from '../../db/kv';
import { ONBOARDED_KEY } from '../../features/onboarding/OnboardingProvider';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Text } from '../../ui/Text';

/** Where a finished sign-in may go: only the screens that start one. */
const BACK = ['/today', '/onboarding/paces', '/onboarding/reveal', '/you/connections'];

export function backTo(back: string | undefined): string {
  return back && BACK.includes(back) ? back : '/';
}

// The sign-in this link is finishing, shared by every instance of this screen: signing in turns the
// sample off, which starts the app's providers again under the root (ui/SessionGate.tsx), and the screen
// with them. The new instance joins the exchange under way instead of starting a second one (a code
// works once), and takes the runner on.
let finishing: { key: string; done: Promise<{ answer: SignInResult; back: string }> } | null = null;

export default function OAuthCallback() {
  const params = useLocalSearchParams<{ code?: string; state?: string; error?: string }>();
  const router = useRouter();
  const db = useDb();
  const { colors } = useTheme();
  const [problem, setProblem] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    let live = true;
    (async () => {
      // The sign-in in this process finishes itself: just go back to where it started.
      if (signInPending()) {
        if (router.canGoBack()) router.back(); else router.replace('/');
        return;
      }
      const fields: Record<string, string> = {};
      for (const k of ['code', 'state', 'error'] as const) if (typeof params[k] === 'string') fields[k] = params[k] as string;
      const key = JSON.stringify(fields);
      if (!finishing || finishing.key !== key) {
        finishing = {
          key,
          done: (async () => {
            const pending = await pendingSignIn();
            const answer = await finishSignIn(`${REDIRECT_URI}?${form(fields)}`);
            // Android restarted the app to finish: the sign-in's answer, which the process that started it never saw.
            track('native_signin_result', { result: answer });
            return { answer, back: backTo(pending?.back) };
          })(),
        };
      }
      const { answer, back } = await finishing.done;
      if (!live) return;
      finishing = null;
      if (answer !== 'ok') { setProblem(SIGN_IN_WORDS[answer]); return; }
      // Signing in from the welcome is the account: the phone is onboarded.
      if (back === '/today' && db) await kv(db).set(ONBOARDED_KEY, true).catch(() => {});
      router.replace(back as Href);
    })();
    return () => { live = false; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <View testID="oauth-callback" style={{ flex: 1, backgroundColor: colors.bg, padding: 24, paddingTop: 72, gap: 12 }}>
      {problem ? (
        <>
          <Text variant="t20" accessibilityRole="header">Not signed in</Text>
          <Text testID="oauth-problem" variant="t15" tone="muted">{problem}</Text>
          <Button label="Continue" kind="primary" onPress={() => router.replace('/')} />
        </>
      ) : (
        <View accessible accessibilityLabel="Signing you in" accessibilityLiveRegion="polite">
          <Text variant="t20">Signing you in…</Text>
        </View>
      )}
    </View>
  );
}
