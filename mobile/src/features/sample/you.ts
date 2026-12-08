// The sample runner's You extras (the restyle, N09): typed placeholders the server does not send
// yet (profile, assistants, training settings, the watch's last sync). Invented, neutral values,
// dated from the device's own day so they never look stale.
import { addDays } from '../../domain/format';
import type { ConnectionsVM } from '../connections/model';

export function sampleYou(vm: ConnectionsVM, today: string): ConnectionsVM {
  return {
    ...vm,
    providers: vm.providers.map((p) => (p.key === vm.priority[0] && p.route === 'direct'
      ? { ...p, sync: { device: 'Forerunner 965', syncedAt: `${today}T07:02` } } : p)),
    profile: { name: 'Sam', since: addDays(today, -70).slice(0, 7) },
    assistants: [{ name: 'Chat assistant', connected: true }],
    training: { units: 'km', weekStarts: 'Monday', zones: [98, 128, 145, 160, 172], thresholdPace: 252, thresholdUpdated: addDays(today, -12) },
  };
}
