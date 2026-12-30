// One day of the week (design N05): the day (caps weekday, the date, TODAY under it), then the
// session: its type tag (a done disc with a check, or the white ring on the next one), the title, a
// targets line, "On your watch" and the workout bar, with a grip on a day that can move. Today's rows
// have a red outline, and its date and TODAY under it are red, as on the PWA (the owner, 10 Dec 2026:
// it was a quiet divider-coloured border before). A run matched to the session adds one muted line
// ending in Change ("Moved from Wed 9 · Change"). No chevron: the row opens its session. Hold and drag moves it (a long press lifts the row,
// then React Native's PanResponder takes the moves that follow); VoiceOver and TalkBack get the same move as "a day earlier" / "a day later".
import { useMemo, useRef } from 'react';
import { ActivityIndicator, Animated, PanResponder, Pressable, View, type LayoutChangeEvent } from 'react-native';

import { layout, todayMark } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { IconButton, SHARE_GLYPH } from '../../ui/IconButton';
import { TYPE_TOKEN } from '../../ui/session/types';
import { TypeTag } from '../../ui/session/TypeTag';
import { watchWords } from '../../ui/session/WatchStatus';
import { structureSegments, WorkoutBar } from '../../ui/session/WorkoutBar';
import { Mark, Status } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { exercisesOf } from '../strength/planned';
import type { ExtraRun, PlanDay, PlanSession } from './model';
import { matchPrompt } from './matchLine';
import { opens as rowOpens } from './open';
import { doneLine, extraLine, outcomeLine, targetsLine } from './weekProgress';
import { unitText } from '../../domain/units';
import { onWhat } from '../source';

/** How long a press must last before the row lifts. */
export const LIFT_AFTER_MS = 350;

/** Drawn above the rows beside it while it is held (zIndex, on its day in WeekView: iOS, Android and the web all order by it). */
export const LIFTED_Z = 10;

/**
 * An outline on all four sides. The row's divider is a top border (borderTopWidth / borderTopColor), and a side's own width
 * and colour win over borderWidth / borderColor whatever their order: without the top named here, a held row (and today's
 * row) kept the 1 pt divider along its top instead of its outline (the Pixel 10 report, Dec 4).
 */
export function outline(width: number, color: string) {
  return { borderWidth: width, borderColor: color, borderTopWidth: width, borderTopColor: color } as const;
}

export function statusWords(s: PlanSession): string | null {
  if (s.done) return 'Done';
  if (!s.watch || s.watch.state === 'not_sent') return null;
  return s.watch.state === 'on_watch' ? `On ${onWhat()}` : watchWords(s.watch.state, s.watch.at);
}

/** The same hard workout on two days of a week, as the web row says it. */
const alsoWords = (day: string): string => `Also on ${day}. Open one to skip it.`;

/** The watch line under a planned session: "On your watch" with the watch, or the send state in words. Done sessions say it with the disc. */
function WatchLine({ s }: { s: PlanSession }) {
  const { colors } = useTheme();
  if (s.done || !s.watch || s.watch.state === 'not_sent') return null;
  const words = statusWords(s)!;
  const state = s.watch.state;
  return (
    <View testID={`status-${s.id}`} accessible accessibilityRole="text" accessibilityLabel={words}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 4, alignSelf: 'flex-start' }}>
      {state === 'sending' ? <ActivityIndicator size="small" color={colors.muted} />
        : <Icon name={state === 'on_watch' ? 'onWatch' : state === 'failed' ? 'error' : 'sync'} size={14}
            tone={state === 'on_watch' ? 'text2' : state === 'failed' || state === 'changed_pending_sync' ? 'warn' : 'muted'} />}
      <Text variant="t12" tone={state === 'failed' || state === 'changed_pending_sync' ? 'warn' : 'text2'} style={{ flexShrink: 1 }}>{words}</Text>
    </View>
  );
}

/** "Over · 12.4 of 10 km", "Short · 4.8 of 6 km", "Missed · 6 km planned" (weekProgress.outcomeLine): the web week's tags. */
function OutcomeRow({ s }: { s: PlanSession }) {
  const o = outcomeLine(s);
  if (!o) return null;
  const words = [o.word, o.detail].filter(Boolean).join(' · ');
  if (o.off) {
    return <Status testID={`outcome-${s.id}`} tone={o.word === 'Over' ? 'over' : 'warn'} mark={o.word === 'Over' ? 'up' : o.word === 'Short' ? 'down' : 'bang'} word={words} />;
  }
  return (
    <View testID={`outcome-${s.id}`} accessible accessibilityRole="text" accessibilityLabel={words}>
      <Text variant="t12" weight="semibold" tone="text2" numeric style={{ fontWeight: '600' }}>{words}</Text>
    </View>
  );
}

