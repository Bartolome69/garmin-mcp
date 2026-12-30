// The spinner of a screen's pull-to-refresh belongs to the pull. A refresh the app starts itself
// (the launch, coming back to the foreground) has the "Updated …" label and the cached copy, and
// no spinner dropping over the screen.
import { useCallback, useState } from 'react';

import { colors } from '../theme/calm';

/** The spinner's colours: a white ring on a brand red disc (Android), a red ring on the screen (iOS, which has no
 *  disc). Android's own disc is white, and an ink ring on it can't be seen. */
export const PULL_COLOURS = {
  tintColor: colors.accent,
  colors: [colors.onAccent],
  progressBackgroundColor: colors.accent,
};

export function usePullRefresh(refresh: () => Promise<void> | void): { refreshing: boolean; onRefresh: () => void } {
  const [pulled, setPulled] = useState(false);
  const onRefresh = useCallback(() => {
    setPulled(true);
    void Promise.resolve(refresh()).finally(() => setPulled(false));
  }, [refresh]);
  return { refreshing: pulled, onRefresh };
}
