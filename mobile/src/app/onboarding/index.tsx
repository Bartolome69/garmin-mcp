import { useIsFocused, useRouter } from 'expo-router';
import { useState } from 'react';

import { accessToken } from '../../api/client';
import { useSignIn } from '../../api/useSignIn';
import { useOnboarding } from '../../features/onboarding/OnboardingProvider';
import { Welcome } from '../../features/onboarding/views';

// Sign in is Daash's own sign-in, with Garmin's behind it (api/auth.ts): connecting is the
// account. A runner who signs in has an account (and maybe a plan) already, so once the
// app has its tokens back the phone is onboarded and goes to Today; a runner with no plan
// yet finds "Create a plan" on Plan. "I've signed in" stays as a fallback, for a sign-in
// that finished in the browser while the app wasn't listening.
export default function WelcomeScreen() {
  const router = useRouter();
  const focused = useIsFocused();
  const ob = useOnboarding();
  const auth = useSignIn();
  const [problem, setProblem] = useState<string | null>(null);
  const [asked, setAsked] = useState(false);
  const toToday = async () => { await ob.finish(); router.replace('/today'); };
  const signedIn = async () => {
    const token = await accessToken().catch(() => null);
    if (!token) { setProblem('Not signed in yet. Tap Sign in to try again.'); return; }
    setProblem(null);
    await toToday();
  };
  return (
    <Welcome brand={focused} onTry={() => router.push('/onboarding/try')} onSetUp={() => router.push('/onboarding/goal')}
      onSignIn={() => { setAsked(true); setProblem(null); void auth.start({ back: '/today', after: toToday }); }}
      signingIn={asked && (auth.busy || !!auth.problem || !!problem)} signInProblem={problem ?? auth.problem} onSignedIn={signedIn} />
  );
}
