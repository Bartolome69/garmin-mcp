// Send feedback, from You. The note goes to Daash (POST /app/api/feedback), which emails it to support.
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';

import { feedbackBody, sendFeedback, type FeedbackType } from '../../../features/settings/feedback';
import { FeedbackSheet, type FeedbackStatus } from '../../../features/settings/FeedbackSheet';
import { useFlags } from '../../../flags/FlagsProvider';

export default function Feedback() {
  const router = useRouter();
  const { flags } = useFlags();
  const { from } = useLocalSearchParams<{ from?: string }>();
  const [type, setType] = useState<FeedbackType>('app');
  const [text, setText] = useState('');
  const [contactOk, setContactOk] = useState(false);
  const [status, setStatus] = useState<FeedbackStatus>('editing');
  const [error, setError] = useState<string | null>(null);

  const send = async () => {
    const body = feedbackBody({ type, text, contactOk, screen: typeof from === 'string' ? from : 'you' });
    if (!body || status === 'sending') return;
    setStatus('sending');
    setError(null);
    try {
      await sendFeedback(body);
      setStatus('sent');
    } catch (err) {
      // The note stays as typed. The server's own words for a limit or a refusal, else a plain one.
      setStatus('error');
      setError(err instanceof Error && err.message ? err.message : 'That didn’t send. Try again in a moment.');
    }
  };
  return (
    <FeedbackSheet coach={flags.coach_enabled} type={type} onType={setType} text={text} onText={setText} contactOk={contactOk} onContactOk={setContactOk}
      status={status} error={error} onSend={() => { send(); }} onDone={() => router.back()} />
  );
}
