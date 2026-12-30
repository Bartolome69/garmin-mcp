// The strength logger's rules, without a screen: ticking, rest, adding and removing, finishing, units, reading a planned
// session, and coming back to a workout from the phone's own database.
import { describe, expect, it } from '@jest/globals';

import { clearRunnerData } from '../../api/session';
import { migratedNodeDb } from '../../db/testing/nodeDb';
import type { PlanVM, StepItem } from '../plan/model';
import { bestLine, exercisesDone, historyOf, lastLine, lastOf, strengthCard } from './history';
import { loggedFor, withLogged } from './logged';
import {
  addExercise, addSet, columnHeads, currentSet, doneCount, inGroups, planScheme, supersetWords, doneLines, editSet, elapsed, endRest, exerciseFrom, finish, metaParts, moveExercise, placeExercise, dropIndex, setEquipment, movementKey, nudgeRest,
  openSetWords, pause, previousText, removeExercise, removeSet, repeatOf, rename, restLeft, restWords, run, setExerciseRest, setText, startWorkout, swapExercise,
  tickSet, untickSet, type PlannedExercise, type Workout,
} from './model';
import { aboutMinutes, exercisesOf, plannedFrom, readAmount } from './planned';
import { sampleStrength, SCENES } from './sample';
import { catalogueSize, isAmong, plannedListed, searchCatalogue } from './catalogue';
import { KITS, kitWords, matches, movementFor, plannedStaple, STAPLES } from './staples';
import { newSync } from './sync';
import { DEFAULT_SETTINGS, dbStore, memoryStrengthStore } from './store';
import { aboutLine, plannedNote } from './words';
import { addingTo, fromPlan, loggedDuring, recordingFor, watchFigures, workoutOf, type WatchActivity } from './watch';
import { fromKg, toKg, WEIGHT_STEPS, weightText } from './weight';

const T0 = Date.UTC(2027, 0, 22, 7, 0);
const ex = (name: string, o: Partial<PlannedExercise> = {}): PlannedExercise =>
  ({ name, equipment: 'dumbbell', load: 'weight', measure: 'reps', perSide: false, sets: 3, amount: 10, kg: 20, rest: null, note: null, ...o });
const plan = (...exercises: PlannedExercise[]) => ({ title: 'Runner strength A', sessionId: 'g1', exercises });
const begin = (...exercises: PlannedExercise[]): Workout =>
  startWorkout(plan(...(exercises.length ? exercises : [ex('Goblet squat'), ex('Plank', { load: 'body', measure: 'time', amount: 45, kg: null, rest: 60 })])), { now: T0, date: '2027-01-22', defaultRest: 90 });
const tick = (w: Workout, e: number, s: number, at = T0 + 1000) => tickSet(w, w.exercises[e].id, w.exercises[e].sets[s].id, at);

describe('ticking a set', () => {
  it('logs it as shown and starts the exercise’s own rest, or the workout’s', () => {
    let w = tick(begin(), 0, 0);
    expect(w.exercises[0].sets[0]).toMatchObject({ kg: 20, amount: 10, doneAt: T0 + 1000 });
    expect(w.rest).toMatchObject({ endsAt: T0 + 91000, total: 90 });
    w = tick(w, 1, 0, T0 + 5000);
    expect(w.rest).toMatchObject({ endsAt: T0 + 65000, total: 60 });
    expect(doneCount(w)).toBe(2);
  });
  it('twice is once', () => { const w = tick(begin(), 0, 0); expect(tick(w, 0, 0, T0 + 9000)).toBe(w); });
  it('the last one starts no rest, and neither does a rest of nothing', () => {
    const one = begin(ex('Goblet squat', { sets: 1 }));
    expect(tick(one, 0, 0).rest).toBeNull();
    expect(tick(begin(ex('Goblet squat', { rest: 0 })), 0, 0).rest).toBeNull();
  });
  it('unticking stops the rest it started and no other', () => {
    const a = tick(begin(), 0, 0), b = tick(a, 0, 1, T0 + 2000);
    const id = b.exercises[0].id;
    expect(untickSet(b, id, b.exercises[0].sets[1].id).rest).toBeNull();
    const c = untickSet(b, id, b.exercises[0].sets[0].id);
    expect(c.rest).toEqual(b.rest);
    expect(c.exercises[0].sets[0].doneAt).toBeNull();
  });
  it('points at the next set of the exercise being done, then the first one open', () => {
    let w = begin();
    expect(currentSet(w)).toMatchObject({ index: 0, exercise: { name: 'Goblet squat' } });
    w = tick(w, 1, 0);
    expect(currentSet(w)).toMatchObject({ index: 1, exercise: { name: 'Plank' } });
    w = tick(tick(w, 1, 1, T0 + 2000), 1, 2, T0 + 3000);
    expect(currentSet(w)).toMatchObject({ index: 0, exercise: { name: 'Goblet squat' } });
  });
});

