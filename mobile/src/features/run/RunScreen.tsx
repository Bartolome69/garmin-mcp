// Run Detail as a screen in a tab's stack (Today's week strip, Plan's done rows, Activities). Share is
// the small icon at the top right (design brief: share is always a small icon button), shown only when
// the server sent something to share: the run's one-line summary (and its share link). "Ask the coach
// about this run", the screen's one primary, is there whenever the Coach is on and opens the Coach
// with the run's question started (the server's, else the app's words for it) and the run as its context.
import { Stack, usePathname, useRouter, type Href } from 'expo-router';
import { useState } from 'react';
import { Platform, Share } from 'react-native';

import { WatchWorkoutScreen } from '../strength/screens';
import { strengthOf } from '../strength/watch';
import { useFlags } from '../../flags/FlagsProvider';
import { IconButton } from '../../ui/IconButton';
import { LoadState } from '../../ui/StateViews';
import { runQuestion, type RunDetail } from './model';
import { RunView } from './RunView';
import { useRun } from './useRun';
import { useRunFeel } from '../coach/useRunFeel';

/** What the share sheet gets: the server's line (or the run's name) and its link; iOS takes the link apart. */
export function shareContent(detail: RunDetail, os: string = Platform.OS): { message: string; url?: string } {
  const text = detail.share_text ?? detail.name;
  return os === 'ios' && detail.share_url ? { message: text, url: detail.share_url }
    : { message: [text, detail.share_url].filter(Boolean).join(' ') };
}

/** The header's share icon: only for a run the server sent a summary or link for. */
export function ShareRunButton({ detail, onShare }: { detail?: RunDetail; onShare: () => void }) {
  if (!detail || !(detail.share_text || detail.share_url)) return null;
  return <IconButton testID="run-share" variant="small" icon="share" label={detail.ride ? 'Share this activity' : 'Share this run'} onPress={onShare} />;
}

export function RunScreen({ id, fetcher }: { id: string; fetcher?: Parameters<typeof useRun>[1] }) {
  const { flags } = useFlags();
  const router = useRouter();
  const pathname = usePathname();
  const run = useRun(id, fetcher, flags.coach_enabled);
  // The header shows its edge once the run scrolls under it (owner's list, item 10): the header is the
  // screen's own colour with no shadow, so a card passing under it read as cut off, not scrolled.
  const [scrolled, setScrolled] = useState(false);
  const res = run.data;
  const detail = res?.detail;
  // The Coach button needs the Coach switch on; the question is the server's for this run, else the app's words for it.
  const ask = flags.coach_enabled && detail ? runQuestion(detail) : null;
  // "How did that feel?" (Dec 18): with the Coach on, for a run Garmin numbered.
  const felt = useRunFeel(detail?.activity_id != null && !detail.ride ? String(detail.activity_id) : null, !!ask);
  const share = () => {
    if (!detail) return;
    Share.share(shareContent(detail)).catch(() => {});
  };
  const onAsk = () => {
    if (!detail || !ask) return;
    // "Wed 25" from "Wed 25 Nov · 06:30": the Coach's tag for a run is its day and name.
    const day = (detail.when ?? '').split(' ').slice(0, 2).join(' ');
    router.push({ pathname: '/coach', params: { run: id, label: [day, detail.name].filter(Boolean).join(' · '), draft: ask, entry: 'run' } });
  };
  // Another run of the same session, in this tab's own stack: /plan/run/1 opens /plan/run/2.
  const onOpen = (other: string) => router.push(`${pathname.slice(0, pathname.lastIndexOf('/'))}/${encodeURIComponent(other)}` as Href);
  const lifted = strengthOf(detail);
  if (lifted) return <><Stack.Screen options={{ title: '' }} /><WatchWorkoutScreen of={lifted} /></>;
  return (
    <>
      <Stack.Screen options={{ title: '', headerShadowVisible: scrolled, headerRight: detail && (detail.share_text || detail.share_url) ? () => <ShareRunButton detail={detail} onShare={share} /> : undefined }} />
      {res ? <RunView res={res} coach={!!ask} onAsk={onAsk} onOpen={onOpen} onScrolled={setScrolled} feel={felt.feel && felt.save ? { value: felt.feel, save: felt.save } : null} />
        : <LoadState what="this run" failure={run.failure} provider={run.provider} error={run.error} onRetry={run.refresh} testID="run-missing" />}
    </>
  );
}
