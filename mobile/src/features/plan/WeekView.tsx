// Plan · Week (build prompt, section 5.3): the title of the week shown ("Week 7 of 20 · Build",
// from the plan model, the same words Block says for the same dates) with small previous and next
// chevrons, a line saying what week it is ("Next week · 30 Nov to 6 Dec · ...") and, away from this
// week, a "Back to this week" target; seven rows of about 56 pt on one screen, a horizontal swipe
// between weeks, hold and drag to move a session (with the back-to-back warning before anything
// changes), "Life happened" and, on iOS, "New workout" (Android has the extended FAB instead).
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Animated, FlatList, Platform, Pressable, View } from 'react-native';

import { addDays } from '../../domain/format';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import { DayRow } from './DayRow';
import type { PlanSession, PlanVM, PlanWeek } from './model';
import { canMove } from './moves';
import { BACK_TO_THIS_WEEK, pendingSummary, planModel, spoken, summaryLine, THIS_WEEK, weekHeading, type PlanModel } from './planModel';
import type { Pending } from './PlanProvider';
import type { WeekSlots } from './useWeeks';
import type { SlotView } from './weekStore';
import type { PlanSummary } from './summary';
import { announce, useReduceMotion } from '../../ui/motion';

export type WeekActions = {
  open: (s: PlanSession) => void;
  move: (id: string, to: string) => void;
  moveAnyway: () => void;
  keep: () => void;
  undo: () => void;
  review: () => void;
  life: () => void;
  newWorkout: () => void;
};

type Layouts = Record<string, { y: number; h: number }>;

