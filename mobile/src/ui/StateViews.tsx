// What a screen shows when its data isn't there or can't be refreshed (build prompt,
// sections 3 and 7): a skeleton while the first answer comes (never a spinner over
// content), and on failure what happened and the one thing to do about it. A Garmin
// login that expired, or a signed-out app, is said plainly with its own button, so
// nothing waits forever on an answer that can't come.
import { View } from 'react-native';

import { signIn } from '../api/auth';
import { useSignIn } from '../api/useSignIn';
import type { FailureKind } from '../data/resource';
import { usePro } from '../features/pro/ProProvider';
import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';
import { Button } from './Button';
import { Icon } from './Icon';
import { Text } from './Text';

/**
 * Daash's sign-in, with Garmin's behind it (api/auth.ts); `after` runs once the app has its
 * tokens back (a reload, say). Screens that say why a sign-in didn't finish use useSignIn.
 */
export function openGarminSignIn(after?: () => void): void {
  void signIn().then((r) => { if (r === 'ok') after?.(); });
}

/**
 * `provider` is who the server said wants a new sign-in (its 409 names it): the words name
 * that provider and no other. Garmin when it wasn't said: Garmin is the account.
 */
export const FAILURE_WORDS: Record<FailureKind, { title: (what: string, provider?: string | null) => string; body: (provider?: string | null) => string; action: string }> = {
  offline: { title: (what) => `${what[0].toUpperCase()}${what.slice(1)} isn’t on this phone yet`, body: () => 'You’re offline. It loads as soon as you’re back online.', action: 'Try again' },
  reconnect: { title: (_what, provider) => `${provider || 'Garmin'} needs you to sign in again`,
    body: (provider) => `Your plan is safe. Sign in on ${provider || 'Garmin'}’s page and Daash picks up where it left off.`, action: 'Reconnect' },
  signedOut: { title: () => 'You’re signed out', body: () => 'Sign in to see your plan and runs.', action: 'Sign in' },
  server: { title: (what) => `Couldn’t load ${what}`, body: () => 'Daash didn’t answer. Try again in a moment.', action: 'Try again' },
};

/** Signed out without asking to be, on a phone that had Pro: it is still theirs, and signing in is the way back to it. */
export const PRO_STAYS = 'Your Daash Pro is still active. Sign in again to reconnect your watch.';

/** The skeleton while the first answer comes: blocks where the cards will be. */
export function Skeleton({ testID, label, blocks = [140, 170, 110] }: { testID: string; label: string; blocks?: number[] }) {
  const { colors } = useTheme();
  return (
    <View testID={testID} accessible accessibilityLabel={label} style={{ flex: 1, backgroundColor: colors.bg, paddingHorizontal: layout.screenMargin, paddingVertical: 16, gap: layout.cardGap }}>
      {blocks.map((h, i) => <View key={i} style={{ height: h, borderRadius: layout.cardRadius, backgroundColor: colors.surface }} />)}
    </View>
  );
}

/** No data to show: loading (a skeleton), or why not and what to do. */
export function LoadState({ what, failure, error, onRetry, testID, provider = null }: {
  what: string; failure: FailureKind | null; error: string | null; onRetry: () => void; testID: string;
  /** With failure 'reconnect': the provider the server named. */
  provider?: string | null;
}) {
  const { colors } = useTheme();
  const auth = useSignIn();
  const paid = usePro()?.status === 'pro';
  if (!error && !failure) return <Skeleton testID={`${testID}-loading`} label={`Loading ${what}`} />;
  const kind = failure ?? 'server';
  const w = FAILURE_WORDS[kind];
  const signs = kind === 'reconnect' || kind === 'signedOut';
  const act = signs ? () => { void auth.start({ after: onRetry }); } : onRetry;
  return (
    <View testID={`${testID}-error`} style={{ flex: 1, backgroundColor: colors.bg, paddingHorizontal: layout.screenMargin, gap: 12, justifyContent: 'center' }}>
      <Text variant="t20" accessibilityRole="header">{w.title(what, provider)}</Text>
      <Text variant="t15" tone="muted">{kind === 'server' && error ? error : kind === 'signedOut' && paid ? PRO_STAYS : w.body(provider)}</Text>
      <Button label={w.action} kind={signs ? 'primary' : 'secondary'} disabled={auth.busy} onPress={act} />
      {signs && auth.problem ? <Text testID={`${testID}-sign-in-problem`} variant="t12" tone="muted" accessibilityLiveRegion="polite">{auth.problem}</Text> : null}
    </View>
  );
}

/**
 * Over cached content: a connected provider's login expired (the one the server named), or
 * the app is signed out. Offline is the "Updated …" label's job. Never about a provider the
 * runner hasn't connected: it only shows for the server's own 409 or a missing sign-in.
 */
export function FailureBanner({ failure, style, onSignedIn, provider = null }: {
  failure: FailureKind | null; style?: object; onSignedIn?: () => void;
  /** With failure 'reconnect': the provider the server named. */
  provider?: string | null;
}) {
  const { colors } = useTheme();
  const auth = useSignIn();
  const paid = usePro()?.status === 'pro';
  if (failure !== 'reconnect' && failure !== 'signedOut') return null;
  const w = FAILURE_WORDS[failure];
  return (
    <View testID="failure-banner" accessibilityLiveRegion="polite"
      style={[{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 12, marginHorizontal: layout.screenMargin, marginTop: 8,
        padding: layout.cardPadding, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface }, style]}>
      <Icon name="warning" tone="warn" />
      <View style={{ flex: 1, minWidth: 160 }}>
        <Text variant="t15" weight="semibold">{w.title('', provider)}</Text>
        <Text variant="t12" tone="muted">{auth.problem ?? (failure === 'signedOut' && paid ? PRO_STAYS : 'Showing what’s on your phone.')}</Text>
      </View>
      <Button label={w.action} small disabled={auth.busy} onPress={() => { void auth.start({ after: onSignedIn }); }} />
    </View>
  );
}

/**
 * Sample data is showing (data/sample.ts): a small neutral label on the first screen and in
 * You, so the persona's numbers are never taken for the runner's own. No colour of its own.
 * `inline`: no outline or margins, for a row that already exists (Today's kicker row), so the
 * label adds no height above the fold.
 */
export function SampleDataLabel({ style, inline = false }: { style?: object; inline?: boolean }) {
  const { colors } = useTheme();
  return (
    <View testID="sample-data" accessible accessibilityLabel="Sample data. These numbers are from a sample runner, not yours."
      style={[inline ? { flexDirection: 'row', alignItems: 'center', gap: 4 } : { alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center',
        gap: 6, marginHorizontal: 16, marginTop: 8, paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999, borderWidth: 1,
        borderColor: colors.muted }, style]}>
      <Icon name="info" tone="muted" />
      <Text variant="t12" tone="text2">Sample data</Text>
    </View>
  );
}
