// The workout in progress (design WF02 to WF08): a header that stays, a card for each exercise, the keypad over it when a
// number is being changed, and the rest docked at the foot. It draws a workout and says what was pressed; the workout
// itself lives in StrengthProvider, so leaving this screen changes nothing.
import { useCallback, useEffect, useMemo, useRef, useState, type ComponentRef } from 'react';
import { ScrollView, useWindowDimensions, View, type LayoutChangeEvent } from 'react-native';

import { mmss } from '../../domain/format';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { IconButton } from '../../ui/IconButton';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import type { Field } from './entry';
import { ExerciseCard, STACK_AT } from './ExerciseCard';
import { lastOf } from './history';
import { Keypad } from './Keypad';
import {
  addSet, allSets, currentSet, doneCount, editSet, elapsed, endRest, isDone, nudgeRest, removeSet, restLeft, tickSet, untickSet,
  type StrengthExercise, type StrengthSet, type Workout,
} from './model';
import { Banner, useEdges } from './parts';
import { RestBar } from './RestBar';
import { useSecond } from './StrengthProvider';
import { ADDING_NOTE } from './watch';
import type { WeightUnit } from './weight';

/** The rest bar's height, kept free under the list all the time, so a rest starting or ending moves nothing. */
const REST_ROOM = 84;

export type ActiveActions = {
  change: (f: (w: Workout) => Workout) => void;
  minimise: () => void;
  options: () => void;
  finish: () => void;
  exercise: (id: string) => void;
  equipment: (id: string) => void;
  add: () => void;
};

/** The clock and the count, redrawn each second on their own: the list under them isn't. */
function Header({ w, actions }: { w: Workout; actions: ActiveActions }) {
  const { colors } = useTheme();
  const edges = useEdges();
  const now = useSecond(w.runningSince != null);
  const secs = elapsed(w, Math.max(now, w.runningSince ?? 0)), sets = allSets(w).length;
  return (
    <View style={{ paddingTop: edges.top, borderBottomWidth: 1, borderBottomColor: colors.line, backgroundColor: colors.bg }}>
      <View style={{ ...READABLE, flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 8, paddingLeft: 6, paddingRight: layout.screenMargin }}>
        <IconButton icon="chevronDown" label="Minimise workout" testID="workout-minimise" onPress={actions.minimise} />
        <View accessible accessibilityRole="header" accessibilityLabel={`${w.title}, ${mmss(secs)}, ${doneCount(w)} of ${sets} sets`} style={{ flex: 1, minWidth: 0 }}>
          <Text variant="t15" weight="semibold" own maxFontSizeMultiplier={1.5}>{w.title}</Text>
          <Text testID="workout-clock" variant="t12" mono numeric tone="muted" maxFontSizeMultiplier={1.5}>{`${mmss(secs)} · ${doneCount(w)} of ${sets} sets`}</Text>
        </View>
        <IconButton icon="more" label="Workout options" testID="workout-options" onPress={actions.options} />
        <Button label="Finish" small onPress={actions.finish} />
      </View>
    </View>
  );
}

function Rest({ w, brand, change, onHeight }: { w: Workout; brand: boolean; change: ActiveActions['change']; onHeight: (h: number) => void }) {
  const edges = useEdges();
  const now = useSecond(true);
  const left = restLeft(w, now) ?? 0;
  const next = currentSet(w);
  return (
    <View pointerEvents="box-none" onLayout={(ev) => onHeight(ev.nativeEvent.layout.height)}
      style={{ position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: 10, paddingBottom: Math.max(10, edges.bottom) }}>
      <View style={READABLE}>
        <RestBar brand={brand} left={left} total={w.rest!.total} next={next ? `${next.exercise.name}, set ${next.index + 1}` : null}
          onNudge={(by) => change((x) => nudgeRest(x, by, Date.now()))} onSkip={() => change(endRest)} />
      </View>
    </View>
  );
}

