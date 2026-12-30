// Session detail (build prompt, section 5.6; design brief N04: not designed, so the current screen
// with the tokens and shared components only). A 10-rep session's steps fit without scrolling. The type
// tag, the title (28) and the small share icon; what the run is for (Dec 23); the workout bar; one line per step, repeats grouped
// in a "10 ×" block, the target pace range per km (or heart rate / power); "Based on your 10K of
// 43:30 (12 Oct)" with Easier / Harder (the shared pace engine, 2% a step, the server's twin); the
// watch row with every send state (watch/WatchCard.tsx: "Send to watch" is the screen's one
// primary); Move / Swap / Skip, then Not feeling 100% where the server offers it (the web app's session screen has it
// between Move and Ask). With the Coach on, "Coach · why this session" and "Ask the coach"
// follow them, below the fold. Changing targets or the day reaches the watch only through the
// confirm sheet.
import type { ReactNode } from 'react';
import { ScrollView, View } from 'react-native';

import { localToday } from '../../data/today';
import { paces } from '../../domain/paces';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { IconButton } from '../../ui/IconButton';
import { SectionLabel } from '../../ui/SectionLabel';
import { TypeTag } from '../../ui/session/TypeTag';
import { structureSegments, WorkoutBar } from '../../ui/session/WorkoutBar';
import { Text } from '../../ui/Text';
import { WatchCard } from '../watch/WatchCard';
import type { Readiness } from '../today/model';
import type { Basis, PlanSession } from './model';
import { StepsCard } from './StepsCard';
import { READABLE } from '../../ui/Screen';
import { coachText } from '../coach/lines';
import { dayDate } from '../../domain/format';
import { isUpcoming, noun } from '../share/model';

export { targetWords } from './StepsCard';

export function stepLabel(step: number): string | null {
  if (!step) return null;
  const n = Math.abs(step);
  return `${step < 0 ? 'Easier' : 'Harder'} by ${2 * n}%`;
}

export const MAX_STEP = 3;

export type SessionActions = {
  send: () => void; resend: () => void; remove: () => void; trouble: () => void;
  move: () => void; swap: () => void; skip: () => void;
  /** Coach on: ask the Coach about this session (the question carries its tag). */
  ask?: () => void;
  /** Not feeling 100%: only where the server offers it for this session (a past or recorded one never is). */
  not100?: () => void;
  /** A session still to come: share it as an image (the share sheet). Not a recorded run, not a rest day. */
  share?: () => void;
};

function MoveRow({ actions }: { actions: SessionActions }) {
  return (
    <View style={{ flexDirection: 'row', gap: 8 }}>
      <Button label="Move" small full onPress={actions.move} />
      <Button label="Swap" small full onPress={actions.swap} />
      <Button label="Skip" small full onPress={actions.skip} />
    </View>
  );
}

