// Goal confidence: the same screen as the web app's #/confidence, from GET /app/api/v1/confidence.
import { useMemo, useState } from 'react';

import { getJson, postJson } from '../../../api/client';
import { kv } from '../../../db/kv';
import { useDb } from '../../../db/DbContext';
import { sampleData } from '../../../data/sample';
import { useResource, type Cached, type ResourceStore } from '../../../data/resource';
import { ConfidenceView } from '../../../features/progress/ConfidenceView';
import { sampleConfidence, type ConfidenceAnswer, type ConfidenceFeel } from '../../../features/progress/confidence';
import { TodayEmpty } from '../../../features/today/TodayView';
import { FailureBanner } from '../../../ui/StateViews';

export default function ConfidenceScreen() {
  const db = useDb();
  const key = 'confidence';
  const source = useMemo(() => async () => {
    if (sampleData()) return sampleConfidence();
    return getJson<ConfidenceAnswer>('/app/api/v1/confidence');
  }, []);
  const store = useMemo<ResourceStore<ConfidenceAnswer> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<ConfidenceAnswer>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined, [db]);
  const r = useResource(source, store, undefined, { key, foreground: true });
  // A goal changed here answers with the whole screen again: drawn until a later read replaces it.
  const [changed, setChanged] = useState<Cached<ConfidenceAnswer> | null>(null);
  const onTarget = async (target: string) => {
    const value = { data: await postJson<ConfidenceAnswer>('/app/api/v1/confidence/target', { target }), fetchedAt: Date.now() };
    setChanged(value);
    await store?.save(value).catch(() => {});
  };
  const answer = changed && changed.fetchedAt > (r.fetchedAt ?? 0) ? changed.data : r.data;
  // Kept on the phone too, so the answer is still there when the screen is opened again without a signal.
  const onFeel = async (said: string, why: string) => {
    const { feel } = await postJson<{ feel: ConfidenceFeel }>('/app/api/v1/confidence/feel', { answer: said, why });
    if (answer) await store?.save({ data: { ...answer, feel }, fetchedAt: Date.now() }).catch(() => {});
    return feel;
  };
  if (!answer) return <TodayEmpty error={r.error} failure={r.failure} provider={r.provider} what="goal confidence" testID="confidence" onRetry={r.refresh} />;
  return (
    <>
      <FailureBanner failure={r.failure} provider={r.provider} onSignedIn={r.refresh} />
      <ConfidenceView answer={answer} onTarget={onTarget} onFeel={onFeel} />
    </>
  );
}
