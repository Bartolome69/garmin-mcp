// Today, drawn from its view model (design brief, N01 and N02). Pure: no data fetching, no navigation, so the
// tests render it on both platforms, Coach on and off, at 200%. In order: the header (caps label, the title in
// 28, the watch's name), Done today (when the server sends today's run), the next session with the screen's one
// primary ("See the session"), Readiness, This week.
import { memo, type ReactNode } from 'react';
import { Platform, RefreshControl, ScrollView, View } from 'react-native';

import type { Freshness } from '../../data/freshness';
import type { FailureKind } from '../../data/resource';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { useRenderCount } from '../../ui/hooks';
import { PULL_COLOURS, usePullRefresh } from '../../ui/usePullRefresh';
import { FailureBanner, LoadState } from '../../ui/StateViews';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import { CoachNoteCard } from './CoachNoteCard';
import type { CoachNote } from './coachNote';
import { DoneOtherCard, DoneTodayCard } from './DoneTodayCard';
import type { FeelProps } from '../run/RunView';
import { kickerFor, kickerText, type SignalKey, type TodayVM } from './model';
import { NoPlanCard } from '../plan/NoPlanCard';
import { PlanStartCard } from './PlanStartCard';
import { ReadinessCard } from './ReadinessStrip';
import { SessionCard } from './SessionCard';
import { UpdatingBar, type Updating } from './UpdatingBar';
import { LogLink } from '../strength/cards';
import type { PlannedExercise } from '../strength/model';
import { RecentRunsCard } from '../plan/RecentRunsCard';
import { WeekStrip } from './WeekStrip';
import { READABLE } from '../../ui/Screen';

/** Above this text size the layout switches: the readiness columns stack, the session's buttons stack. */
export const XL_FONT_SCALE = 1.5;

export type TodayActions = {
  /** A readiness column: the readiness sheet on that signal. */
  signal: (key: SignalKey) => void;
  /** Not feeling 100% (when the server offers it): the server's choices for the next session, in a sheet. */
  options: () => void;
  /** A Not feeling 100% change Garmin refused: send it again, or stop saying so. */
  retryNot100?: () => void;
  dismissNot100?: () => void;
  /** The Readiness column: the sheet on the signal that is lowest (the ring, the reasons, how it works). */
  how: () => void;
  openSession: () => void;
  /** Move the next session to another day of its week. */
  move?: () => void;
  /** Share the next run as an image (the small icon on its card). */
  share?: () => void;
  /** "Fill this week", when the plan starts later: stages the offered sessions for the confirm. */
  fillWeek?: () => void;
  /** A done day in the week strip, or the Done today card: its run. */
  openRun?: (id: string) => void;
  /** A planned day in the week strip (today or later): that day's planned session. */
  openPlanned?: (date: string) => void;
  /** With no plan: onboarding's plan steps (goal, paces, reveal), as Plan's "Create a plan". */
  createPlan?: () => void;
  /** The coach card's link: the Coach, with today's run (or session) as the question's context. Only with the Coach on. */
  askCoach?: () => void;
  refresh: () => void;
};

export type TodayStrength = {
  /** The workout in progress: its card, first under the header, with Today's one main action. */
  inProgress: ReactNode;
  /** Today's saved workout: its card, in place of the session it was for. */
  done: ReactNode;
  /** The workout in progress or saved is the one Today would ask for: its session card is left out. */
  replacesSession: boolean;
  /** The next session, when it is strength. onStart only on its own day. */
  planned: { about: string; exercises: PlannedExercise[]; onStart?: () => void } | null;
  /** Log a workout nobody planned: a quiet link, on a rest day. Absent while one is in progress. */
  onLog?: () => void;
};