describe('the rest', () => {
  it('counts from when it ends, so time away counts', () => {
    const w = tick(begin(), 0, 0, T0);
    expect(restLeft(w, T0)).toBe(90);
    expect(restLeft(w, T0 + 36500)).toBe(54);
    expect(restLeft(w, T0 + 500000)).toBe(0);
    expect(restLeft(endRest(w), T0)).toBeNull();
  });
  it('takes 15 s more or less, never past its end', () => {
    const w = tick(begin(), 0, 0, T0);
    expect(restLeft(nudgeRest(w, 15, T0 + 10000), T0 + 10000)).toBe(95);
    expect(restLeft(nudgeRest(w, -15, T0 + 10000), T0 + 10000)).toBe(65);
    expect(restLeft(nudgeRest(w, -15, T0 + 85000), T0 + 85000)).toBe(0);
  });
  it('is said in words', () => expect([0, 60, 90, 120, 150].map(restWords)).toEqual(['Off', '60 s', '90 s', '2 min', '150 s']));
});

describe('changing a workout', () => {
  it('adds a set like the last, and removes one but never the only one', () => {
    let w = addSet(begin(), begin().exercises[0].id);
    w = begin(ex('Goblet squat', { sets: 1 }));
    const id = w.exercises[0].id;
    w = addSet(w, id);
    expect(w.exercises[0].sets.map((s) => [s.kg, s.amount, s.doneAt])).toEqual([[20, 10, null], [20, 10, null]]);
    w = removeSet(w, id, w.exercises[0].sets[0].id);
    expect(w.exercises[0].sets).toHaveLength(1);
    expect(removeSet(w, id, w.exercises[0].sets[0].id).exercises[0].sets).toHaveLength(1);
  });
  it('a new weight carries to the open sets after it that had the old one', () => {
    let w = tick(begin(), 0, 0);
    const e = w.exercises[0];
    w = editSet(w, e.id, e.sets[2].id, { kg: 25 });
    w = editSet(w, e.id, e.sets[1].id, { kg: 22.5 });
    expect(w.exercises[0].sets.map((s) => s.kg)).toEqual([20, 22.5, 25]);
    w = editSet(w, e.id, e.sets[1].id, { amount: 8 });
    expect(w.exercises[0].sets.map((s) => s.amount)).toEqual([10, 8, 10]);
  });
  it('reorders, renames, and removes an exercise with its rest', () => {
    const w = tick(begin(), 0, 0);
    expect(moveExercise(w, w.exercises[1].id, -1).exercises.map((e) => e.name)).toEqual(['Plank', 'Goblet squat']);
    expect(moveExercise(w, w.exercises[0].id, -1)).toBe(w);
    expect(rename(w, '  ')).toBe(w);
    expect(rename(w, ' Legs ').title).toBe('Legs');
    const less = removeExercise(w, w.exercises[0].id);
    expect([less.exercises.length, less.rest]).toEqual([1, null]);
  });
  it('drops an exercise where it was dragged to, the others closing up', () => {
    const w = startWorkout({ title: 'Four', sessionId: null, exercises: ['A', 'B', 'C', 'D'].map((n) => ex(n)) }, { now: 0, date: '2026-12-28', defaultRest: 90, last: () => null });
    const names = (x: typeof w) => x.exercises.map((e) => e.name).join('');
    expect(names(placeExercise(w, w.exercises[0].id, 2))).toBe('BCAD');
    expect(names(placeExercise(w, w.exercises[3].id, 0))).toBe('DABC');
    expect(placeExercise(w, w.exercises[1].id, 1)).toBe(w);
    expect(placeExercise(w, w.exercises[1].id, 4)).toBe(w);
    // Half over a neighbour takes its place; a tall row takes longer to pass, and the ends hold.
    const tall = [50, 50, 100, 50];
    expect([0, 25, 26, 99, 101, 900].map((dy) => dropIndex(tall, 0, dy))).toEqual([0, 0, 1, 1, 2, 3]);
    expect([-20, -51, -900].map((dy) => dropIndex(tall, 3, dy))).toEqual([3, 2, 0]);
  });
  it('changes between bodyweight and weighted', () => {
    const kit = (id: string) => KITS.find((k) => k.id === id)!;
    const w = tick(begin(), 1, 0), id = w.exercises[1].id;
    const plank = setEquipment(w, id, kit('other'), null).exercises[1];
    expect([plank.equipment, plank.load, plank.measure]).toEqual(['weighted', 'weight', 'time']);
    expect(plank.sets[0].doneAt).not.toBeNull();
    const before = { ...plank, sets: [{ id: 'x', kg: 10, amount: 30, doneAt: 1 }] };
    expect(setEquipment(w, id, kit('other'), before).exercises[1].sets.map((s) => s.kg)).toEqual(w.exercises[1].sets.map((s) => (s.doneAt == null ? 10 : null)));
    // Back again: no weight is left behind on sets still to do.
    const back = setEquipment(setEquipment(w, id, kit('other'), before), id, kit('body'), null).exercises[1];
    expect(back.sets.every((s) => s.kg == null)).toBe(true);
    expect([kitWords(back), kitWords({ equipment: 'band', load: 'body' }), kitWords({ equipment: null, load: 'weight' })]).toEqual(['Bodyweight', 'Band', 'Weight']);
    // A weight already lifted stays with the sets it was lifted in.
    const some = tick(begin(), 0, 0), split = setEquipment(some, some.exercises[0].id, kit('body'), null).exercises;
    expect(split.map((e) => [e.name, e.equipment, e.sets.map((s) => s.kg)])).toEqual([['Goblet squat', some.exercises[0].equipment, [20]], ['Goblet squat', 'bodyweight', [null, null]], expect.anything()]);
  });
  it('swaps an exercise, keeping the sets already done with the old one', () => {
    const to = exerciseFrom(ex('Back squat'), null);
    const fresh = begin(), some = tick(fresh, 0, 0);
    expect(swapExercise(fresh, fresh.exercises[0].id, to).exercises.map((e) => e.name)).toEqual(['Back squat', 'Plank']);
    const kept = swapExercise(some, some.exercises[0].id, to);
    expect(kept.exercises.map((e) => [e.name, e.sets.length])).toEqual([['Goblet squat', 1], ['Back squat', 3], ['Plank', 3]]);
  });
  it('fills an exercise in from last time, set for set, with the plan’s number of sets', () => {
    let last = begin(ex('Goblet squat', { sets: 2 })).exercises[0];
    last = { ...last, sets: [{ ...last.sets[0], kg: 20 }, { ...last.sets[1], kg: 22.5, amount: 8 }] };
    expect(exerciseFrom(ex('Goblet squat', { kg: 16 }), last).sets.map((s) => [s.kg, s.amount])).toEqual([[20, 10], [22.5, 8], [22.5, 8]]);
    expect(exerciseFrom(ex('Goblet squat', { kg: null }), null).sets[0].kg).toBeNull();
  });
});

