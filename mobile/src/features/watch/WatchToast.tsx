// "Changed your mind? · Remove from watch", once, after a send went through. It
// leads to the remove confirm for what that send put on the watch. After a move, at once:
// "Moved to Tue. · Undo", which moves it straight back. It goes by itself after
// 8 seconds, except with a screen reader on, and at once if the move didn't go (it snapped back).
import { useRouter } from 'expo-router';
import { useEffect } from 'react';

import { useScreenReader } from '../../ui/motion';
import { DAYS, weekday } from '../../domain/format';
import { moveBackProposal, unwatchProposal } from './proposals';
import { rolledBack } from './queue';
import { SendToast } from './Sheets';
import { useWatch } from './WatchProvider';

export const TOAST_MS = 8000;

export function WatchToast() {
  const watch = useWatch();
  const router = useRouter();
  const toast = watch.toast;
  // With VoiceOver or TalkBack on it stays until dismissed: 8 seconds isn't enough to reach it.
  const screenReader = useScreenReader();
  useEffect(() => {
    if (!toast || screenReader) return;
    const t = setTimeout(watch.dismissToast, TOAST_MS);
    return () => clearTimeout(t);
  }, [toast, screenReader]); // eslint-disable-line react-hooks/exhaustive-deps
  const back = !!toast && rolledBack(watch.ops, toast.batch);
  useEffect(() => { if (back) watch.dismissToast(); }, [back]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!toast || back) return null;
  const mine = watch.ops.filter((o) => o.batch === toast.batch);
  const undo = toast.batch.startsWith('move:') ? moveBackProposal(mine) : null;
  if (undo) {
    const to = mine.find((o) => o.kind === 'add')!.date;
    return (
      <SendToast words={`Moved to ${DAYS[weekday(to)]}.`} action="Undo" actionID="toast-undo"
        onDismiss={watch.dismissToast}
        onRemove={() => {
          watch.dismissToast();
          watch.stage(undo);
          watch.confirm(undo.id);
        }}
      />
    );
  }
  const put = watch.ops.filter((o) => o.batch === toast.batch && o.kind !== 'remove' && o.after).map((o) => o.after!);
  return (
    <SendToast
      onDismiss={watch.dismissToast}
      onRemove={() => {
        watch.dismissToast();
        const p = unwatchProposal(put, toast.batch);
        watch.stage(p);
        router.push({ pathname: '/watch/confirm', params: { id: p.id } });
      }}
    />
  );
}
