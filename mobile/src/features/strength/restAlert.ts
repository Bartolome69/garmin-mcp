// The end of a rest, when the runner isn't looking at it. With the app open the phone vibrates. In the background no
// timer runs, so the system is given a notification for that moment as the app goes, and it is taken back on return.
// Only with the notification permission already given: it is asked for in You, when the alert is chosen, never mid-set.
import { Platform, Vibration } from 'react-native';

import { notificationsModule } from '../../data/notifications';

export function vibrate(): void {
  try { Vibration.vibrate(400); } catch { /* no motor */ }
}

let scheduled: string | null = null;
let turn = 0;

/** Tells the system to say the rest is over at `endsAt`, unless it is cancelled first. */
export async function scheduleRestDone(endsAt: number, next: string | null, os: string = Platform.OS): Promise<void> {
  if (os === 'web') return;
  await cancelRestDone();
  const mine = turn;
  try {
    const N = notificationsModule();
    if (!(await N.getPermissionsAsync()).granted) return;
    if (os === 'android') await N.setNotificationChannelAsync('default', { name: 'Daash', importance: N.AndroidImportance.DEFAULT });
    if (mine !== turn || endsAt <= Date.now()) return;
    const id = await N.scheduleNotificationAsync({
      content: { title: 'Rest done', ...(next ? { body: `Next: ${next}` } : null), sound: 'default' },
      trigger: { type: N.SchedulableTriggerInputTypes.DATE, date: endsAt, ...(os === 'android' ? { channelId: 'default' } : null) },
    });
    // Back in the app while it was being set up: not wanted any more.
    if (mine !== turn) await N.cancelScheduledNotificationAsync(id);
    else scheduled = id;
  } catch { /* no notifications on this phone: the bar still says it */ }
}

export async function cancelRestDone(): Promise<void> {
  turn += 1;
  const id = scheduled;
  scheduled = null;
  if (!id) return;
  try { await notificationsModule().cancelScheduledNotificationAsync(id); } catch { /* already gone */ }
}
