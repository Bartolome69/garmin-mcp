// Life happened (build prompt, section 5.4): a reason and since when, then the new week. Its foot holds Remove this
// plan when the server can remove it (the owner's answer 5): a destructive confirm saying exactly what goes, then
// the plan removed, Plan showing its no-plan state; a failure says so, with Try again.
import { useRouter } from 'expo-router';
import { useState } from 'react';
import { Alert } from 'react-native';

import { ApiError } from '../../../api/errors';
import { localToday } from '../../../data/today';
import { usePlan } from '../../../features/plan/PlanProvider';
import { cannotRemoveWords, removeConfirmWords, removeFailedWords } from '../../../features/plan/removePlan';
import { LifeSheet } from '../../../features/watch/Sheets';
import { useWatch } from '../../../features/watch/WatchProvider';
import { ConfirmDialog, useDialog } from '../../../ui/ConfirmDialog';
import { announce } from '../../../ui/motion';

export default function LifeHappened() {
  const plan = usePlan();
  const watch = useWatch();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(false);
  const { ask, dialog, close } = useDialog();
  const today = plan.shown?.today ?? localToday();
  const support = plan.removal.support;
  const preview = support.state === 'ready' && support.preview.removable ? support.preview : null;

  const remove = async () => {
    setRemoving(true);
    try {
      const result = await plan.removal.remove();
      if (result.removed && result.partial) {
        ask({ title: 'Not all of the plan was removed', message: result.message,
          buttons: [{ text: 'Not now', style: 'cancel' }, { text: 'Try again', onPress: () => { void remove(); } }] });
      } else if (result.removed || result.reason === 'none') {
        announce('Plan removed. Your recorded runs stay.');
        router.back();
      } else {
        // Nothing of Daash's to remove (a plan made in Garmin Connect): said, nothing changed.
        ask({ title: 'Nothing was removed', message: result.message, buttons: [{ text: 'OK', style: 'cancel' }] });
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        plan.removal.unsupported();
        ask({ title: 'Nothing was removed', message: 'This server can’t remove plans yet.', buttons: [{ text: 'OK', style: 'cancel' }] });
      } else {
        ask({ title: 'The plan wasn’t removed', message: removeFailedWords(err),
          buttons: [{ text: 'Not now', style: 'cancel' }, { text: 'Try again', onPress: () => { void remove(); } }] });
      }
    } finally {
      setRemoving(false);
    }
  };

  const confirmRemove = () => {
    if (!preview) return;
    const words = removeConfirmWords(preview);
    ask({ title: words.title, message: words.message, buttons: [
      { text: words.cancel, style: 'cancel' },
      { text: words.confirm, style: 'destructive', onPress: () => { void remove(); } },
    ] });
  };

  return (
    // A fragment, not a wrapper: the sheet fits its content (fitToContents). The drawn dialog is the web's only.
    <>
      <LifeSheet today={today} busy={busy} brand={!dialog} removing={removing}
        onRebuild={() => { router.back(); router.push('/build?replace=1&from=change'); }}
        onRemove={preview ? confirmRemove : undefined} removeNote={cannotRemoveWords(support)}
        onSee={async (reason, since) => {
          setBusy(true);
          try {
            const p = await watch.propose({ kind: 'life', reason, since });
            router.back();
            router.push({ pathname: '/plan/new-week', params: { id: p.id } });
          } catch (err) {
            Alert.alert('Couldn’t work out a new week', err instanceof Error ? err.message : 'Try again in a moment.');
          } finally {
            setBusy(false);
          }
        }} />
      {dialog ? <ConfirmDialog spec={dialog} onClose={close} /> : null}
    </>
  );
}
