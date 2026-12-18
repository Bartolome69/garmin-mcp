// A link to the web app opened here (+native-intent.tsx turned it into /link?to=…&code=…): Open in
// Daash on a chat card, the app line in a chat, the welcome emails' buttons. The code signs this
// phone in as the person the link was for, with nothing to type (api/handoff.ts), then the app goes
// to the screen the link named. Signed in already: the code is only spent, and the app goes there.
// A spent or expired code says so, with "Email me a fresh link" when the server can send one, and
// the usual sign-in.
import { useLocalSearchParams, useRouter, type Href } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { View } from 'react-native';

import { accessToken } from '../api/client';
import { allowedTo, askFreshLink, redeemHandoff, type AppLink, type HandoffAnswer } from '../api/handoff';
import { setTokens } from '../api/tokens';
import { useDb } from '../db/DbContext';
import { kv } from '../db/kv';
import { ONBOARDED_KEY } from '../features/onboarding/OnboardingProvider';
import { useTheme } from '../theme/ThemeProvider';
import { Button } from '../ui/Button';
import { Text } from '../ui/Text';

// The code this link is spending, shared by every instance of this screen: signing in turns sample
// data off, which starts the providers (and this screen) again under the root (ui/SessionGate.tsx).
// The new instance joins the request under way (or takes its answer) instead of spending the code
// twice. The last code is kept for the life of the process: a link opened again answers the same.
let spending: { key: string; done: Promise<HandoffAnswer> } | null = null;

/** Tests only. */
export function forgetSpending(): void {
  spending = null;
}

export default function LinkScreen() {
  const params = useLocalSearchParams<{ to?: string; code?: string; source?: string; link?: string }>();
  const router = useRouter();
  const db = useDb();
  const { colors } = useTheme();
  const [problem, setProblem] = useState<{ message: string; fresh: boolean } | null>(null);
  const [freshSaid, setFreshSaid] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const started = useRef(false);
  const to = allowedTo(typeof params.to === 'string' ? params.to : undefined);
  const code = typeof params.code === 'string' ? params.code : undefined;

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    let live = true;
    (async () => {
      const signedIn = !!(await accessToken().catch(() => null));
      if (!code) {
        // A plain link to the app (no code): open the screen, or the welcome for someone new.
        router.replace((signedIn ? to : '/') as Href);
        return;
      }
      const link: AppLink = { to, code,
        ...(typeof params.source === 'string' ? { source: params.source } : {}),
        ...(typeof params.link === 'string' ? { link: params.link } : {}) };
      const key = code;
      if (!spending || spending.key !== key) {
        spending = {
          key,
          done: (async () => {
            const answer = await redeemHandoff(link, signedIn);
            if (answer.ok && answer.tokens) {
              await setTokens(answer.tokens);
              // Someone with an account has nothing to onboard.
              if (db) await kv(db).set(ONBOARDED_KEY, true).catch(() => {});
            }
            return answer;
          })(),
        };
      }
      const answer = await spending.done;
      if (!live) return;
      // Signed in already, a spent code changes nothing: still open the screen.
      if (answer.ok || signedIn) { router.replace(to as Href); return; }
      setProblem({ message: answer.message, fresh: answer.fresh });
    })();
    return () => { live = false; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const fresh = async () => {
    if (!code || sending) return;
    setSending(true);
    const said = await askFreshLink(code);
    setFreshSaid(said.message);
    setSending(false);
  };

  return (
    <View testID="app-link" style={{ flex: 1, backgroundColor: colors.bg, padding: 24, paddingTop: 72, gap: 12 }}>
      {problem ? (
        <>
          <Text variant="t20" accessibilityRole="header">Not signed in</Text>
          <Text testID="app-link-problem" variant="t15" tone="muted">{problem.message}</Text>
          {freshSaid ? <Text testID="app-link-fresh-said" variant="t15">{freshSaid}</Text> : null}
          {problem.fresh && !freshSaid ? (
            <Button label="Email me a fresh link" kind="primary" disabled={sending} onPress={() => { void fresh(); }} />
          ) : null}
          <Button label="Sign in" kind={problem.fresh && !freshSaid ? 'secondary' : 'primary'} onPress={() => router.replace('/')} />
        </>
      ) : (
        <View accessible accessibilityLabel="Opening Daash" accessibilityLiveRegion="polite">
          <Text variant="t20">Opening Daash…</Text>
        </View>
      )}
    </View>
  );
}