describe('the clock', () => {
  it('stops at a moment and starts again from there', () => {
    const w = begin();
    expect(elapsed(w, T0 + 65000)).toBe(65);
    const p = pause(tick(w, 0, 0), T0 + 60000);
    expect([elapsed(p, T0 + 9e6), p.rest]).toEqual([60, null]);
    expect(elapsed(run(p, T0 + 9e6), T0 + 9e6 + 5000)).toBe(65);
    // Doing a set is being back at it.
    expect(tick(p, 0, 1, T0 + 9e6).runningSince).toBe(T0 + 9e6);
  });
});

describe('finishing', () => {
  it('names what isn’t ticked', () => {
    let w = tick(tick(begin(), 1, 0), 1, 1);
    expect(openSetWords(w)).toEqual({ count: 4, words: '3 sets of goblet squat and Plank set 3' });
    w = begin(ex('A1'), ex('A2'), ex('A3'), ex('A4'));
    expect(openSetWords(w)).toEqual({ count: 12, words: 'They’re in 4 exercises' });
  });
  it('keeps the ticked sets only, and what is repeated from it is what was done', () => {
    const w = finish(tick(begin(), 0, 0), T0 + 2180000, 'right');
    expect(w).toMatchObject({ clock: 2180, runningSince: null, rest: null, endedAt: T0 + 2180000, feel: 'right' });
    expect(w.exercises.map((e) => [e.name, e.sets.length])).toEqual([['Goblet squat', 1]]);
    expect(repeatOf(w)).toMatchObject({ sessionId: null, exercises: [{ name: 'Goblet squat', sets: 1, amount: 10, kg: 20 }] });
  });
});

