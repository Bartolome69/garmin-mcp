// The one inline watch status (build prompt, section 5.8). Each state is words plus
// an icon, never a colour alone, and never red: a failed send is the warning colour
// with its own icon and "Not sent" (red is for destructive actions only).
import { ActivityIndicator, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { onGarmin, onWhat } from '../../features/source';
import type { WatchState } from '../../features/today/model';
import { Icon } from '../Icon';
import { Text } from '../Text';

export function watchWords(state: WatchState, at: string | null): string {
  if (!onGarmin()) {
    // Dec 19: an Intervals.icu account's sessions sit on its Intervals.icu calendar, which passes them
    // on to the device when that's turned on there: no watch sync to speak of.
    const where = onWhat();
    switch (state) {
      case 'on_watch': return `On ${where}`;
      case 'changed_pending_sync': return `Changed on ${where}`;
      case 'sending': return 'Sending';
      case 'failed': return 'Not sent';
      case 'confirming': return 'Waiting for your confirm';
      default: return `Not on ${where}`;
    }
  }
  switch (state) {
    case 'on_watch': return at ? `On your watch · ${at}` : 'On your watch';
    case 'changed_pending_sync': return 'Changed · arrives at next sync';
    case 'sending': return 'Sending';
    case 'failed': return 'Not sent';
    case 'confirming': return 'Waiting for your confirm';
    default: return 'Not on your watch';
  }
}

export function WatchStatus({ state, at }: { state: WatchState; at: string | null }) {
  const { colors } = useTheme();
  const words = watchWords(state, at);
  // A send that moves on is said once, by the watch queue (WatchProvider), not by each
  // status on screen: no live region here either, or TalkBack would say it again.
  const tone = state === 'on_watch' ? 'text2' : state === 'changed_pending_sync' ? 'warn'
    : state === 'failed' ? 'warn' : 'muted';
  return (
    <View accessible accessibilityLabel={words} testID={`watch-${state}`} style={{ flexDirection: 'row', alignItems: 'center', gap: 6, maxWidth: '100%' }}>
      {state === 'sending' ? <ActivityIndicator size="small" color={colors.muted} />
        : <Icon name={state === 'failed' ? 'error' : state === 'changed_pending_sync' ? 'sync' : 'onWatch'}
          tone={state === 'on_watch' ? 'muted' : tone} />}
      <Text variant="t12" tone={tone} numeric style={{ fontWeight: '500', flexShrink: 1 }}>{words}</Text>
    </View>
  );
}
