// The spinner of a screen's pull-to-refresh belongs to the pull. A refresh the app starts itself
// (the launch, coming back to the foreground) has the "Updated …" label and the cached copy, and
// no spinner dropping over the screen.
import { useCallback, useState } from 'react';

export function usePullRefresh(refresh: () => Promise<void> | void): { refreshing: boolean; onRefresh: () => void } {
  const [pulled, setPulled] = useState(false);
  const onRefresh = useCallback(() => {
    setPulled(true);
    void Promise.resolve(refresh()).finally(() => setPulled(false));
  }, [refresh]);
  return { refreshing: pulled, onRefresh };
}
