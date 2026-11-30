// Today, drawn from its view model. Pure: no data fetching, no navigation, so the
// tests render it on both platforms, in both themes, Coach on and off, at 200%.
import { memo } from 'react';
import { Platform, RefreshControl, ScrollView, View } from 'react-native';

import type { Freshness } from '../../data/freshness';
import type { FailureKind } from '../../data/resource';
import { useTheme } from '../../theme/ThemeProvider';
import { useRenderCount } from '../../ui/hooks';
import { FailureBanner, LoadState } from '../../ui/StateViews';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import { noun, tomorrowOf } from '../share/model';
import { kickerFor, kickerText, type SignalKey, type TodayVM } from './model';
import { PlanStartCard } from './PlanStartCard';
import { ReadinessStrip } from './ReadinessStrip';
import { SessionCard } from './SessionCard';
import { WeekStrip } from './WeekStrip';
import { READABLE } from '../../ui/Screen';

/** Above this text size the layout switches: signals stack, explanations clamp, buttons stack. */
export const XL_FONT_SCALE = 1.5;

export type TodayActions = {
  signal: (key: SignalKey) => void;
  recommended: () => void;
  options: () => void;
  how: () => void;
  askWhy: () => void;
  openSession: () => void;
  /** Share today's session as an image. */
  share?: () => void;
  /** Share tomorrow's session as an image (the shortcut, when tomorrow has one). */
  shareTomorrow?: () => void;
  /** "Fill this week", when the plan starts later: stages the offered sessions for the confirm. */
  fillWeek?: () => void;
  /** A done day in the week strip: its run. */
  openRun?: (id: string) => void;
  refresh: () => void;
};

// Memoised: the screen keeps its props the same while nothing Today shows changed (a watch-queue
// tick for another day's session, a refresh that brought the same day), so it doesn't redraw.
export const TodayView = memo(function TodayView({ vm, coach, brand, fontScale, fresh, refreshing, error, actions, failure = null, provider = null, os = Platform.OS }: {
  vm: TodayVM;
  coach: boolean;
  /** false while a sheet is open over Today */
  brand: boolean;
  fontScale: number;
  fresh: Freshness | null;
  refreshing: boolean;
  error: string | null;
  actions: TodayActions;
  /** Garmin sign-in lapsed or signed out: the banner, first thing inside the scroll view. */
  failure?: FailureKind | null;
  /** With failure 'reconnect': the provider the server named. */
  provider?: string | null;
  os?: string;
}) {
  const { colors } = useTheme();
  useRenderCount('TodayView');
  const xl = fontScale >= XL_FONT_SCALE;
  const ios = os === 'ios';
  const tomorrow = actions.shareTomorrow ? tomorrowOf(vm) : null;
  return (
    <ScrollView
      testID="today"
      contentInsetAdjustmentBehavior="automatic"
      style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: 16, paddingTop: ios ? 8 : 0, paddingBottom: 24, gap: 10 }}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={actions.refresh} tintColor={colors.muted} colors={[colors.text]} />}
    >
      {/* Inside the scroll view, so on iOS the safe area insets it with the rest of the screen. */}
      <FailureBanner failure={failure} provider={provider} style={{ marginHorizontal: 0, marginTop: 0 }} onSignedIn={actions.refresh} />
      <View testID="today-header" style={{ gap: 4 }}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
          <Text variant="kicker" tone="muted" testID="kicker" style={{ flex: 1 }}>{kickerText(kickerFor(vm))}</Text>
          {fresh && (ios || !fresh.stale) ? (
            <Text variant="footnote" tone="muted" numeric testID="freshness">{fresh.label}</Text>
          ) : null}
        </View>
        <Text variant={ios ? 'largeTitle' : 'title'} accessibilityRole="header" numeric>{vm.title}</Text>
      </View>
      {error ? (
        <Text variant="footnote" tone="muted" testID="refresh-error">{`Couldn’t refresh just now. ${fresh?.label ?? ''}`.trim()}</Text>
      ) : null}
      <ReadinessStrip readiness={vm.readiness} coach={coach} brand={brand} xl={xl} planned={!!vm.session}
        onSignal={actions.signal} onRecommended={actions.recommended} onOptions={actions.options}
        onHow={actions.how} onAskWhy={actions.askWhy} />
      {vm.session ? <SessionCard session={vm.session} onOpen={actions.openSession}
        onShare={actions.share && vm.session.date >= vm.date ? actions.share : undefined} /> : null}
      {vm.planStart ? <PlanStartCard start={vm.planStart} planned={!!vm.session} onFill={() => actions.fillWeek?.()} />
        : vm.session ? null
          : <Card testID="session-card"><Text variant="headline">Rest day</Text>
            <Text variant="footnote" tone="muted">Nothing planned today. Rest counts toward your active week.</Text></Card>}
      {tomorrow ? (
        <Button label={`Share tomorrow’s ${noun(tomorrow.type)}`} small icon="share" testID="share-tomorrow" onPress={actions.shareTomorrow}
          style={{ alignSelf: 'flex-start' }} />
      ) : null}
      <WeekStrip week={vm.week} onRun={actions.openRun} />
    </ScrollView>
  );
});

/** First open with nothing cached yet: the shapes of the cards, never a spinner over content. */
/** No day to draw yet: a skeleton while it loads, or why not (offline, Garmin sign-in, signed out, the server). */
export function TodayEmpty({ error, onRetry, failure = null, provider = null, what = 'today', testID = 'today' }: {
  error: string | null; onRetry: () => void; failure?: FailureKind | null; provider?: string | null; what?: string; testID?: string;
}) {
  return <LoadState what={what} failure={failure} provider={provider} error={error} onRetry={onRetry} testID={testID} />;
}