describe('kg and lb', () => {
  it('45 lb typed is 45 lb read back, for every half pound', () => {
    for (let lb = 0.5; lb <= 500; lb += 0.5) expect(fromKg(toKg(lb, 'lb'), 'lb')).toBe(lb);
    expect([weightText(22.5, 'kg'), weightText(1.25, 'kg'), weightText(20, 'lb')]).toEqual(['22.5', '1.25', '44']);
  });
  it('a step up and down again comes back to the same weight', () => {
    for (const unit of ['kg', 'lb'] as const) for (const step of WEIGHT_STEPS[unit]) {
      const up = toKg(fromKg(20, unit) + step, unit);
      expect(fromKg(up, unit) - step).toBeCloseTo(fromKg(20, unit), 6);
    }
  });
  it('is said the same way everywhere', () => {
    const w = begin(ex('Split squat', { equipment: 'dumbbells', load: 'each', perSide: true, amount: 8, kg: 10 }), ex('Plank', { equipment: 'bodyweight', load: 'body', measure: 'time', amount: 45, kg: null, rest: 60 }));
    const [split, plank] = w.exercises;
    expect(setText(split, split.sets[0], 'kg')).toBe('2 × 10 kg × 8 each side');
    expect(metaParts(w, split, 'kg')).toEqual(['3 × 8 each side · 2 × 10 kg', 'Rest 90 s', '0 of 3 done']);
    expect(metaParts(w, plank, 'lb')).toEqual(['3 × 45 s', 'Rest 60 s', '0 of 3 done']);
    expect([previousText(split, split.sets[0], 'kg'), previousText(plank, plank.sets[0], 'kg'), previousText(split, null, 'kg')]).toEqual(['10 × 8', '0:45', '—']);
    expect([columnHeads(split, 'lb'), columnHeads(plank, 'kg')]).toEqual([{ weight: 'LB each', amount: 'Reps/side' }, { weight: '', amount: 'Time' }]);
  });
});

