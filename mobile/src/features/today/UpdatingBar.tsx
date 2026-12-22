// "Updating to today" (Dec 22, as on the web app): the first open of a day draws the phone's last copy, yesterday's,
// while today's is fetched. A solid bar on top says so, so yesterday's session is never read as today's; it says when
// it's slow, and when the refresh fails it stops and offers Try again.
import { useEffect, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import type { FailureKind } from '../../data/resource';
import { addDays, dayDate } from '../../domain/format';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Text } from '../../ui/Text';

export const UPDATING_SLOW_MS = 8000;

export type Updating = { state: 'loading' | 'failed'; from: string; offline: boolean };

/** What the bar says for a day drawn on the phone's own `today`, or null when there is nothing to say. */
export function updatingFor(shown: string, today: string, refreshing: boolean, failure: FailureKind | null): Updating | null {
  if (shown >= today) return null;
  const from = shown === addDays(today, -1) ? 'yesterday' : dayDate(shown);
  if (refreshing) return { state: 'loading', from, offline: false };
  // A sign-in that lapsed has its own banner, with its own button.
  if (failure === 'offline' || failure === 'server') return { state: 'failed', from, offline: failure === 'offline' };
  return null;
}

export function UpdatingBar({ updating, onRetry }: { updating: Updating; onRetry: () => void }) {
  const { colors } = useTheme();
  const loading = updating.state === 'loading';
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    if (!loading) return;
    const t = setTimeout(() => setSlow(true), UPDATING_SLOW_MS);
    return () => clearTimeout(t);
  }, [loading]);
  const from = `Below is from ${updating.from}.`;
  return (
    <View testID="updating" accessibilityLiveRegion="polite"
      style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 12, minHeight: 56, paddingHorizontal: layout.cardPadding, paddingVertical: 10,
        borderRadius: layout.cardRadius, backgroundColor: colors.text }}>
      {loading ? <ActivityIndicator size="small" color={colors.bg} /> : null}
      <View style={{ flex: 1, minWidth: 160 }}>
        <Text variant="t15" weight="semibold" tone="bg">{loading ? 'Updating to today…' : 'Couldn’t update to today'}</Text>
        <Text variant="t12" tone="bg">{!loading ? (updating.offline ? `No answer from Daash. ${from}` : from)
          : slow ? 'Taking longer than usual. No need to pull down.' : `${from} It changes by itself.`}</Text>
      </View>
      {loading ? null : <Button label="Try again" kind="secondary" small onPress={onRetry} style={{ backgroundColor: colors.bg }} />}
    </View>
  );
}
