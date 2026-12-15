// Plan · Week (design N05, keeping #54): the header Block shares (PlanHeader: the title of the week shown,
// "Week 7 of 20 · Build", from the plan model, the same words Block says for the same dates, with round
// previous and next buttons, the days "Next week · 30 Nov to 6 Dec", "Back to this week" away from this
// week), the progress bar ("19 of 60 km", "1 of 2 hard"), the drag hint until it has been used or seen on a
// few launches (dragHint.ts), the days in one card (a horizontal swipe between
// weeks across the whole block, hold and drag to move a session, with the back-to-back warning before
// anything changes), then "Ask the coach" (the one primary), "New workout" and "Life happened", the
// Next week card and "Change this plan" ("Change or remove this plan" when the server can remove it).
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Animated, Easing, FlatList, Pressable, View } from 'react-native';

import { addDays } from '../../domain/format';
import { useTheme } from '../../theme/ThemeProvider';
import { layout } from '../../theme/calm';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { DayRow, ExtraRow, LIFTED_Z } from './DayRow';
import type { PlanSession, PlanVM, PlanWeek } from './model';
import { canMove } from './moves';
import { NextWeekCard } from './NextWeekCard';
import { PlanHeader } from './PlanHeader';
import { useDragHint } from './dragHint';
import { BACK_TO_THIS_WEEK, planModel, spoken, THIS_WEEK, weekHeading, weekRangeWords, weekTitle, type PlanModel } from './planModel';
import { hardWords, nextSessionId, plannedKmOf, progressKmWords, progressShare, weekProgress } from './weekProgress';
import type { Pending } from './PlanProvider';
import type { WeekSlots } from './useWeeks';
import type { SlotView } from './weekStore';
import type { PlanSummary } from './summary';
import { announce, useReduceMotion } from '../../ui/motion';
import { compactNote, noteContext } from '../today/coachNote';
import { isUpcoming } from '../share/model';
import { unitText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';

export type WeekActions = {
  open: (s: PlanSession) => void;
  /** Open a run not on the plan (an extra row) by its Garmin activity id. Absent: extra rows open nothing. */
  openRun?: (runId: string) => void;
  /** Share a session still to come as an image: the icon on its row (Dec 7). Absent, no row has the icon. */
  share?: (s: PlanSession) => void;
  /** Change how a run counted (matching): a matched row's "· Change", by the session's or the extra run's id. Absent: no Change. */
  changeMatch?: (id: string) => void;
  move: (id: string, to: string) => void;
  moveAnyway: () => void;
  keep: () => void;
  undo: () => void;
  review: () => void;
  life: () => void;
  newWorkout: () => void;
  /** "Ask the coach" (the Coach tab with a draft); absent, or with the coach off, "New workout" is the primary. */
  askCoach?: () => void;
  /** "Change this plan" (the Life happened sheet, which also holds Remove this plan when the server can remove it). */
  change?: () => void;
  /** The link's words: "Change or remove this plan" only when this server can remove the plan (removePlan.changeLinkLabel). */
  changeLabel?: string;
};

type Layouts = Record<string, { y: number; h: number }>;

function WeekPage({ week, today, width, actions, onDragging, offscreen, noteFor }: {
  week: PlanWeek; today: string; width: number; actions: WeekActions; onDragging: (on: boolean) => void;
  /** The coach's one line for a row (today's session and key sessions to come), with the Coach on. */
  noteFor?: (s: PlanSession) => string | null;
  /** Not the week on screen: hidden from screen readers (its days would be read under this week's heading). */
  offscreen: boolean;
}) {
  const layouts = useRef<Layouts>({});
  const translate = useRef(new Animated.Value(0)).current;
  const [lifted, setLifted] = useState<{ id: string; from: string } | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const targetRef = useRef<string | null>(null);
  // Read by the gesture's callbacks, which outlive the render they were made in.
  const liftedRef = useRef<string | null>(null);

  const dayAt = useCallback((from: string, dy: number): string | null => {
    const start = layouts.current[from];
    if (!start) return null;
    const centre = start.y + dy + start.h / 2;
    const hit = Object.entries(layouts.current).find(([, l]) => centre >= l.y && centre < l.y + l.h);
    return hit ? hit[0] : null;
  }, []);

  const drag = (from: string) => ({
    onStart: (id: string) => { liftedRef.current = id; setLifted({ id, from }); onDragging(true); },
    onMove: (dy: number) => {
      translate.setValue(dy);
      const at = dayAt(from, dy);
      if (at !== targetRef.current) { targetRef.current = at; setTarget(at); }
    },
    onEnd: () => {
      const to = targetRef.current;
      const id = liftedRef.current;
      liftedRef.current = null;
      translate.setValue(0);
      targetRef.current = null;
      setTarget(null);
      setLifted(null);
      onDragging(false);
      if (id && to && to !== from) actions.move(id, to);
    },
  });

  const dayWord = (iso: string) => week.days.find((d) => d.date === iso)?.dow ?? '';
  const next = nextSessionId(week, today);
  return (
    <View style={{ width, paddingHorizontal: layout.screenMargin }} testID={`week-${week.start}`}
      importantForAccessibility={offscreen ? 'no-hide-descendants' : 'auto'} accessibilityElementsHidden={offscreen}>
      <Card style={{ padding: 0, gap: 0 }}>
      {week.days.map((day, i) => {
        const rows = day.sessions.length ? day.sessions : [null];
        return (
          // The day holding the held row is drawn over the days around it while it is dragged: zIndex counts among siblings, so it is
          // set here on the day, not only on the row inside its Pressable (where it had no siblings). Android orders drawing by zIndex
          // too; no elevation (it would draw a shadow, and the design has none).
          <View key={day.date} testID={`day-${day.date}`} onLayout={(e) => { layouts.current[day.date] = { y: e.nativeEvent.layout.y, h: e.nativeEvent.layout.height }; }}
            style={lifted && lifted.from === day.date ? { zIndex: LIFTED_Z } : undefined}>
            {rows.map((s, j) => {
              const movable = !!s && canMove(s, today);
              const isLifted = !!s && lifted?.id === s.id;
              return (
                <DayRow
                  key={s?.id ?? `empty-${day.date}`}
                  day={day}
                  session={s}
                  first={i === 0 && j === 0}
                  // The day is named on its first row only: a second session on it (a moved run) sits under it, as on the web.
                  showDay={j === 0}
                  next={!!s && s.id === next}
                  onChange={actions.changeMatch}
                  onOpen={actions.open}
                  // The share sheet's own rule (app/(tabs)/plan/share.tsx): a session still to come, never a rest day or a recorded run.
                  onShare={actions.share && s && !s.done && s.type !== 'rest' && isUpcoming(s.date, today) ? actions.share : undefined}
                  onAction={movable ? (x, by) => actions.move(x.id, addDays(x.date, by)) : undefined}
                  drag={movable ? drag(day.date) : undefined}
                  lifted={isLifted}
                  dropping={isLifted && target ? `dropping on ${dayWord(target).charAt(0)}${dayWord(target).slice(1).toLowerCase()}` : null}
                  target={!!lifted && target === day.date && j === 0}
                  translate={isLifted ? translate : undefined}
                  note={s && noteFor ? noteFor(s) : null}
                />
              );
            })}
            {(day.extras ?? []).map((x) => (
              <ExtraRow key={x.id} day={day} extra={x} first={false} onOpen={actions.openRun} onChange={actions.changeMatch} />
            ))}
          </View>
        );
      })}
      </Card>
    </View>
  );
}

/** One page per Monday of the plan, from the first of the window or week 1 to the last of the window or the race week: the whole block, at one week a page. */
export function pagerMondays(weeks: PlanWeek[], model: PlanModel | null, wide: boolean): string[] {
  const held = weeks.map((w) => w.start);
  if (!wide || !model || !model.start || model.source === 'block' || !held.length) return held;
  const last = addDays(model.start, 7 * (model.weeks - 1));
  const from = held[0] < model.start ? held[0] : model.start;
  const to = held[held.length - 1] > last ? held[held.length - 1] : last;
  const out: string[] = [];
  for (let m = from; m <= to; m = addDays(m, 7)) out.push(m);
  return out;
}

/** "19 of 60 km" with its first number in the text colour and semibold, the rest in text2. */
function boldFirst(words: string) {
  const m = /^(\S+)(.*)$/.exec(words);
  if (!m) return words;
  return <><Text variant="t15" weight="semibold" numeric>{m[1]}</Text>{m[2]}</>;
}

export const NOT_YET = 'This week’s sessions aren’t available yet.';
export const NOT_SHOWN = 'Sessions from this week aren’t shown.';
/** What a screen reader is told when the week shown settles into a state (the visible words are the page's own). */
export const STATE_WORDS: Partial<Record<SlotView['kind'] | 'loaded' | 'retrying', string>> = {
  loaded: 'Week loaded.',
  retrying: 'Loading this week.',
  error: 'Couldn’t load this week. Retry is below.',
  offline: 'You’re offline. This week isn’t saved on your phone yet.',
  unsupported: 'This week isn’t available from this server yet.',
};

const ROW = 64;
const PAGE_MIN = 7 * ROW;
/** How long the pager takes to grow or shrink to the next week's height. */
export const PAGER_RESIZE_MS = 220;
const PAGE_MEASURE = { alignSelf: 'flex-start' } as const;

/**
 * The pager's height: the week shown's own (measured), animated from one week's to the next's. Null until the first is measured
 * (the list then sizes itself). Reduce Motion: it changes at once.
 */
export function usePagerHeight(target: number | undefined, reduceMotion: boolean): Animated.Value | null {
  const value = useRef<Animated.Value | null>(null);
  if (value.current == null && target) value.current = new Animated.Value(target);
  useEffect(() => {
    const v = value.current;
    if (!v || !target) return;
    if (reduceMotion) { v.setValue(target); return; }
    const run = Animated.timing(v, { toValue: target, duration: PAGER_RESIZE_MS, easing: Easing.out(Easing.cubic), useNativeDriver: false });
    run.start();
    return () => run.stop();
  }, [target, reduceMotion]);
  return value.current;
}

/**
 * The page of a week that is not in the window and has no sessions to draw: seven skeleton rows while it loads (never a blank),
 * and, when it cannot be had, what is true and the one thing to do. Never another week's sessions and never invented ones.
 */
function StatePage({ view, width, onRetry, offscreen, past }: {
  view: Exclude<SlotView, { kind: 'week' }>; width: number; onRetry: () => void; offscreen: boolean;
  /** The week is before this one: its sessions will not arrive later, so the words do not say "yet". */
  past: boolean;
}) {
  const { colors } = useTheme();
  const hide = { importantForAccessibility: offscreen ? 'no-hide-descendants' : 'auto', accessibilityElementsHidden: offscreen } as const;
  if (view.kind === 'loading') {
    return (
      <View testID="week-loading" accessible accessibilityLabel="Loading this week" {...hide} style={{ width, paddingHorizontal: layout.screenMargin, minHeight: PAGE_MIN }}>
        <View style={{ borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, paddingHorizontal: layout.cardPadding }}>
          {Array.from({ length: 7 }, (_, i) => (
            <View key={i} style={{ height: ROW, justifyContent: 'center', borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
              <View style={{ height: 12, width: '60%', borderRadius: 6, backgroundColor: colors.line }} />
            </View>
          ))}
        </View>
      </View>
    );
  }
  const words = {
    error: { id: 'week-error', text: 'Couldn’t load this week.', retry: 'Retry' },
    offline: { id: 'week-offline', text: 'You’re offline. This week isn’t saved on your phone yet.', retry: 'Try again' },
    unsupported: { id: 'week-unavailable', text: 'This week isn’t available from this server yet.', retry: null },
    outside: { id: 'week-outside', text: 'Nothing is planned this week.', retry: null },
    not_read: { id: 'week-not-read', text: past ? NOT_SHOWN : NOT_YET, retry: null },
  }[view.kind];
  return (
    <View testID={words.id} {...hide} style={{ width, paddingHorizontal: layout.screenMargin, minHeight: PAGE_MIN, justifyContent: 'center', gap: 12 }}>
      <View style={{ padding: layout.cardPadding, gap: 12, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface }}>
        {/* No live region: a change of state is said by WeekView's announce (iOS has none, and TalkBack would say it twice). */}
        <Text variant="t15">{words.text}</Text>
        {words.retry ? <Button testID="week-retry" label={words.retry} onPress={onRetry} /> : null}
      </View>
    </View>
  );
}

export function WeekView({ vm, plan = null, shown, onShown, slots, pending, proposalText, width, brand = true, accent = true, coach = false, actions, onDragging }: {
  vm: PlanVM;
  /** The plan in one object, when the payload has it: the header's title comes from it (the server's per-week title is the fallback for an older server). */
  plan?: PlanSummary | null;
  /** The Monday of the week shown. */
  shown: string;
  onShown: (monday: string) => void;
  /** The weeks outside the window, fetched as they are swiped to (PlanProvider). Without it the pages are the window's. */
  slots?: WeekSlots;
  pending: Pending | null;
  /** "Moving tempo from Fri to Thu.", while a move waits for its confirm. */
  proposalText: string | null;
  width: number;
  os?: string;
  /** The banner's main button is the screen's one accent fill while a move waits (false while a sheet is open). */
  brand?: boolean;
  /** false while a sheet is open over Plan or a move waits for its decision: "New workout" loses its accent fill. */
  accent?: boolean;
  /** coach_enabled: "Ask the coach" is the primary; off, "New workout" is. */
  coach?: boolean;
  actions: WeekActions;
  onDragging: (on: boolean) => void;
}) {
  const { colors } = useTheme();
  const list = useRef<FlatList<string>>(null);
  const [dragging, setDragging] = useState(false);
  // Each page's own height: the pager is as tall as the week shown (a longer week beside it does not leave a gap under this one).
  const [heights, setHeights] = useState<Record<string, number>>({});
  const measured = useCallback((m: string, h: number) => setHeights((was) => (Math.abs((was[m] ?? 0) - h) < 1 ? was : { ...was, [m]: h })), []);
  const model = useMemo(() => (plan ? planModel(plan, vm.today) : null), [plan, vm.today]);
  const mondays = useMemo(() => pagerMondays(vm.weeks, model, !!slots), [vm.weeks, model, slots]);
  // The coach's one line on today's card and the key sessions to come (coachNote.ts), only with the Coach on.
  const noteFor = useMemo(() => {
    if (!coach) return undefined;
    const ctx = noteContext(plan, vm.today);
    return (s: PlanSession) => compactNote(s, vm.today, ctx);
  }, [coach, plan, vm.today]);
  const byStart = useMemo(() => new Map(vm.weeks.map((w) => [w.start, w])), [vm.weeks]);
  const found = mondays.indexOf(shown);
  const index = found < 0 ? Math.max(0, mondays.indexOf(vm.currentWeek)) : found;
  const monday = mondays[index] ?? shown;
  const current = mondays.indexOf(vm.currentWeek);
  const week = byStart.get(monday) ?? null;
  const last = mondays.length - 1;

  // Reduce Motion: the week changes in place instead of sliding, and the pager's height jumps instead of animating.
  const reduceMotion = useReduceMotion();
  const pagerHeight = usePagerHeight(heights[monday], reduceMotion);
  const go = useCallback((to: string) => {
    const i = mondays.indexOf(to);
    if (i < 0) return;
    onShown(to);
    list.current?.scrollToIndex({ index: i, animated: !reduceMotion });
  }, [mondays, onShown, reduceMotion]);

  // The pages move when the list does (the window rolled on, or the weeks of the whole block arrived): keep the one shown on screen.
  const firstMonday = mondays[0];
  useEffect(() => { list.current?.scrollToIndex({ index, animated: false }); }, [width, firstMonday]); // eslint-disable-line react-hooks/exhaustive-deps

  const mondaysRef = useRef(mondays);
  mondaysRef.current = mondays;
  const onShownRef = useRef(onShown);
  onShownRef.current = onShown;
  const onViewable = useRef(({ viewableItems }: { viewableItems: { index?: number | null; isViewable: boolean }[] }) => {
    const first = viewableItems.find((v) => v.isViewable);
    const m = first?.index != null ? mondaysRef.current[first.index] : undefined;
    if (m) onShownRef.current(m);
  }).current;

  // The week shown and the ones beside it are asked for as soon as they are shown, and a week that failed is looked at again.
  useEffect(() => { slots?.want(monday, true); }, [monday, slots?.want]); // eslint-disable-line react-hooks/exhaustive-deps

  const dragHint = useDragHint();
  const setDrag = (on: boolean) => { setDragging(on); onDragging(on); if (on) dragHint.dragged(); };
  // The pages redraw when a week's sessions or a slot's state changed, not only when the week shown did.
  const drawn = useRef({ n: 0, weeks: vm.weeks, slots });
  if (drawn.current.weeks !== vm.weeks || drawn.current.slots !== slots) drawn.current = { n: drawn.current.n + 1, weeks: vm.weeks, slots };

  // The header never waits for the week's sessions: its title and number are the plan model's, the same as Block's.
  useUnits();
  const head = weekHeading(model, monday, vm.currentWeek, week?.title ?? '');
  const progress = weekProgress(week, model, monday);
  // The second line: the days ("Next week · 30 Nov to 6 Dec"). With no plan object (an older server) the server's own
  // line stands, as it was, and there is no bar.
  const ownLine = !!model && model.source !== 'block';
  const rangeLine = [head.relativeWord, weekRangeWords(monday)].filter(Boolean).join(' · ');
  const secondLine = ownLine || !week ? rangeLine : head.relativeWord ? `${head.relativeWord} · ${week.summary}` : week.summary;
  const kmWords = ownLine ? progressKmWords(progress) : null;
  const kmLine = kmWords ? unitText(kmWords) : null;  // split into a bold figure and the rest below, so it is turned whole, here
  const hardLine = ownLine ? hardWords(progress) : null;
  const share = ownLine ? progressShare(progress) : null;
  // Next week: the card under this week, while the plan has a week after it.
  const nextMonday = index < last ? mondays[index + 1] : null;
  const showNext = head.isCurrent && !!nextMonday && !!model && !!model.start && weekTitle(model, nextMonday).startsWith('Week');
  const nextView = nextMonday && !byStart.get(nextMonday) && slots ? slots.view(nextMonday) : null;
  const nextHeld = nextMonday ? byStart.get(nextMonday) ?? (nextView?.kind === 'week' ? nextView.week : null) : null;
  const nextState = nextMonday && !nextHeld ? (nextView && nextView.kind !== 'week' ? nextView.kind : 'loading') : null;
  const primaryCoach = coach && !!actions.askCoach;
  const deciding = pending?.kind === 'warn' || !!proposalText;
  // A swipe changes what the header means (the week, "Next week", the way back), so it is said when it changes, once, on both
  // platforms: the title carries no live region of its own (TalkBack would say it twice). The week shown settling (loaded, failed,
  // offline, not on this server, looked at again) is said with it, as one announcement, for the week on screen only; loading says
  // nothing by itself, the header was just announced.
  const headerWords = head.title ? `${spoken(head.title)}${head.relativeWord ? `. ${head.relativeWord}` : ''}` : null;
  const kind: SlotView['kind'] = week ? 'week' : slots ? slots.view(monday).kind : 'loading';
  const said = useRef<{ monday: string; kind: SlotView['kind']; header: string | null } | null>(null);
  useEffect(() => {
    const before = said.current;
    said.current = { monday, kind, header: headerWords };
    if (!before) return;
    const parts: string[] = [];
    if (headerWords && headerWords !== before.header) parts.push(headerWords);
    const same = before.monday === monday;
    if (same && kind === 'week' && before.kind === 'loading') parts.push(STATE_WORDS.loaded!);
    else if (same && kind === 'loading' && (before.kind === 'error' || before.kind === 'offline')) parts.push(STATE_WORDS.retrying!);
    else if ((!same || kind !== before.kind) && kind !== 'week' && kind !== 'loading' && STATE_WORDS[kind]) parts.push(STATE_WORDS[kind]!);
    if (parts.length) announce(parts.join(' '));
  }, [monday, kind, headerWords]);
  if (!head.title && !week) return null;
  // The drag hint: until the runner has moved a session, or seen it on a few launches (dragHint.ts).
  const hint = dragHint.shown && !deciding && pending?.kind !== 'refused' && !!week;
  return (
    <View testID="week" style={{ gap: 16 }}>
      <PlanHeader
        title={head.title} titleLabel={spoken(head.title)} titleID="week-title" subtitle={secondLine} subtitleID="week-summary"
        right={(
          <>
            <IconButton testID="week-prev" variant="round" icon="chevronLeft" label="Previous week" disabled={index === 0} onPress={() => go(mondays[index - 1])} />
            <IconButton testID="week-next" variant="round" icon="chevronRight" label="Next week" disabled={index === last} onPress={() => go(mondays[index + 1])} />
          </>
        )}
        meta={current < 0 ? null : head.isCurrent ? (
          // This week: nothing to go back to. A quiet caps label (so the header says where it is), inert, and said as disabled.
          <View testID="week-this" accessible accessibilityRole="button" accessibilityLabel={THIS_WEEK} accessibilityState={{ disabled: true }} aria-disabled
            style={{ alignSelf: 'flex-start', minHeight: MIN_TOUCH, justifyContent: 'center', marginVertical: -8 }}>
            <Text variant="label">{THIS_WEEK}</Text>
          </View>
        ) : (
          <TextLink testID="week-this" label={BACK_TO_THIS_WEEK} onPress={() => go(vm.currentWeek)} style={{ marginVertical: -8 }} />
        )}
      />
      {kmLine || hardLine || hint ? (
        <View style={{ paddingHorizontal: layout.screenMargin, gap: 12 }}>
          {kmLine || hardLine ? (
            <View testID="week-progress" accessible accessibilityLabel={[kmLine, hardLine].filter(Boolean).join(', ')} style={{ gap: 8 }}>
              {share != null ? (
                <View testID="week-progress-bar" style={{ height: 8, borderRadius: 4, backgroundColor: colors.line, overflow: 'hidden' }}>
                  <View style={{ width: `${Math.round(share * 1000) / 10}%`, height: 8, borderRadius: 4, backgroundColor: colors.text }} />
                </View>
              ) : null}
              <View style={{ flexDirection: 'row', justifyContent: 'space-between', flexWrap: 'wrap', columnGap: 12 }}>
                {kmLine ? <Text testID="week-km" variant="t15" tone="text2" numeric>{boldFirst(kmLine)}</Text> : <View />}
                {hardLine ? <Text testID="week-hard" variant="t15" tone="text2" numeric>{boldFirst(hardLine)}</Text> : null}
              </View>
            </View>
          ) : null}
          {hint ? (
            <View testID="drag-hint" style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <Icon name="grip" size={14} tone="muted" />
              <Text variant="t12" tone="muted" style={{ flexShrink: 1 }}>Hold a session, then drag it to another day.</Text>
            </View>
          ) : null}
        </View>
      ) : null}

      {/* As tall as the week shown, animating to the next week's height on a swipe: a short week leaves no gap under it. */}
      <Animated.View testID="week-pager" style={pagerHeight != null ? { height: pagerHeight } : undefined}>
      <FlatList
        ref={list}
        data={mondays}
        horizontal
        pagingEnabled
        scrollEnabled={!dragging}
        showsHorizontalScrollIndicator={false}
        keyExtractor={(m) => m}
        initialScrollIndex={index}
        initialNumToRender={3}
        windowSize={5}
        maxToRenderPerBatch={2}
        getItemLayout={(_, i) => ({ length: width, offset: width * i, index: i })}
        onViewableItemsChanged={onViewable}
        viewabilityConfig={{ itemVisiblePercentThreshold: 60 }}
        extraData={`${monday}:${drawn.current.n}`}
        renderItem={({ item }) => {
          const w = byStart.get(item);
          const offscreen = item !== monday;
          const v = w ? null : slots ? slots.view(item) : ({ kind: 'loading' } as const);
          const page = w ? <WeekPage week={w} today={vm.today} width={width} actions={actions} onDragging={setDrag} offscreen={offscreen} noteFor={noteFor} />
            : v!.kind === 'week' ? <WeekPage week={v!.week} today={vm.today} width={width} actions={actions} onDragging={setDrag} offscreen={offscreen} noteFor={noteFor} />
              : <StatePage view={v!} width={width} offscreen={offscreen} past={item < vm.currentWeek} onRetry={() => slots?.retry(item)} />;
          // alignSelf flex-start: a horizontal list's cell is a row that stretches its children to the tallest page, so without it
          // every page measured as tall as the longest week (on the phone; the web build happened to measure each page's own).
          return <View testID={`week-page-${item}`} style={PAGE_MEASURE} onLayout={(e) => measured(item, e.nativeEvent.layout.height)}>{page}</View>;
        }}
        accessibilityLabel="Weeks"
        style={pagerHeight != null ? { flexGrow: 0, height: '100%' } : undefined}
      />
      </Animated.View>

      <View style={{ paddingHorizontal: layout.screenMargin, gap: 16 }}>
        {pending?.kind === 'warn' ? (
          <View testID="drag-warning" accessibilityLiveRegion="polite" style={{ flexDirection: 'row', gap: 12, padding: 16, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface }}>
            <Mark mark="bang" tone="warn" />
            <View style={{ flex: 1, gap: 12 }}>
              <Text variant="t15"><Text variant="t15" weight="semibold">{pending.title}</Text> {pending.words}</Text>
              <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
                <Button label="Move anyway" small full onPress={actions.moveAnyway} />
                <Button label={pending.keepLabel} kind="primary" brand={brand} small full onPress={actions.keep} />
              </View>
            </View>
          </View>
        ) : pending?.kind === 'refused' ? (
          <Pressable testID="drag-refused" accessibilityRole="button" accessibilityLiveRegion="polite" onPress={actions.keep}
            style={{ flexDirection: 'row', gap: 12, padding: layout.cardPadding, minHeight: MIN_TOUCH, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, alignItems: 'center' }}>
            <Mark mark="bang" tone="warn" />
            <Text variant="t15" style={{ flex: 1 }}>{pending.message}</Text>
            <Text variant="t15" weight="semibold">OK</Text>
          </Pressable>
        ) : proposalText ? (
          <View testID="proposal" accessibilityLiveRegion="polite" style={{ gap: 12, padding: 16, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface }}>
            <Text variant="t15">{proposalText} Nothing changes on your watch until you confirm.</Text>
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <Button label="Undo" small full onPress={actions.undo} />
              <Button label="Review and send" kind="primary" brand={brand} small full onPress={actions.review} />
            </View>
          </View>
        ) : (
          <Text testID="swipe-hint" variant="t12" tone="muted" style={{ textAlign: 'center' }}>Swipe for other weeks.</Text>
        )}
        <View style={{ gap: 12 }}>
          <Text variant="t15" tone="text2">Change anything here and the watch follows.</Text>
          {/* The screen's one fill: "Ask the coach" (coach on) or "New workout"; it loses its fill while a move waits for its decision or a sheet is open. */}
          {primaryCoach ? <Button label="Ask the coach" kind="primary" full brand={accent} onPress={actions.askCoach} /> : null}
          <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
            {primaryCoach ? <Button label="New workout" icon="add" small full onPress={actions.newWorkout} />
              : <Button label="New workout" kind="primary" icon="add" small full brand={accent} onPress={actions.newWorkout} />}
            <Button label="Life happened" small full onPress={actions.life} />
          </View>
        </View>
        {showNext && nextMonday ? (
          <NextWeekCard title={weekTitle(model!, nextMonday)} range={weekRangeWords(nextMonday)} plannedKm={nextHeld?.plannedKm ?? plannedKmOf(model, nextMonday)}
            week={nextHeld && nextHeld.days.length ? nextHeld : null}
            state={nextState} onSee={() => go(nextMonday)} />
        ) : null}
        {actions.change ? <TextLink testID="plan-change" label={actions.changeLabel ?? 'Change this plan'} chevron={false} onPress={actions.change} /> : null}
      </View>
    </View>
  );
}