describe('the plan’s session', () => {
  const row = (name: string, detail: string, kind: 'work' | 'rest' = 'work') => ({ kind, name, detail, target: { kind: 'none' as const } });
  const steps: StepItem[] = [
    { kind: 'repeat', times: 3, steps: [row('10 reps', 'Goblet squat'), row('90 s', 'Rest', 'rest')] },
    { kind: 'repeat', times: 3, steps: [row('8 reps', 'Romanian deadlift · Dumbbell'), row('2 min', 'Rest', 'rest')] },
    { kind: 'repeat', times: 2, steps: [row('8 reps', 'Dumbbell bulgarian split squat · Slow on the way down'), row('until lap', 'Rest', 'rest')] },
    row('1:30', 'Plank'),
  ];
  it('is read from the words the server sends', () => {
    expect(['10 reps', '45 s', '1:30', '2 min', 'until lap'].map((t) => readAmount(t)?.amount ?? null)).toEqual([10, 45, 90, 120, null]);
    expect(exercisesOf(steps)).toEqual([
      expect.objectContaining({ name: 'Goblet squat', equipment: 'dumbbell', load: 'weight', sets: 3, amount: 10, rest: 90, kg: null, note: null }),
      expect.objectContaining({ name: 'Romanian deadlift', equipment: 'dumbbells', load: 'each', sets: 3, amount: 8, rest: 120, note: null }),
      expect.objectContaining({ name: 'Bulgarian split squat', load: 'each', perSide: true, sets: 2, rest: null, note: 'Slow on the way down' }),
      expect.objectContaining({ name: 'Plank', equipment: 'bodyweight', load: 'body', measure: 'time', sets: 1, amount: 90, rest: null }),
    ]);
  });
  // Garmin holds some workouts with every round written out: each set is a repeat of one.
  const once = (reps: number, name: string, rest: string): StepItem => ({ kind: 'repeat', times: 1, steps: [row(`${reps} reps`, name), row(rest, 'Rest', 'rest')] });
  const rounds = (n: number, ...of: StepItem[]): StepItem[] => Array.from({ length: n }, () => of).flat();
  const pairs = [
    ...rounds(3, once(8, 'Dumbbell bulgarian split squat', '15 s'), once(6, 'Pull up', '1 min')),
    ...rounds(3, once(10, 'Dumbbell bench press', '15 s'), once(15, 'Standing calf raise', '1 min')),
  ];
  const short = (s: StepItem[]) => exercisesOf(s).map((e) => [e.name, planScheme(e, true), e.rest, e.superset ?? null]);
  it('written out a round at a time is each exercise once, in its supersets', () => {
    expect(short(pairs)).toEqual([
      ['Bulgarian split squat', '3 × 8 each', 15, 's1'], ['Pull up', '3 × 6', 60, 's1'],
      ['Bench press', '3 × 10', 15, 's2'], ['Standing calf raise', '3 × 15', 60, 's2'],
    ]);
    const p = plannedFrom({ id: 'g1', title: 'A', type: 'strength', detail: { meta: '', structure: [], legend: [], steps: pairs, adjustable: false } })!;
    expect(aboutLine(p, [], 90)).toMatch(/ · 4 exercises, 2 supersets$/);
    expect(plannedNote(p, [], 90)).toContain('Rest 60 s between sets.');
  });
  it('starts as bodyweight only where Garmin has it no other way, until it was last done with a weight', () => {
    const of = (label: string, saved: Workout[] = []) => exercisesOf([row('6 reps', label)], saved)[0].load;
    expect(['Pull up', 'Hanging knee raise', 'Bench press', 'Squat', 'Leg press', 'Leg extension'].map((n) => of(n))).toEqual(['body', 'body', 'weight', 'weight', 'weight', 'weight']);
    expect(of('Pull up', [begin(ex('Pull up', { equipment: 'dumbbell', load: 'weight' }))])).toBe('weight');
  });
  it('a repeat of two exercises is the same superset, straight from one to the other', () => {
    expect(short([{ kind: 'repeat', times: 3, steps: [row('8 reps', 'Goblet squat'), row('6 reps', 'Pull up'), row('90 s', 'Rest', 'rest')] }]))
      .toEqual([['Goblet squat', '3 × 8', 0, 's1'], ['Pull up', '3 × 6', 90, 's1']]);
  });
  it('sets in a row are one exercise, whose counts can differ', () => {
    const [squat, ...rest] = exercisesOf([once(10, 'Goblet squat', '90 s'), once(8, 'Goblet squat', '90 s'), once(6, 'Goblet squat', '90 s')]);
    expect(rest).toEqual([]);
    expect([planScheme(squat), squat.superset]).toEqual(['3 × 6–10', undefined]);
    expect(begin(squat).exercises[0].sets.map((s) => s.amount)).toEqual([10, 8, 6]);
  });
  it('joins only what repeats: other exercises, a warm-up set apart, and a round cut short', () => {
    const a = once(10, 'Goblet squat', '90 s'), b = once(6, 'Pull up', '90 s'), c = once(15, 'Standing calf raise', '90 s');
    expect(short([a, b, c]).map((x) => x[3])).toEqual([null, null, null]);
    expect(short([a, b, c, a]).map((x) => x[1])).toEqual(['1 × 10', '1 × 6', '1 × 15', '1 × 10']);
    expect(short([a, b, a, b, a]).map((x) => x[1])).toEqual(['3 × 10', '2 × 6']);
    expect(short([a, b, a, b, a, c, a, c]).map((x) => [x[0], x[1], x[3]])).toEqual([['Goblet squat', '2 × 10', 's1'], ['Pull up', '2 × 6', 's1'], ['Goblet squat', '2 × 10', 's2'], ['Standing calf raise', '2 × 15', 's2']]);
    expect(short([a, b, c, a, b, c]).map((x) => x[3])).toEqual(['s1', 's1', 's1']);
  });
  it('a superset is two exercises, each with its own sets and rest, taken in turn by the runner', () => {
    let w = begin(...exercisesOf(pairs));
    w = tick(w, 0, 0);
    expect([w.rest!.total, currentSet(w)!.exercise.name, currentSet(w)!.index]).toEqual([15, 'Bulgarian split squat', 1]);
    w = tick(w, 1, 0, T0 + 2000);
    expect([w.rest!.total, currentSet(w)!.exercise.name, currentSet(w)!.index]).toEqual([60, 'Pull up', 1]);
    expect(supersetWords(w, w.exercises[0])).toBe('Superset with Pull up');
    expect(inGroups(w.exercises).map((g) => g.length)).toEqual([2, 2]);
    const apart = placeExercise(w, w.exercises[0].id, 3);
    expect(supersetWords(apart, apart.exercises[0])).toBeNull();
    const swapped = swapExercise(w, w.exercises[3].id, exerciseFrom(ex('Goblet squat'), null));
    expect(supersetWords(swapped, swapped.exercises[2])).toBe('Superset with Goblet squat');
    expect(repeatOf(finish(w, T0 + 9000, null)).exercises[0].superset).toBe('s1');
  });
  it('done, it says the same sets once and different ones each', () => {
    const of = (o: Partial<PlannedExercise>, n = 0) => { const w = begin(ex('A', o)); return doneLines(n ? editSet(w, w.exercises[0].id, w.exercises[0].sets[2].id, { amount: n }).exercises[0] : w.exercises[0], 'kg'); };
    expect(of({ load: 'each', perSide: true, amount: 8 })).toEqual(['3 × 8 each side · 2 × 20 kg']);
    expect(of({}, 7)).toEqual(['20 kg × 10', '20 kg × 10', '20 kg × 7']);
    expect(of({ load: 'body', kg: null, amount: 6 })).toEqual(['3 × 6']);
    expect(of({ load: 'body', kg: null, amount: 6 }, 5)).toEqual(['6 reps', '6 reps', '5 reps']);
  });
  it('is nothing for a run, and has a time of its own when it has been done before', () => {
    const s = { id: 'g1', title: 'A', type: 'strength' as const, detail: { meta: '', structure: [], legend: [], steps, adjustable: false } };
    expect(plannedFrom({ ...s, type: 'easy' })).toBeNull();
    const p = plannedFrom(s)!;
    expect(aboutMinutes(p, 90, null)).toBe(25);
    expect(aboutMinutes(p, 90, { ...begin(), clock: 2040 })).toBe(34);
    expect(plannedFrom({ ...s, detail: null })!.exercises).toEqual([]);
  });
});