/**
 * The matching line under a row (the web's matchInline): "Moved from Wed 9 · Change", "Rest left as is · Change", or a
 * question still to answer ("You did 7.3 of 10 km. · Choose"). The last word opens the Change sheet; a screen reader
 * reaches the same sheet as an action of the row. A note of km received from a partial ("+2.7 km from Tue") has no link.
 */
export function MatchLine({ id, line, link, note, onChange }: {
  id: string; line: string | null; link: string; note?: string | null; onChange?: (id: string) => void;
}) {
  if (!line && !note) return null;
  return (
    <>
      {line ? (
        <Text testID={`match-${id}`} variant="t12" tone="muted" style={{ flexShrink: 1 }}>
          {line}
          {onChange ? <>{' · '}<Text testID={`change-${id}`} variant="t12" tone="text2" accessibilityRole="link"
            style={{ textDecorationLine: 'underline' }} onPress={() => onChange(id)}>{link}</Text></> : null}
        </Text>
      ) : null}
      {note ? <Text testID={`from-${id}`} variant="t12" tone="muted">{note}</Text> : null}
    </>
  );
}

/** The mark before the type word: a disc with a check for done (in the type's colour), a white ring for the next session. */
function Lead({ s, next }: { s: PlanSession; next: boolean }) {
  const { colors } = useTheme();
  if (s.done) return <Mark testID={`status-${s.id}`} mark="check" tone={TYPE_TOKEN[s.type]} label="Done" />;
  if (next) return <View testID={`next-${s.id}`} style={{ width: 16, height: 16, borderRadius: 8, borderWidth: 2, borderColor: colors.text }} />;
  return null;
}

/** A strength row's line: what was logged on this phone, else how long and how many exercises. Null: the row's usual line. */
export function strengthLine(s: PlanSession): string | null {
  if (s.type !== 'strength') return null;
  if (s.loggedLine) return `Done · ${s.loggedLine}`;
  const n = s.done ? 0 : exercisesOf(s.detail?.steps ?? []).length;
  if (!n) return null;
  const count = `${n} ${n === 1 ? 'exercise' : 'exercises'}`;
  return s.minutes ? `About ${s.minutes} min · ${count}` : count;
}

export type DragHandlers = {
  onStart: (id: string) => void;
  onMove: (dy: number) => void;
  onEnd: () => void;
};