export function SessionDetailView({ session, basis, coach, step, onStep, adjust = false, adjusting = false, device = null, error = null, retrying = false, readiness = null, brand = true, strength = null, actions }: {
  session: PlanSession;
  basis: Basis | null;
  coach: boolean;
  step: number;
  onStep: (step: number) => void;
  /** The flag session_adjust: the Easier / Harder row is out of the screen unless it is on. */
  adjust?: boolean;
  /** New targets for this session are on their way, or through and the plan hasn't caught up:
   *  no Easier / Harder until then, so a second change can't follow the first. */
  adjusting?: boolean;
  /** The watch by name, when Garmin says which: "Forerunner 965". */
  device?: string | null;
  /** The last send's failure in words, from the watch queue. */
  error?: string | null;
  retrying?: boolean;
  /** This morning's readiness, for a session that is today's and still to run (the web app shows it there too). */
  readiness?: Readiness | null;
  /** false while a sheet is open over the screen. */
  brand?: boolean;
  /** A strength session to do on the phone (features/strength): its exercises and Start take the place of the bar and the steps, and Start is the screen's one main action. */
  strength?: { about: string; list: ReactNode; note: string; startLabel: string; onStart: () => void } | null;
  actions: SessionActions;
}) {
  const { colors } = useTheme();
  const d = session.detail;
  const adjusted = stepLabel(step);
  const coachNote = coach ? coachText(d?.coachNote) : null;
  const watch = session.watch;
  const shareable = !!actions.share && !session.done && session.type !== 'rest' && isUpcoming(session.date, localToday());
  return (
    <ScrollView testID="session" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: 4, paddingBottom: 24, gap: layout.cardGap }}>
      <View style={{ gap: 4 }}>
        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8, minHeight: 36 }}>
          {strength ? <Text variant="label" own>{`Strength · ${session.date === localToday() ? 'Today' : dayDate(session.date)}`}</Text> : <TypeTag type={session.type} label={session.typeLabel} />}
          {shareable ? (
            <IconButton testID="share-session" variant="small" icon="share" onPress={actions.share!}
              label={`Share this ${noun(session.type)} as an image`} />
          ) : null}
        </View>
        <Text variant={strength ? 't34' : 't28'} accessibilityRole="header" numeric {...(strength ? { maxFontSizeMultiplier: 1.5 } : null)}>{session.title}</Text>
        {strength ? <Text testID="strength-about" variant="t15" own tone="text2" numeric>{strength.about}</Text> : <Text variant="t12" tone="muted" numeric>{d?.meta ?? session.sub}</Text>}
      </View>
      {d?.purpose ? (
        // What the run is for (Dec 23): set as a finished run's verdict and take are (run/RunView.tsx), Coach on or off.
        <View testID="purpose" style={{ gap: 4 }}>
          <Text variant="t20">{d.purpose.head}</Text>
          <Text variant="t15" tone="text2">{d.purpose.text}</Text>
        </View>
      ) : null}
      {strength ? (
        <>
          {strength.list}
          <Text testID="strength-note" variant="t12" own tone="muted" style={{ paddingHorizontal: 4 }}>{strength.note}</Text>
          <Button label={strength.startLabel} kind="primary" brand={brand} onPress={strength.onStart} />
        </>
      ) : null}
      {d && !strength ? <WorkoutBar size="detail" segments={structureSegments(d.structure, session.type)} label={`Session structure: ${d.legend.join(', ') || session.title}`} /> : null}
      {d && !strength ? <StepsCard steps={d.steps} type={session.type} basis={basis} step={step} /> : null}
      {adjust && d?.adjustable && basis && !adjusting ? (
        <Card testID="adjust" style={{ flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap' }}>
          <Text variant="t12" tone="text2" style={{ flex: 1, minWidth: 160 }} numeric>
            {paces(basis.raceKm, basis.raceSeconds, { raceDate: basis.raceDate }).basis}{adjusted ? ` · ${adjusted}` : ''}
          </Text>
          <View style={{ flexDirection: 'row', gap: 8 }}>
            <Button label="Easier" small disabled={step <= -MAX_STEP} onPress={() => onStep(step - 1)} />
            <Button label="Harder" small disabled={step >= MAX_STEP} onPress={() => onStep(step + 1)} />
          </View>
        </Card>
      ) : null}
      {readiness?.word && !session.done && session.type !== 'rest' ? (
        <Card testID="session-readiness">
          <SectionLabel>Readiness</SectionLabel>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            {readiness.garminScore != null ? <Text variant="t28" numeric>{String(readiness.garminScore)}</Text> : null}
            <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
              <Text variant="t15" weight="semibold" tone={readiness.decision === 'back_off' ? 'warn' : 'text'}>{readiness.word}</Text>
              <Text variant="t12" tone="text2">{readiness.summary}</Text>
            </View>
          </View>
        </Card>
      ) : null}
      {watch ? (
        <WatchCard watch={watch} device={device} error={error} retrying={retrying} adjusted={!!adjusted} brand={brand && !strength}
          onSend={actions.send} onResend={actions.resend} onRemove={actions.remove} onTrouble={actions.trouble} />
      ) : null}
      {!session.done && session.type !== 'rest' ? (
        // Move, Swap, Skip fill the width; Not feeling 100% (only where the server offers it) is a row of its own under them.
        session.not100 && actions.not100 ? (
          <View style={{ gap: 8 }}>
            <MoveRow actions={actions} />
            <View style={{ flexDirection: 'row' }}><Button label="Not feeling 100%" small full onPress={actions.not100} /></View>
          </View>
        ) : <MoveRow actions={actions} />
      ) : null}
      {/* The Coach comes last (milestone 12 review): turning it on adds this block and moves
          nothing above it, so a 10-rep session's steps still fit on one screen with the Coach on. */}
      {coachNote ? (
        <Card testID="coach-note">
          <SectionLabel>Coach · why this session</SectionLabel>
          <Text variant="t15">{coachNote}</Text>
          {actions.ask ? <Button label="Ask the coach" small onPress={actions.ask} style={{ alignSelf: 'flex-start' }} /> : null}
        </Card>
      ) : coach && actions.ask ? (
        // No note from the server for this session: the way into the Coach is still here.
        <View testID="coach-ask" style={{ alignSelf: 'flex-start' }}>
          <Button label="Ask the coach" small onPress={actions.ask} />
        </View>
      ) : null}
    </ScrollView>
  );
}