describe('exercises by name', () => {
  it('finds a staple by any words of it, and gym shorthand', () => {
    const found = (q: string) => STAPLES.filter((s) => matches(q, s)).map((s) => s.name);
    expect(found('rdl')).toEqual(['Romanian deadlift']);
    expect(found('step ups')).toEqual(['Step-up']);
    expect(found('db squat')).toEqual(['Split squat', 'Goblet squat', 'Bulgarian split squat']);
    expect(found('zzz')).toEqual([]);
  });
  it('reads the equipment and the kind of movement from a typed name', () => {
    expect(movementFor('kettlebell swing')).toMatchObject({ name: 'Kettlebell swing', equipment: 'kettlebell' });
    expect(movementFor('Barbell back squat')).toMatchObject({ name: 'Back squat', equipment: 'barbell', load: 'weight' });
    expect(movementFor('dumbbell single-arm row')).toMatchObject({ name: 'Single-arm row', equipment: 'dumbbell', load: 'weight', perSide: true });
    expect(movementFor('Copenhagen plank', { timed: true })).toMatchObject({ equipment: 'bodyweight', load: 'body', measure: 'time' });
    expect(movementFor('Leg press')).toMatchObject({ equipment: null, load: 'weight' });
  });
});

describe('looking back', () => {
  const data = sampleStrength('2026-12-28', Date.UTC(2026, 11, 28, 7, 30), 'saved');
  const saved = data.saved!;
  const goblet = movementKey({ name: 'Goblet squat', equipment: 'dumbbell' });
  it('finds the best set and the heaviest set of each session', () => {
    const h = historyOf(saved, goblet)!;
    expect(bestLine(h, 'kg')).toBe('Best 22.5 kg × 10 · 28 Dec');
    expect(h.points.map((p) => p.value)).toEqual([16, 16, 18, 18, 20, 20, 20, 22.5]);
    const plank = historyOf(saved, 'plank|bodyweight')!;
    expect([plank.counts, bestLine(plank, 'kg')]).toEqual(['time', 'Longest 0:45 · 28 Dec']);
    expect(historyOf(saved, 'nothing|')).toBeNull();
    expect(exercisesDone(saved)[0].movement.name).toBe('Goblet squat');
    expect(lastLine(exercisesDone(saved).find((e) => e.movement.name === 'Side plank')!.last)).toBe('Last: 2 × 30 s each side · 24 Dec');
  });
  it('says what the last four weeks held, against the plan only where the phone has all of it', () => {
    expect(strengthCard([], null, '2026-12-28', 'kg')).toBeNull();
    const card = strengthCard(saved, null, '2026-12-28', 'kg')!;
    expect(card).toMatchObject({ headline: '7 strength workouts in 4 weeks. Goblet squat is up 2.5 kg.', week: '1' });
    expect(card.recent).toHaveLength(3);
    const week = (start: string, dates: string[]) => ({ start, days: dates.map((date) => ({ date, sessions: [{ id: `p${date}`, type: 'strength', date, title: 'x', done: date < '2026-12-20' }] })) });
    const vm = { weeks: [week('2026-12-07', ['2026-12-07', '2026-12-10']), week('2026-12-14', ['2026-12-14', '2026-12-17']), week('2026-12-21', ['2026-12-21']), week('2026-12-28', ['2026-12-28', '2026-12-31'])] } as unknown as PlanVM;
    expect(strengthCard(saved, vm, '2026-12-28', 'kg')).toMatchObject({ headline: expect.stringMatching(/^4 of 5 planned strength sessions done\./), week: '0 of 2' });
  });
  it('draws a planned session with a saved workout as done, by its id or its day and name', () => {
    const s = { id: 'g1', type: 'strength' as const, date: '2027-01-22', title: 'Runner strength A', done: false };
    const w = finish(tick(begin(), 0, 0), T0 + 2160000, null);
    expect(loggedFor(s, [w])).toBe(w);
    expect(loggedFor({ ...s, id: 'g2' }, [w])).toBe(w);
    expect(loggedFor({ ...s, id: 'g2', date: '2027-01-23' }, [w])).toBeNull();
    const vm = { weeks: [{ days: [{ sessions: [s, { ...s, id: 'r', type: 'easy' }] }] }] } as unknown as PlanVM;
    expect(withLogged(vm, [w]).weeks[0].days[0].sessions).toMatchObject([{ done: true, loggedId: w.id, loggedLine: '36 min · 1 set' }, { done: false }]);
    expect(withLogged(vm, [])).toBe(vm);
  });
});

