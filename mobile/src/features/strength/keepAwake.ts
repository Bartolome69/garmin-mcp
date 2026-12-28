// Keep the screen on during a workout. The native half (ExpoKeepAwake) comes with the `expo` package itself, so builds
// already on phones have it; it is asked for optionally, so one without it (or a browser) only loses this.
import { requireOptionalNativeModule } from 'expo';
import { useEffect } from 'react';

const TAG = 'daash-strength';
type KeepAwake = { activate?(tag: string): Promise<void>; deactivate?(tag: string): Promise<void> };

export function useKeepAwake(on: boolean): void {
  useEffect(() => {
    if (!on) return undefined;
    const native = requireOptionalNativeModule<KeepAwake>('ExpoKeepAwake');
    native?.activate?.(TAG)?.catch(() => {});
    return () => { native?.deactivate?.(TAG)?.catch(() => {}); };
  }, [on]);
}
