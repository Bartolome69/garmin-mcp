// The "New week" screen, in Plan's and Today's stacks: the shared diff for a staged
// proposal. It goes back by itself once the proposal is confirmed. Where it can't (it was
// opened from a link, so there is nothing to go back to), it lists what was sent: each
// session with its date and its watch status, and the way back to the plan.
import { useIsFocused, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect } from 'react';

import { useFlags } from '../../flags/FlagsProvider';
import { Button } from '../../ui/Button';
import { Screen } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { DiffView } from './DiffView';
import { opRows, SentList } from './SentList';
import { useWatch } from './WatchProvider';

export function NewWeekScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const watch = useWatch();
  const { flags } = useFlags();
  const router = useRouter();
  const focused = useIsFocused();
  const p = watch.draft(id);
  const sent = p ? [] : watch.ops.filter((o) => o.batch.startsWith(`${id}@`));
  const confirmed = sent.length > 0;

  useEffect(() => { if (confirmed && focused && router.canGoBack()) router.back(); }, [confirmed, focused, router]);

  if (!p && confirmed) {
    const n = sent.length;
    return (
      <Screen testID="diff-sent">
        <Text variant="t20" accessibilityRole="header">{n === 1 ? '1 change sent' : `${n} changes sent`}</Text>
        <SentList kicker="On their way to your watch" rows={opRows(sent)} />
        <Button label="Back to the plan" onPress={() => router.replace('/plan')} />
      </Screen>
    );
  }
  if (!p) {
    return <Screen testID="diff-gone"><Text variant="t15" tone="muted">This proposal has gone. Start again from the plan.</Text></Screen>;
  }
  return (
    <DiffView
      p={p}
      coach={flags.coach_enabled}
      brand={focused}
      onReview={() => router.push({ pathname: '/watch/confirm', params: { id } })}
      onBack={() => router.back()}
      onAsk={() => router.push({ pathname: '/coach', params: { about: p.source, label: p.kicker || p.title, entry: 'plan' } })}
    />
  );
}