describe('kept on the phone', () => {
  it('a workout part way through comes back as it was, from the database', async () => {
    const db = await migratedNodeDb();
    let w = tick(begin(), 0, 0);
    await dbStore(db).put(w, T0 + 1000);
    w = editSet(w, w.exercises[0].id, w.exercises[0].sets[1].id, { kg: 22.5 });
    await dbStore(db).put(w, T0 + 2000);
    const back = await dbStore(db).load();
    expect(back).toEqual({ active: w, activeSeen: T0 + 2000, saved: [], settings: DEFAULT_SETTINGS, sync: newSync() });
  });
  it('is saved in its place, newest first, and gone once discarded or signed out', async () => {
    const db = await migratedNodeDb(), store = dbStore(db);
    const w = finish(begin(), T0 + 5000, null), older = { ...finish(begin(), T0, null), id: 'old', date: '2027-01-15' };
    await store.put(begin(), T0);
    await store.put(older, T0); await store.put(w, T0);
    await store.saveSettings({ ...DEFAULT_SETTINGS, defaultRest: 120 });
    const read = await store.load();
    expect([read.saved.map((x) => x.id), read.settings.defaultRest]).toEqual([[w.id, 'old'], 120]);
    await store.remove(read.active!.id);
    expect((await store.load()).active).toBeNull();
    await clearRunnerData(db);
    expect(await store.load()).toMatchObject({ active: null, saved: [], settings: DEFAULT_SETTINGS });
  });
  it('a row that can’t be read is left out, not a crash', async () => {
    const db = await migratedNodeDb();
    await db.run("INSERT INTO strength_workouts (id, status, date, started_at, data, updated_at) VALUES ('x', 'active', '2027-01-22', 1, '{', 1)");
    expect((await dbStore(db).load()).active).toBeNull();
  });
  it('the sample has a workout for every scene', async () => {
    for (const scene of SCENES) {
      const d = await memoryStrengthStore(sampleStrength('2027-01-22', T0, scene)).load();
      expect([scene, !!d.active]).toEqual([scene, ['started', 'mid', 'rested', 'late', 'paused'].includes(scene)]);
      expect(d.saved.length > 0).toBe(scene !== 'first');
    }
    expect(plannedStaple(STAPLES[0])).not.toHaveProperty('group');
    expect(lastOf(sampleStrength('2027-01-22', T0, null).saved!, { name: 'step-up', equipment: 'Dumbbells' })?.sets).toHaveLength(3);
  });
});

it('adding an exercise puts it last', () => {
  const w = begin();
  expect(addExercise(w, exerciseFrom(ex('Back squat'), null, true)).exercises[2]).toMatchObject({ name: 'Back squat', added: true });
  expect(setExerciseRest(w, w.exercises[0].id, 120).exercises[0].rest).toBe(120);
});

describe("Garmin's exercise list", () => {
  it('is searched after the staples, best match first, and never repeats what is already listed', () => {
    expect(catalogueSize()).toBeGreaterThan(1000);
    const names = (q: string, without?: Set<string>) => searchCatalogue(q, without).found.map((m) => `${m.name}|${m.equipment}`);
    expect(names('hollow rock')).toEqual(['Hollow rock|bodyweight']);
    expect(names('db lunge')[0]).toBe('Lunge|dumbbells');
    expect(names('band-assisted pull')[0]).toMatch(/^Band-assisted/);
    expect(names('')).toEqual([]);
    const taken = searchCatalogue('hollow rock').found[0];
    expect(names('hollow rock', new Set([movementKey(taken)]))).toEqual([]);
    const all = [...'abcdefghijklmnopqrstuvwxyz'].flatMap((q) => searchCatalogue(q).found);
    expect(all.some((m) => STAPLES.some((s) => movementKey(s) === movementKey(m)))).toBe(false);
    expect(all.every((m) => /^[A-Z0-9]/.test(m.name) && m.group)).toBe(true);
  });
  it("isn't offered as the runner's own as well", () => {
    const { found } = searchCatalogue('hollow rock');
    expect([isAmong('Hollow rocks', found), isAmong('barbell hollow rock', found), isAmong('hollow', found)]).toEqual([true, false, false]);
  });
  it('knows a hold from a movement, and a weight from bodyweight', () => {
    const one = (q: string) => searchCatalogue(q).found[0];
    expect(one('swiss ball plank')).toMatchObject({ measure: 'time', load: 'body' });
    expect(one('plank jacks')).toMatchObject({ measure: 'reps' });
    expect(one('trap bar deadlift')).toMatchObject({ load: 'weight' });
    expect(plannedListed(one('swiss ball plank'))).toMatchObject({ sets: 3, amount: 30 });
    expect(plannedListed(one('swiss ball plank'))).not.toHaveProperty('group');
  });
  it("a plan that names no equipment takes last time's", () => {
    const steps = [{ kind: 'step', name: '12 reps', detail: 'Calf raise' }, { kind: 'step', name: '10 reps', detail: 'Dumbbell calf raise' }] as unknown as Parameters<typeof exercisesOf>[0];
    const w = startWorkout({ title: 'x', sessionId: null, exercises: [{ ...exercisesOf(steps)[0], equipment: 'barbell', load: 'weight' }] }, { now: 0, date: '2026-12-28', defaultRest: 90, last: () => null });
    expect(exercisesOf(steps, [w]).map((e) => e.equipment)).toEqual(['barbell', 'dumbbells']);
  });
});