export function ActiveView({ w, saved, unit, step, offline, unsaved, brand = true, actions }: {
  w: Workout; saved: Workout[]; unit: WeightUnit; step: number; offline: boolean; unsaved: boolean;
  /** false while a sheet is open over it. */
  brand?: boolean; actions: ActiveActions;
}) {
  const { colors } = useTheme();
  const edges = useEdges();
  const { fontScale } = useWindowDimensions();
  const stacked = fontScale > STACK_AT;
  const current = currentSet(w);
  const currentId = current?.set.id ?? null;
  const [pad, setPad] = useState<{ exerciseId: string; setId: string; field: Field; log: boolean } | null>(null);
  const last = useMemo(() => new Map(w.exercises.map((e) => [e.id, lastOf(saved, e)])), [w.exercises, saved]);
  const { change } = actions;

  // One set at a time has its Delete showing, and any other press puts it away.
  const [open, setOpen] = useState<string | null>(null);
  const onTick = useCallback((e: StrengthExercise, s: StrengthSet) => {
    setOpen(null);
    if (isDone(s)) { change((x) => untickSet(x, e.id, s.id)); return; }
    // A weight that was never given: asked for once, before the set is logged without one.
    if (e.load !== 'body' && s.kg == null) { setPad({ exerciseId: e.id, setId: s.id, field: 'weight', log: true }); return; }
    change((x) => tickSet(x, e.id, s.id, Date.now()));
  }, [change]);
  const onEdit = useCallback((e: StrengthExercise, s: StrengthSet, field: Field) => { setOpen(null); setPad({ exerciseId: e.id, setId: s.id, field, log: false }); }, []);
  const onDelete = useCallback((e: StrengthExercise, s: StrengthSet) => { setOpen(null); change((x) => removeSet(x, e.id, s.id)); }, [change]);
  const onAdd = useCallback((e: StrengthExercise) => change((x) => addSet(x, e.id)), [change]);

  // Where the list is, is the runner's: ticking a set or a rest ending never moves it. Only opening it part way through
  // does, to the set to do next, and adding an exercise, to that.
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const at = useRef({ y: 0, height: 0, cards: new Map<string, number>(), rows: new Map<string, number>(), sets: new Map<string, { y: number; height: number }>() }).current;
  const [bar, setBar] = useState(0);
  const currentExercise = current?.exercise.id ?? null;
  // An exercise just added goes to the end of the list: it is brought into view, and the set to do next isn't until that changes.
  const known = useRef<Set<string> | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  useEffect(() => {
    const before = known.current;
    known.current = new Set(w.exercises.map((e) => e.id));
    const fresh = before ? w.exercises.find((e) => e.added && !before.has(e.id)) : undefined;
    if (fresh) setAdded(fresh.id);
  }, [w.exercises]);
  useEffect(() => {
    if (!added) return undefined;
    const t = setTimeout(() => {
      const card = at.cards.get(added);
      if (card != null) scroll.current?.scrollTo({ y: Math.max(0, card - 12), animated: true });
      setAdded(null);
    }, 250);
    return () => clearTimeout(t);
  }, [added, at]);
  useEffect(() => {
    if (!currentId || !currentExercise) return undefined;
    const t = setTimeout(() => {
      const card = at.cards.get(currentExercise), rows = at.rows.get(currentExercise), set = at.sets.get(currentId);
      if (card == null || rows == null || !set || !at.height) return;
      const under = card + rows + set.y + set.height + 12 - (at.height - (w.rest ? REST_ROOM : 0));
      if (under > at.y) scroll.current?.scrollTo({ y: under, animated: false });
    }, 60);
    return () => clearTimeout(t);
  }, [at]); // eslint-disable-line react-hooks/exhaustive-deps
  const measure = (map: Map<string, number>, id: string) => (ev: LayoutChangeEvent) => { map.set(id, ev.nativeEvent.layout.y); };

  const padded = pad ? w.exercises.find((e) => e.id === pad.exerciseId) : undefined;
  const index = padded?.sets.findIndex((s) => s.id === pad!.setId) ?? -1;
  return (
    <View testID="workout" style={{ flex: 1, backgroundColor: colors.bg }}>
      <View style={{ flex: 1 }} importantForAccessibility={pad ? 'no-hide-descendants' : 'auto'} accessibilityElementsHidden={!!pad}>
        <Header w={w} actions={actions} />
        <View style={{ flex: 1 }}>
          <ScrollView ref={scroll} testID="workout-list" scrollEventThrottle={64} onScrollBeginDrag={() => setOpen(null)} onScroll={(ev) => { at.y = ev.nativeEvent.contentOffset.y; }} onLayout={(ev) => { at.height = ev.nativeEvent.layout.height; }}
            contentContainerStyle={{ ...READABLE, gap: 12, paddingHorizontal: layout.screenMargin, paddingTop: 12, paddingBottom: Math.max(REST_ROOM, bar) + edges.bottom + 16 }}>
            {w.past && w.exercises.length ? <Banner testID="workout-adding">{ADDING_NOTE}</Banner> : null}
            {offline ? <Banner testID="workout-offline" icon="cloudOff">Offline. Sets save on this phone and sync when you’re back online.</Banner> : null}
            {unsaved ? <Banner testID="workout-unsaved" icon="warning">This phone isn’t saving your sets. Free up some space and keep the app open.</Banner> : null}
            {!w.past && !saved.length && w.exercises.length ? <Banner testID="workout-first">{w.sessionId ? 'First workout. Sets and reps come from your plan. Add the weight you lift and it’s here next time.' : 'First workout. Add the weight you lift and it’s here next time.'}</Banner> : null}
            {w.exercises.length ? null : (
              <View testID="workout-empty" style={{ gap: 4, paddingVertical: 24 }}>
                <Text variant="t20" accessibilityRole="header">No exercises yet</Text>
                <Text variant="t15" tone="muted">{w.past ? 'Your watch has the time. Add the first one here.' : 'Add the first one, then tick each set as you do it.'}</Text>
              </View>
            )}
            {w.exercises.map((e) => (
              <ExerciseCard key={e.id} w={w} e={e} last={last.get(e.id) ?? null} unit={unit} currentSetId={currentId} stacked={stacked}
                editing={pad?.exerciseId === e.id ? pad : null} onTick={onTick} onEdit={onEdit} onAdd={onAdd} onDelete={onDelete} open={e.sets.some((s) => s.id === open) ? open : null} onOpen={setOpen} onMenu={(x) => actions.exercise(x.id)} onKit={(x) => actions.equipment(x.id)}
                onLayout={measure(at.cards, e.id)} onRows={measure(at.rows, e.id)} onRow={(id, ev) => { const { y, height } = ev.nativeEvent.layout; at.sets.set(id, { y, height }); }} />
            ))}
            <Button label="Add exercise" icon="add" onPress={actions.add} />
          </ScrollView>
          {w.rest ? <Rest w={w} brand={brand && !pad} change={change} onHeight={setBar} /> : null}
        </View>
      </View>
      {pad && padded && index >= 0 ? (
        <Keypad key={`${pad.setId}`} e={padded} s={padded.sets[index]} i={index} field={padded.load === 'body' ? 'amount' : pad.field} last={last.get(padded.id)?.sets[index] ?? null}
          unit={unit} step={step} log={pad.log} onField={(field) => setPad({ ...pad, field })} onChange={(c) => change((x) => editSet(x, padded.id, pad.setId, c))}
          onClose={(logged) => { setPad(null); if (logged) change((x) => tickSet(x, padded.id, pad.setId, Date.now())); }} />
      ) : null}
    </View>
  );
}