export function DayRow({ day, session, first, showDay = true, next = false, onOpen, onShare, onChange, onAction, drag, lifted = false, dropping, target = false, translate, onLayout, note = null }: {
  day: PlanDay;
  session: PlanSession | null;
  first: boolean;
  /** The day's name and date in the left column: its first row only (false for a second session on the day). */
  showDay?: boolean;
  /** Change how a run counted: the matching line's last word, and an action of the row. Absent: no link. */
  onChange?: (id: string) => void;
  /** The next session to run: the white ring before its type. */
  next?: boolean;
  onOpen?: (s: PlanSession) => void;
  /** Share this session as an image (Dec 7): the small icon at the row's top right, for a session still to come. Absent, no icon. */
  onShare?: (s: PlanSession) => void;
  /** The accessibility moves: -1 a day earlier, +1 a day later. */
  onAction?: (s: PlanSession, by: -1 | 1) => void;
  drag?: DragHandlers;
  lifted?: boolean;
  /** "dropping on Thu", while this row is being dragged. */
  dropping?: string | null;
  target?: boolean;
  translate?: Animated.Value;
  onLayout?: (e: LayoutChangeEvent) => void;
  /** The coach's one line (today's session, key sessions to come; features/today/coachNote.ts). Wraps, never cut. */
  note?: string | null;
}) {
  const { colors, derived } = useTheme();
  const started = useRef(false);   // lifted by the long press
  const panning = useRef(false);   // the pan responder has taken the touch
  const today = day.today;
  const s = session;
  const rest = s?.type === 'rest';
  const status = s ? statusWords(s) : null;
  const ran = s ? strengthLine(s) ?? doneLine(s) : null;
  // Over and Short say the same figures after their word, on one line.
  const inOutcome = !!ran && !!s && outcomeLine(s) != null;
  const label = s
    ? [`${day.dow.charAt(0)}${day.dow.slice(1).toLowerCase()} ${day.day}${today ? ', today' : ''}`, s.title, s.optional ? 'optional' : null, inOutcome ? null : unitText((ran ?? s.sub).replace(/ ?\/km/g, ' per km')),
      next ? 'next session' : null, status ?? (s.watch ? `Not on ${onWhat()}` : null),
      (() => { const o = outcomeLine(s); return o ? [o.word, o.detail ? unitText(o.detail.replace(/ ?\/km/g, ' per km')) : null].filter(Boolean).join(', ') : null; })(),
      s.matchLine ?? s.followup?.text ?? null, s.fromNote ?? null,
      s.alsoOn ? alsoWords(s.alsoOn) : null,
      note ? `Coach: ${note}` : null].filter(Boolean).join(', ')
    : `${day.dow} ${day.day}, nothing planned`;

  // The latest handlers, for the responder made once below.
  const latest = useRef({ drag, id: s?.id });
  latest.current = { drag, id: s?.id };
  const end = () => { panning.current = false; if (started.current) { started.current = false; latest.current.drag?.onEnd(); } };
  const responder = useMemo(() => PanResponder.create({
    // Only once the long press has lifted the row: before that, a press is a tap and a swipe scrolls.
    onMoveShouldSetPanResponderCapture: () => started.current,
    onPanResponderGrant: () => { panning.current = true; },
    onPanResponderMove: (_, g) => latest.current.drag?.onMove(g.dy),
    onPanResponderRelease: end,
    onPanResponderTerminate: end,
    onPanResponderTerminationRequest: () => false,
  }), []); // eslint-disable-line react-hooks/exhaustive-deps

  const movable = !!onAction && !!drag;
  const detail = s && !rest ? s.detail : null;
  const segments = detail ? structureSegments(detail.structure, s!.type) : [];
  const body = (
    <Animated.View
      onLayout={onLayout}
      testID={s ? `row-${s.id}` : `row-empty-${day.date}`}
      style={[{
        flexDirection: 'row', alignItems: 'flex-start', gap: 12, minHeight: 64, paddingVertical: 16, paddingHorizontal: 16,
        borderTopWidth: first ? 0 : 1, borderTopColor: colors.line,
      }, today && { ...outline(1.5, todayMark), borderRadius: layout.cardRadius, paddingVertical: 14.5, paddingHorizontal: 14.5 },
      target && !lifted && { backgroundColor: derived.band, borderRadius: layout.cardRadius },
      lifted && {
        backgroundColor: colors.surface, ...outline(2, colors.text), borderRadius: layout.cardRadius, zIndex: LIFTED_Z,
        paddingVertical: 14, paddingHorizontal: 14,
        transform: [{ translateY: translate ?? 0 }],
      }]}
    >
      <View style={{ width: 52, alignItems: 'center' }}>
        {showDay ? (
          <>
            <Text variant="label" tone="muted" maxFontSizeMultiplier={1.5}>{day.dow}</Text>
            <Text testID={today ? `today-date-${day.date}` : undefined} variant="t20" tone="text" numeric maxFontSizeMultiplier={1.5}
              style={today ? { color: todayMark } : undefined}>{day.day}</Text>
            {today ? <Text variant="label" tone="text" maxFontSizeMultiplier={1.5} style={{ fontWeight: '700', marginTop: 4, color: todayMark }}>Today</Text> : null}
          </>
        ) : null}
      </View>
      <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
        {!s || rest ? (
          <Text variant="t15" tone="muted">{s ? s.title : 'Nothing planned'}</Text>
        ) : (
          <>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <Lead s={s} next={next} />
              <TypeTag type={s.type} testID={`type-${s.id}`} />
              {s.optional ? <Text testID={`optional-${s.id}`} variant="t12" tone="muted">Optional</Text> : null}
              {onShare && !lifted ? (
                // The same share icon as Today's Next card: 20 pt, muted, in a 44 pt square that hangs outside the line, so the row is no taller.
                // It is a button inside the row's own button: a tap on it shares, a tap anywhere else opens the session.
                <View style={{ flex: 1, alignItems: 'flex-end' }}>
                  <IconButton icon="share" variant="share" label="Share this session" testID={`share-${s.id}`}
                    style={{ marginVertical: -(MIN_TOUCH - 18) / 2, marginRight: -(MIN_TOUCH - SHARE_GLYPH) / 2, zIndex: 1 }}
                    onPress={() => onShare(s)} />
                </View>
              ) : null}
            </View>
            <Text variant="t15" weight="semibold">{s.title}</Text>
            {inOutcome && !dropping ? null
              : <Text variant="t12" tone="text2" numeric>{dropping ? `${s.typeLabel} · ${dropping}` : ran ?? targetsLine(s)}</Text>}
            <OutcomeRow s={s} />
            <MatchLine id={s.id} {...matchPrompt(s)} note={s.fromNote} onChange={lifted ? undefined : onChange} />
            {s.alsoOn ? <Text testID={`also-${s.id}`} variant="t12" tone="warn" style={{ flexShrink: 1 }}>{alsoWords(s.alsoOn)}</Text> : null}
            <WatchLine s={s} />
            {note ? <Text testID={`note-${s.id}`} variant="t12" tone="muted" style={{ flexShrink: 1 }}>{note}</Text> : null}
            {segments.length ? (
              <View style={{ marginTop: 4 }}>
                <WorkoutBar testID={`bar-${s.id}`} segments={segments} label={detail!.legend.length ? detail!.legend.join(', ') : s.title} />
              </View>
            ) : null}
          </>
        )}
      </View>
      {s?.type === 'strength' && rowOpens(s) && !lifted ? <View style={{ alignSelf: 'center' }}><Icon name="chevronRight" size={16} tone="muted" /></View> : null}
      {movable ? <View style={{ alignSelf: 'center', paddingLeft: 4 }}><Icon name="grip" size={18} tone="muted" /></View> : null}
    </Animated.View>
  );

  if (!s) return <View accessible accessibilityLabel={label}>{body}</View>;
  const opens = rowOpens(s);
  const changes = !!onChange && !!matchPrompt(s).line;
  return (
    <View {...(drag ? responder.panHandlers : {})}>
      <Pressable
        accessibilityRole={opens ? 'button' : undefined}
        accessibilityLabel={label}
        accessibilityHint={movable ? 'Hold and drag to move, or use the actions' : undefined}
        // The share icon sits inside this button, where a screen reader may not reach it: the same share is an action of the row.
        accessibilityActions={movable || onShare || changes ? [
          ...(movable ? [{ name: 'earlier', label: 'Move a day earlier' }, { name: 'later', label: 'Move a day later' }] : []),
          ...(onShare ? [{ name: 'share', label: 'Share this session' }] : []),
          ...(changes ? [{ name: 'change', label: 'Change how this run counted' }] : []),
        ] : undefined}
        onAccessibilityAction={(e) => {
          if (e.nativeEvent.actionName === 'earlier') onAction?.(s, -1);
          if (e.nativeEvent.actionName === 'later') onAction?.(s, 1);
          if (e.nativeEvent.actionName === 'share') onShare?.(s);
          if (e.nativeEvent.actionName === 'change') onChange?.(s.id);
        }}
        onPress={opens ? () => onOpen?.(s) : undefined}
        onLongPress={drag ? () => { started.current = true; drag.onStart(s.id); } : undefined}
        // A long press let go without moving puts the row back down. When the pan
        // takes the touch, the press ends too; then the pan's release ends the drag.
        onPressOut={() => { if (started.current) setTimeout(() => { if (started.current && !panning.current) end(); }, 0); }}
        delayLongPress={LIFT_AFTER_MS}
        testID={`open-${s.id}`}
      >
        {body}
      </Pressable>
    </View>
  );
}