describe('a watch beside it, or alone', () => {
  const MIN = 60000;
  const rec = (startMin: number, minutes: number) => ({ activity_id: startMin, started_at: T0 + startMin * MIN, seconds: minutes * 60, hr: 93, max_hr: 145, calories: null });
  const logged = (over: Partial<Workout> = {}): Workout => ({ ...finish(tick(begin(), 0, 0), T0 + 40 * MIN, null), ...over });
  const step = (sets: number, name: string, detail: string): StepItem => ({ kind: 'repeat', times: sets, steps: [{ kind: 'work', name, detail, target: { kind: 'none' } }] }) as unknown as StepItem;
  const activity = (exercises: WatchActivity['strength']['exercises'], steps: StepItem[] | null = null): WatchActivity => ({ activity_id: 7, name: 'Strength', date: '2027-01-22',
    strength: { ...rec(0, 44), exercises, plan: steps && { session_id: 'g9', title: 'Strength', steps } } });

  it('joins the recording that ran at the same time, and no other', () => {
    expect(recordingFor(logged(), [rec(-300, 40), rec(-3, 45), rec(38, 30)])?.activity_id).toBe(-3);
    expect(recordingFor(logged(), [rec(-300, 40), rec(60, 40)])).toBeNull();
    expect(recordingFor(logged(), [{ ...rec(0, 40), started_at: null }])).toBeNull();
    expect(watchFigures(rec(0, 40)).map((x) => `${x.label} ${x.value}`)).toEqual(['Avg heart rate 93', 'Max heart rate 145']);
  });
  it("a recording is the workout logged during it, or for the same session of the plan", () => {
    const a = activity([], []).strength, w = logged({ sessionId: null }), later = logged({ id: 'later', startedAt: T0 + 300 * MIN, endedAt: T0 + 310 * MIN, sessionId: 'g9' });
    expect(loggedDuring(a, [later, w])?.id).toBe(w.id);
    expect(loggedDuring(a, [later])?.id).toBe('later');
    expect(loggedDuring({ ...a, plan: null }, [later])).toBeNull();
  });
  it("the watch's sets are drawn as they were counted: a weight, the body, a hold", () => {
    const w = workoutOf(activity([{ exercise: 'Pull up', sets: [{ reps: 6 }, { seconds: 20 }] }, { exercise: 'Dumbbell bench press', sets: [{ reps: 10, kg: 22.5 }] }, { exercise: 'Push up', sets: [{ reps: 8, kg: 10 }] }]), '2027-01-22');
    expect(w.exercises.map((e) => [e.name, e.load === 'body', doneLines(e, 'kg')[0]])).toEqual([['Pull up', true, '1 × 6'], ['Pull up', true, '1 × 20 s'], ['Bench press', false, expect.stringContaining('22.5 kg')], ['Push-up', false, '1 × 8 · 10 kg']]);
    expect(w.clock).toBe(2640);
  });
  it('adding to it starts from the plan when the watch has less of it, else from the watch', () => {
    const steps = [step(3, '10 reps', 'Goblet squat'), step(2, '45 s', 'Plank')], opts = { today: '2027-01-22', defaultRest: 90 };
    const half = activity([{ exercise: 'Goblet squat', sets: [{ reps: 3 }] }], steps);
    expect(fromPlan(half, [])).toBe(true);
    const w = addingTo(half, [], opts);
    // Nobody has said what the squats weighed, so those are left to tick; the planks are done.
    expect(w.exercises.map((e) => e.sets.map((s) => s.doneAt != null))).toEqual([[false, false, false], [true, true]]);
    expect(w).toMatchObject({ past: true, clock: 2640, runningSince: null, sessionId: 'g9', startedAt: T0 });
    const own = addingTo(activity([{ exercise: 'Dumbbell row', sets: [{ reps: 10, kg: 20 }] }]), [], opts);
    expect(doneCount(own)).toBe(1);
    const saved = finish(tickSet(run(w, T0 + 9e6), w.exercises[0].id, w.exercises[0].sets[0].id, T0 + 9e6), T0 + 9e6, 'right');
    expect(saved).toMatchObject({ clock: 2640, endedAt: T0 + 2640000, runningSince: null, rest: null });
    expect(saved).not.toHaveProperty('past');
  });
});
