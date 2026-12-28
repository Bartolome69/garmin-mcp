// Whether Daash can be reached, for the workout's quiet banner: asked on opening and on coming back to the app, and again
// every half minute while it can't be. Nothing in the workout waits on the answer.
import { useEffect, useState } from 'react';
import { AppState } from 'react-native';

import { getJson, Offline } from '../../api/client';
import { useSampleData } from '../../data/sample';
import { sampleOffline } from './sample';

const AGAIN_MS = 30000;
const reach = (): Promise<boolean> => getJson('/app/api/features', { tries: 1 }).then(() => false, (err) => err instanceof Offline);

export function useOffline(probe: () => Promise<boolean> = reach): boolean {
  const sample = useSampleData();
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    if (sample) { setOffline(sampleOffline()); return undefined; }
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const ask = () => {
      clearTimeout(timer);
      void probe().then((off) => {
        if (!live) return;
        setOffline(off);
        if (off) timer = setTimeout(ask, AGAIN_MS);
      });
    };
    ask();
    const sub = AppState.addEventListener('change', (s) => { if (s === 'active') ask(); });
    return () => { live = false; clearTimeout(timer); sub.remove(); };
  }, [sample, probe]);
  return offline;
}
