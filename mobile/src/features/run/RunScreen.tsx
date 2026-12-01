// Run Detail as a screen in a tab's stack (Today's week strip, Plan's done rows, Activities). One
// share affordance, in the body: "Share this run", the screen's primary action, sends the server's
// one-line summary (and the run's share link). "Ask the coach" is there only with the Coach on and
// opens the Coach with the run's question started and the run as its context.
import { Stack, useRouter } from 'expo-router';
import { Platform, Share } from 'react-native';

import { useFlags } from '../../flags/FlagsProvider';
import { LoadState } from '../../ui/StateViews';
import { RunView } from './RunView';
import { useRun } from './useRun';

export function RunScreen({ id, fetcher }: { id: string; fetcher?: Parameters<typeof useRun>[1] }) {
  const { flags } = useFlags();
  const router = useRouter();
  const run = useRun(id, fetcher, flags.coach_enabled);
  const res = run.data;
  const detail = res?.detail;
  // The Coach button needs the Coach switch on and the question the server wrote for this run.
  const ask = flags.coach_enabled ? detail?.coach : undefined;
  const share = () => {
    if (!detail) return;
    const text = detail.share_text ?? detail.name;
    const content = Platform.OS === 'ios' && detail.share_url ? { message: text, url: detail.share_url }
      : { message: [text, detail.share_url].filter(Boolean).join(' ') };
    Share.share(content).catch(() => {});
  };
  const onAsk = () => {
    if (!detail || !ask) return;
    // "Wed 25" from "Wed 25 Nov · 06:30": the Coach's tag for a run is its day and name.
    const day = (detail.when ?? '').split(' ').slice(0, 2).join(' ');
    router.push({ pathname: '/coach', params: { run: id, label: [day, detail.name].filter(Boolean).join(' · '), draft: ask.text } });
  };
  return (
    <>
      <Stack.Screen options={{ title: '' }} />
      {res ? <RunView res={res} coach={!!ask} onShare={share} onAsk={onAsk} />
        : <LoadState what="this run" failure={run.failure} provider={run.provider} error={run.error} onRetry={run.refresh} testID="run-missing" />}
    </>
  );
}