function WeekPage({ week, today, width, actions, onDragging, offscreen }: {
  week: PlanWeek; today: string; width: number; actions: WeekActions; onDragging: (on: boolean) => void;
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
  return (
    <View style={{ width, paddingHorizontal: 16 }} testID={`week-${week.start}`}
      importantForAccessibility={offscreen ? 'no-hide-descendants' : 'auto'} accessibilityElementsHidden={offscreen}>
      {week.days.map((day, i) => {
        const rows = day.sessions.length ? day.sessions : [null];
        return (
          <View key={day.date} testID={`day-${day.date}`} onLayout={(e) => { layouts.current[day.date] = { y: e.nativeEvent.layout.y, h: e.nativeEvent.layout.height }; }}>
            {rows.map((s, j) => {
              const movable = !!s && canMove(s, today);
              const isLifted = !!s && lifted?.id === s.id;
              return (
                <DayRow
                  key={s?.id ?? `empty-${day.date}`}
                  day={day}
                  session={s}
                  first={i === 0 && j === 0}
                  onOpen={actions.open}
                  onAction={movable ? (x, by) => actions.move(x.id, addDays(x.date, by)) : undefined}
                  drag={movable ? drag(day.date) : undefined}
                  lifted={isLifted}
                  dropping={isLifted && target ? `dropping on ${dayWord(target).charAt(0)}${dayWord(target).slice(1).toLowerCase()}` : null}
                  target={!!lifted && target === day.date && j === 0}
                  translate={isLifted ? translate : undefined}
                />
              );
            })}
          </View>
        );
      })}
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

const ROW = 56;
const PAGE_MIN = 7 * ROW;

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
      <View testID="week-loading" accessible accessibilityLabel="Loading this week" {...hide} style={{ width, paddingHorizontal: 16, minHeight: PAGE_MIN }}>
        {Array.from({ length: 7 }, (_, i) => (
          <View key={i} style={{ height: ROW, justifyContent: 'center' }}>
            <View style={{ height: ROW - 16, borderRadius: 8, backgroundColor: colors.surface }} />
          </View>
        ))}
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
    <View testID={words.id} {...hide} style={{ width, paddingHorizontal: 16, minHeight: PAGE_MIN, justifyContent: 'center', gap: 12 }}>
      <View style={{ padding: 16, gap: 12, borderRadius: 12, backgroundColor: colors.surface }}>
        {/* No live region: a change of state is said by WeekView's announce (iOS has none, and TalkBack would say it twice). */}
        <Text variant="body">{words.text}</Text>
        {words.retry ? <Button testID="week-retry" label={words.retry} onPress={onRetry} /> : null}
      </View>
    </View>
  );
}

export function WeekView({ vm, plan = null, shown, onShown, slots, pending, proposalText, width, os = Platform.OS, brand = true, accent = true, actions, onDragging }: {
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
  /** The banner's main button is the screen's one brand fill while a move waits (false while a sheet is open). */
  brand?: boolean;
  /** false while a sheet is open over Plan or a move waits for its decision: "New workout" loses its accent fill. */
  accent?: boolean;
  actions: WeekActions;
  onDragging: (on: boolean) => void;
}) {
  const { colors } = useTheme();
  const list = useRef<FlatList<string>>(null);
  const [dragging, setDragging] = useState(false);
  const model = useMemo(() => (plan ? planModel(plan, vm.today) : null), [plan, vm.today]);
  const mondays = useMemo(() => pagerMondays(vm.weeks, model, !!slots), [vm.weeks, model, slots]);
  const byStart = useMemo(() => new Map(vm.weeks.map((w) => [w.start, w])), [vm.weeks]);
  const found = mondays.indexOf(shown);
  const index = found < 0 ? Math.max(0, mondays.indexOf(vm.currentWeek)) : found;
  const monday = mondays[index] ?? shown;
  const current = mondays.indexOf(vm.currentWeek);
  const week = byStart.get(monday) ?? null;
  const last = mondays.length - 1;

  // Reduce Motion: the week changes in place instead of sliding.
  const reduceMotion = useReduceMotion();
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

  const setDrag = (on: boolean) => { setDragging(on); onDragging(on); };
  // The pages redraw when a week's sessions or a slot's state changed, not only when the week shown did.
  const drawn = useRef({ n: 0, weeks: vm.weeks, slots });
  if (drawn.current.weeks !== vm.weeks || drawn.current.slots !== slots) drawn.current = { n: drawn.current.n + 1, weeks: vm.weeks, slots };

  // The header never waits for the week's sessions: its title and number are the plan model's, the same as Block's.
  const head = weekHeading(model, monday, vm.currentWeek, week?.title ?? '');
  const summary = week ? week.summary : pendingSummary(model, monday);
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
  return (
    <View testID="week" style={{ gap: 8 }}>
      <View style={{ paddingHorizontal: 16 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
          {/* Wraps, never cut: "Week 12 of 25 · Race week" is two lines at 200% text. */}
          <Text variant="headline" accessibilityRole="header" testID="week-title" accessibilityLabel={spoken(head.title)} style={{ flexShrink: 1 }}>{head.title}</Text>
          <View style={{ flexDirection: 'row', alignItems: 'center' }}>
            <Pressable testID="week-prev" accessibilityRole="button" accessibilityLabel="Previous week" disabled={index === 0}
              onPress={() => go(mondays[index - 1])} style={{ width: MIN_TOUCH, height: MIN_TOUCH, alignItems: 'center', justifyContent: 'center', opacity: index === 0 ? 0.35 : 1 }}>
              <Icon name="chevronLeft" context="toolbar" />
            </Pressable>
            <Pressable testID="week-next" accessibilityRole="button" accessibilityLabel="Next week" disabled={index === last}
              onPress={() => go(mondays[index + 1])} style={{ width: MIN_TOUCH, height: MIN_TOUCH, alignItems: 'center', justifyContent: 'center', opacity: index === last ? 0.35 : 1 }}>
              <Icon name="chevronRight" context="toolbar" />
            </Pressable>
          </View>
        </View>
        <Text variant="footnote" tone="muted" numeric testID="week-summary">{summaryLine(summary, head)}</Text>
        {current < 0 ? null : head.isCurrent ? (
          // This week: nothing to go back to. Shown (so the header does not jump as weeks swipe), inert, and said as disabled.
          <View testID="week-this" accessible accessibilityRole="button" accessibilityLabel={THIS_WEEK} accessibilityState={{ disabled: true }} aria-disabled
            style={{ minHeight: MIN_TOUCH, flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start' }}>
            <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: colors.muted }} />
            <Text variant="subhead" tone="muted" style={{ fontWeight: '600' }}>{THIS_WEEK}</Text>
          </View>
        ) : (
          <Pressable testID="week-this" accessibilityRole="button" accessibilityLabel={BACK_TO_THIS_WEEK} onPress={() => go(vm.currentWeek)}
            style={{ minHeight: MIN_TOUCH, flexDirection: 'row', alignItems: 'center', gap: 4, alignSelf: 'flex-start' }}>
            <Icon name={head.delta > 0 ? 'chevronLeft' : 'chevronRight'} />
            <Text variant="subhead" style={{ fontWeight: '600' }}>{BACK_TO_THIS_WEEK}</Text>
          </Pressable>
        )}
      </View>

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
          if (w) return <WeekPage week={w} today={vm.today} width={width} actions={actions} onDragging={setDrag} offscreen={offscreen} />;
          const v = slots ? slots.view(item) : ({ kind: 'loading' } as const);
          if (v.kind === 'week') return <WeekPage week={v.week} today={vm.today} width={width} actions={actions} onDragging={setDrag} offscreen={offscreen} />;
          return <StatePage view={v} width={width} offscreen={offscreen} past={item < vm.currentWeek} onRetry={() => slots?.retry(item)} />;
        }}
        accessibilityLabel="Weeks"
      />

      <View style={{ paddingHorizontal: 16, gap: 8 }}>
        {pending?.kind === 'warn' ? (
          <View testID="drag-warning" accessibilityLiveRegion="polite" style={{ flexDirection: 'row', gap: 10, padding: 12, borderRadius: 12, backgroundColor: colors.warningTint }}>
            <Icon name="warning" tone="warning" />
            <View style={{ flex: 1, gap: 8 }}>
              <Text variant="subhead"><Text variant="subhead" style={{ fontWeight: '700' }}>{pending.title}</Text> {pending.words}</Text>
              <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
                <Button label="Move anyway" small full onPress={actions.moveAnyway} />
                <Button label={pending.keepLabel} kind="primary" brand={brand} small full onPress={actions.keep} />
              </View>
            </View>
          </View>
        ) : pending?.kind === 'refused' ? (
          <Pressable testID="drag-refused" accessibilityRole="button" accessibilityLiveRegion="polite" onPress={actions.keep}
            style={{ flexDirection: 'row', gap: 10, padding: 12, borderRadius: 12, backgroundColor: colors.warningTint, alignItems: 'center' }}>
            <Icon name="warning" tone="warning" />
            <Text variant="subhead" style={{ flex: 1 }}>{pending.message}</Text>
            <Text variant="subhead" style={{ fontWeight: '600' }}>OK</Text>
          </Pressable>
        ) : proposalText ? (
          <View testID="proposal" accessibilityLiveRegion="polite" style={{ gap: 8, padding: 12, borderRadius: 12, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.hairline }}>
            <Text variant="subhead">{proposalText} Nothing changes on your watch until you confirm.</Text>
            <View style={{ flexDirection: 'row', gap: 8 }}>
              <Button label="Undo" small full onPress={actions.undo} />
              <Button label="Review and send" kind="primary" brand={brand} small full onPress={actions.review} />
            </View>
          </View>
        ) : (
          <Text variant="caption" tone="muted" style={{ textAlign: 'center' }}>Swipe for other weeks. Hold and drag a session to move it.</Text>
        )}
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <Button label="Life happened" shape="rect" full onPress={actions.life} />
          {os === 'ios' ? <Button label="New workout" kind="accent" icon="add" full brand={accent} onPress={actions.newWorkout} /> : null}
        </View>
      </View>
    </View>
  );
}