// Memoised: the screen keeps its props the same while nothing Today shows changed (a watch-queue
// tick for another day's session, a refresh that brought the same day), so it doesn't redraw.
export const TodayView = memo(function TodayView({ vm, coach = false, note = null, race = null, under = null, feel = null, brand, fontScale, fresh, error, actions, failure = null, provider = null, not100Failed = null, updating = null, strength = null, topInset = 0, bottomInset = 0, os = Platform.OS }: {
  vm: TodayVM;
  /** The Coach switch: with it on, the coach card (today's note and "Ask the coach"); off, nothing of the Coach's. */
  coach?: boolean;
  /** Today's coach note (coachNote.ts): after the Done today card once the run is read back, else under the session. */
  note?: CoachNote | null;
  /** First under the header, as on the web: Pro's notices (features/pro), then a race on the calendar that no plan covers (RaceCard.tsx). */
  race?: ReactNode;
  /** Under today's session, whatever it is: Pro's later cards and the goal confidence score, as on the web. */
  under?: ReactNode;
  /** "How did that feel?" for today's run (Dec 18), inside the Done today card with the coach's take. Coach on only. */
  feel?: FeelProps | null;
  /** false while a sheet is open over Today */
  brand: boolean;
  fontScale: number;
  fresh: Freshness | null;
  error: string | null;
  actions: TodayActions;
  /** Garmin sign-in lapsed or signed out: the banner, first thing inside the scroll view. */
  failure?: FailureKind | null;
  /** With failure 'reconnect': the provider the server named. */
  provider?: string | null;
  /** A Not feeling 100% change for the next session that Garmin refused (nothing changed): its card says so. */
  not100Failed?: { label: string } | null;
  /** The day drawn is an earlier one, while today's is fetched or after that failed: the bar over it. */
  updating?: Updating | null;
  /** Strength on this phone (features/strength): the workout in progress, today's once it is saved, and what today's session holds. */
  strength?: TodayStrength | null;
  /** Android draws no app bar over Today: the status bar's height, so the header starts under it. */
  topInset?: number;
  /** Android: the gesture bar's height, so the last card clears it. */
  bottomInset?: number;
  os?: string;
}) {
  const { colors } = useTheme();
  useRenderCount('TodayView');
  const pull = usePullRefresh(actions.refresh);
  const xl = fontScale >= XL_FONT_SCALE;
  const ios = os === 'ios';
  // A strength workout logged here and recorded on the watch is one card: the one with the sets.
  const both = !!strength?.done && vm.week.days.some((d) => d.today && d.type === 'strength' && !!d.runId && d.runId === vm.done?.runId);
  const doneCard = !!vm.done && !!actions.openRun && !both;
  // A ride, a swim or unplanned strength. Strength logged here has its own card, with the sets.
  const other = !doneCard && vm.doneOther && !(vm.doneOther.sport === 'strength' && strength?.done) ? vm.doneOther : null;
  // A run recorded today (the Done today card, or the server's week strip marking today done): today is not a
  // rest day, whatever comes next (Dec 20: a Sunday long run drew "Rest day" under its own Done today card).
  const ranToday = !!vm.done || !!vm.doneOther || vm.week.days.some((d) => d.today && d.status === 'done');
  return (
    <ScrollView
      testID="today"
      contentInsetAdjustmentBehavior="automatic"
      style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: (ios ? 8 : 16) + topInset, paddingBottom: 24 + bottomInset, gap: layout.cardGap }}
      refreshControl={<RefreshControl refreshing={pull.refreshing} onRefresh={pull.onRefresh} {...PULL_COLOURS} progressViewOffset={topInset} />}
    >
      {/* Inside the scroll view, so on iOS the safe area insets it with the rest of the screen. */}
      <FailureBanner failure={failure} provider={provider} style={{ marginHorizontal: 0, marginTop: 0 }} onSignedIn={actions.refresh} />
      {updating ? <UpdatingBar updating={updating} onRetry={actions.refresh} /> : null}
      <View testID="today-header" style={{ gap: 4 }}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', columnGap: 8, flexWrap: 'wrap' }}>
          <Text variant="label" testID="kicker" numeric style={{ flexShrink: 1 }}>{kickerText(kickerFor(vm))}</Text>
          {fresh ? <Text variant="t12" tone="muted" numeric testID="freshness">{fresh.label}</Text> : null}
        </View>
        <Text variant="t34" accessibilityRole="header" numeric>{vm.title}</Text>
        {vm.watch?.name ? <Text variant="t15" tone="text2" testID="watch-name">{vm.watch.name}</Text> : null}
      </View>
      {error && !updating ? (
        <Text variant="t12" tone="muted" testID="refresh-error">{`Couldn’t refresh just now. ${fresh?.label ?? ''}`.trim()}</Text>
      ) : null}
      {race}
      {/* With the Coach on, the coach's take on today's run is part of its Done today card (Dec 18): one unit. */}
      {doneCard ? <DoneTodayCard done={vm.done!} onOpen={() => actions.openRun!(vm.done!.runId)}
        take={coach ? { text: note?.when === 'after' ? note.text : null, onAsk: actions.askCoach, feel } : null} /> : null}
      {other ? <DoneOtherCard done={other} onOpen={actions.openRun ? () => actions.openRun!(other.activityId) : undefined} /> : null}
      {coach && !doneCard && note?.when === 'after' ? <CoachNoteCard note={note} onAsk={actions.askCoach} /> : null}
      {strength?.inProgress}
      {strength?.done}
      {vm.session && !strength?.replacesSession ? (
        <SessionCard session={vm.session} today={vm.date} brand={brand && !strength?.inProgress} strength={strength?.planned} stack={xl} onOpen={actions.openSession}
          onShare={actions.share && vm.session.date >= vm.date ? actions.share : undefined}
          onOptions={vm.session.not100 ? actions.options : undefined} prominent={!!vm.session.not100?.prominent}
          failed={not100Failed} onRetry={actions.retryNot100} onDismissFailed={actions.dismissNot100} onMove={actions.move} />
      ) : null}
      {vm.planStart ? <PlanStartCard start={vm.planStart} planned={!!vm.session} onFill={() => actions.fillWeek?.()} />
        : vm.session ? null
          // No plan at all (the server sends askPlan only then): the ways to one, not a rest day (Dec 8).
          : vm.askPlan ? <NoPlanCard brand={brand} ask={vm.askPlan} onCreate={actions.createPlan} testID="today-no-plan" />
          : ranToday || strength?.inProgress || strength?.done ? null
          : <Card testID="session-card">
              <Text variant="label">Today</Text>
              <Text variant="t28">Rest day</Text>
              <Text variant="t15" tone="text2">Nothing planned today. Rest counts toward your active week.</Text>
              {strength?.onLog ? <View style={{ borderTopWidth: 1, borderTopColor: colors.line, marginHorizontal: -layout.cardPadding, paddingHorizontal: layout.cardPadding, paddingTop: 6, marginBottom: -6 }}><LogLink label="Log a strength workout" onPress={strength.onLog} /></View> : null}
            </Card>}
      {/* A rest day with the next session above: the same way in, on its own line. */}
      {vm.session && vm.session.date > vm.date && !ranToday && strength?.onLog && vm.week.days.some((d) => d.today && d.type === 'rest') ? <LogLink label="Log a strength workout" onPress={strength.onLog} /> : null}
      {under}
      {coach && (note?.when === 'before' || (!note && !vm.done)) ? <CoachNoteCard note={note} onAsk={actions.askCoach} /> : null}
      {vm.askPlan && !vm.session ? <RecentRunsCard recent={vm.recent} onOpen={actions.openRun} /> : null}
      <ReadinessCard readiness={vm.readiness} stacked={xl} onReadiness={actions.how} onSignal={actions.signal} />
      <WeekStrip week={vm.week} today={vm.date} onRun={actions.openRun} onPlanned={actions.openPlanned} />
    </ScrollView>
  );
});

/** No day to draw yet: a skeleton while it loads, or why not (offline, Garmin sign-in, signed out, the server). */
export function TodayEmpty({ error, onRetry, failure = null, provider = null, what = 'today', testID = 'today' }: {
  error: string | null; onRetry: () => void; failure?: FailureKind | null; provider?: string | null; what?: string; testID?: string;
}) {
  return <LoadState what={what} failure={failure} provider={provider} error={error} onRetry={onRetry} testID={testID} />;
}
