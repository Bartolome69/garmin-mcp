// Before the first message (Dec 20, Apple guideline 5.1.2(i)): what the Coach sends to its AI and to whom, with Agree
// and Not now. Agree keeps the yes on the server, then sends the message that was waiting; Not now (or swiping the
// sheet away) sends nothing and keeps nothing.
import { useRouter } from 'expo-router';
import { useEffect, useRef, useState } from 'react';

import { useCoach } from '../../../features/coach/CoachProvider';
import { ConsentSheet } from '../../../features/coach/Sheets';

export default function CoachConsent() {
  const coach = useCoach();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const answered = useRef(false);
  // Swiped away: the same as Not now.
  useEffect(() => () => { if (!answered.current) coach.notNow(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!coach.consent) return null;
  const agree = async () => {
    setBusy(true);
    setError(null);
    try {
      await coach.agree();
      answered.current = true;
      router.back();
    } catch {
      setBusy(false);
      setError('Couldn’t save that. Check your connection and try again.');
    }
  };
  return <ConsentSheet consent={coach.consent} busy={busy} error={error}
    onAgree={() => { void agree(); }} onNotNow={() => { answered.current = true; coach.notNow(); router.back(); }} />;
}