/**
 * A run or ride not on the plan (the web week's "Extra"), under its day's sessions: the word "Extra" (or "Ride") in the easy
 * colour, the run's name and "5.3 km · Not on the plan · 28:40". It counts in the week's done km. It opens its run; it is
 * never moved, so no grip and no drag. The day column is left empty: the day is named on its first row.
 */
export function ExtraRow({ day, extra, first, onOpen, onChange }: {
  day: PlanDay;
  extra: ExtraRun;
  first: boolean;
  onOpen?: (runId: string) => void;
  /** Change how it counted, or answer which session it was: the line's last word. */
  onChange?: (id: string) => void;
}) {
  const { colors } = useTheme();
  const line = extraLine(extra);
  const prompt = matchPrompt(extra);
  const label = [`${day.dow.charAt(0)}${day.dow.slice(1).toLowerCase()} ${day.day}`, extra.typeLabel, extra.title, unitText(line), prompt.line]
    .filter(Boolean).join(', ');
  const opens = !!extra.runId && !!onOpen;
  const changes = !!onChange && !!prompt.line;
  return (
    <Pressable
      testID={`extra-${extra.id}`}
      accessibilityRole={opens ? 'button' : undefined}
      accessibilityLabel={label}
      onPress={opens ? () => onOpen!(extra.runId!) : undefined}
      accessibilityActions={changes ? [{ name: 'change', label: extra.question ? 'Choose which session this was' : 'Change how this run counted' }] : undefined}
      onAccessibilityAction={(e) => { if (e.nativeEvent.actionName === 'change') onChange?.(extra.id); }}
    >
      <View style={{
        flexDirection: 'row', alignItems: 'flex-start', gap: 12, minHeight: 64, paddingVertical: 16, paddingHorizontal: 16,
        borderTopWidth: first ? 0 : 1, borderTopColor: colors.line,
      }}>
        <View style={{ width: 52 }} />
        <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
          <Text variant="t15" weight="semibold" tone={extra.sport === 'ride' ? 'muted' : 'easy'} style={{ fontWeight: '600' }}>{extra.typeLabel}</Text>
          <Text variant="t15" weight="semibold">{extra.title}</Text>
          <Text variant="t12" tone="text2" numeric>{line}</Text>
          <MatchLine id={extra.id} {...prompt} onChange={onChange} />
        </View>
      </View>
    </Pressable>
  );
}
