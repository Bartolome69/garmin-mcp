// The workout editor's model (milestone 14, section 4): a type loads a template, every
// value is a chip, and the state becomes a daash.workout.v1 workout. Pure, on the device,
// so the editor works before sign-up and with the Coach off. No text is ever parsed here.
//
// The state has one fixed shape (warm-up, one continuous run, one set of reps with its
// recovery, an optional faster finish for a long run, cool-down): no add-a-step, no reorder
// and one repeat level, so "nested repeats", "reorder" and "a custom step builder" cannot
// happen from here. Sessions outside that shape (a pyramid, fartlek, a progression) come
// from the Coach or the connector and are shown read-only.
//
//   template(key)          the six types' starting points
//   toWorkout(state)       the workout as authored; received() (domain/workout.ts) then
//                          decides what Garmin gets
//   fromWorkout(w)         the reverse reading of a received workout, or null when it doesn't
//                          fit the shape (so opening Edit can never change a session by itself)
//   totals(state)          "9.4 km · about 46 min" from the paces, live
//   problemsOf(state)      validate() with the field each problem points at

import { mmss, roundHalfUp } from '../../domain/format';
import { EFFORT_WORDS, effortOf, type Effort, type Efforts } from '../../domain/paces';
import { isRepeat, receivedOrNull, validate, widen, WORKOUT_SCHEMA, type Problem, type WorkoutRepeat, type WorkoutStep, type WorkoutV1 } from '../../domain/workout';
import type { SessionType } from '../today/model';

// -- the state --------------------------------------------------------------------------------

export type Length = { by: 'distance'; metres: number } | { by: 'time'; seconds: number };

export type EditorTarget =
  | { kind: 'effort'; effort: Effort }                              // the word, with the runner's pace under it
  | { kind: 'pace'; secondsPerKm: number; effort: Effort }          // a custom pace; sent as that pace, 5 s either side
  | { kind: 'hr'; low: number | null; high: number | null; effort: Effort }   // low null: a cap; high null: not set yet
  | { kind: 'feel'; effort: Effort };                               // no alert on the watch

export type RecoveryHow = 'jog' | 'walk' | 'stand';
export type TemplateKey = 'easy' | 'tempo' | 'intervals' | 'long' | 'strides' | 'hills';
export const TEMPLATES: TemplateKey[] = ['easy', 'tempo', 'intervals', 'long', 'strides', 'hills'];
export const TEMPLATE_LABEL: Record<TemplateKey, string> = { easy: 'Easy', tempo: 'Tempo', intervals: 'Intervals', long: 'Long', strides: 'Strides', hills: 'Hills' };

export type Block = { length: Length; target: EditorTarget };
export type Recovery = { length: Length; how: RecoveryHow };
export type EditorState = {
  template: TemplateKey;
  warmup: Block & { on: boolean };
  main: Block | null;
  set: { reps: number; rep: Length; target: EditorTarget; recovery: Recovery | null; note: string | null } | null;
  finish: (Block & { on: boolean }) | null;
  cooldown: Block & { on: boolean };
};

export type Role = 'warmup' | 'main' | 'rep' | 'recovery' | 'finish' | 'cooldown';
export type FieldId = `${Role}.length` | `${Role}.target` | 'reps' | 'recovery.how';

// -- ranges the chips offer -------------------------------------------------------------------

const range = (from: number, to: number, by: number) => Array.from({ length: Math.floor((to - from) / by) + 1 }, (_, i) => from + i * by);
const MIN = 60;

export const REPS = { min: 1, max: 20 };
export const REP_DISTANCES = [...range(100, 2000, 100), ...range(2500, 5000, 500)];                       // 100 m to 5 km
export const REP_TIMES = [10, 15, 20, 30, 40, 45, 50, 60, 75, 90, ...range(120, 600, 30), ...[12, 15, 20, 25, 30, 40, 45, 50, 60].map((m) => m * MIN)];
export const MAIN_DISTANCES = [...range(1000, 10000, 500), ...range(11000, 50000, 1000)];                 // 1 to 50 km
export const MAIN_TIMES = range(5 * MIN, 240 * MIN, 5 * MIN);                                              // 5 min to 4 h
export const RECOVERY_TIMES = [15, 20, 30, 45, 60, 75, 90, 120, 150, 180, 240, 300, 360, 480, 600];
export const RECOVERY_DISTANCES = range(100, 1000, 100);
export const WARM_TIMES = range(5 * MIN, 30 * MIN, 5 * MIN);                                               // 5 to 30 min
export const WARM_DISTANCES = range(500, 5000, 500);                                                       // 0.5 to 5 km
export const HR = { min: 90, max: 200 };
export const CUSTOM_PACE = { min: 150, max: 540, step: 5 };                                                // 2:30 to 9:00 /km

export const OPTIONS: Record<Role, { distance: number[]; time: number[] }> = {
  warmup: { distance: WARM_DISTANCES, time: WARM_TIMES },
  cooldown: { distance: WARM_DISTANCES, time: WARM_TIMES },
  main: { distance: MAIN_DISTANCES, time: MAIN_TIMES },
  finish: { distance: MAIN_DISTANCES, time: MAIN_TIMES },
  rep: { distance: REP_DISTANCES, time: REP_TIMES },
  recovery: { distance: RECOVERY_DISTANCES, time: RECOVERY_TIMES },
};

export const valueOf = (l: Length): number => (l.by === 'distance' ? l.metres : l.seconds);
const lengthFrom = (by: Length['by'], v: number): Length => (by === 'distance' ? { by, metres: v } : { by, seconds: v });

/** The option nearest to `v`. */
export function nearest(options: number[], v: number): number {
  return options.reduce((best, o) => (Math.abs(o - v) < Math.abs(best - v) ? o : best), options[0]);
}

/** One step along a role's options, from where the value is: dir +1 is longer, -1 is shorter. Stays at the ends. */
export function stepLength(role: Role, l: Length, dir: 1 | -1): Length {
  const options = OPTIONS[role][l.by];
  const v = valueOf(l);
  // A value between two options goes to the next one in the direction asked; the ends stay.
  const next = dir > 0 ? options.find((o) => o > v) ?? options[options.length - 1] : [...options].reverse().find((o) => o < v) ?? options[0];
  return lengthFrom(l.by, next);
}

/** Time to distance or back at the pace of the work, to the nearest option the role offers. */
export function convertLength(role: Role, l: Length, by: Length['by'], secondsPerKm: number): Length {
  if (l.by === by) return l;
  const v = by === 'time' ? (l.by === 'distance' ? (l.metres / 1000) * secondsPerKm : 0) : (l.by === 'time' ? (l.seconds / secondsPerKm) * 1000 : 0);
  return lengthFrom(by, nearest(OPTIONS[role][by], v));
}

// -- words ------------------------------------------------------------------------------------

const g = (x: number) => String(Number(x.toPrecision(6)));

export function lengthWords(l: Length): string {
  if (l.by === 'distance') return l.metres >= 1000 ? `${g(l.metres / 1000)} km` : `${l.metres} m`;
  const s = l.seconds;
  if (s % 60 === 0) return `${s / 60} min`;
  return s < 120 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}

// TODO(miles): a miles setting is later; today every distance is km.
export const kmWords = (km: number) => `${+km.toFixed(1)} km`;

export function durationWords(minutes: number): string {
  const m = Math.round(minutes);
  return m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}` : `${m} min`;
}

const TITLE_EFFORT: Record<Effort, string> = { easy: 'easy', marathon: 'marathon pace', threshold: 'threshold', interval: 'interval pace', rep: 'rep pace' };

/** "Threshold · 4:32–4:37 /km": the word, then the pace under it. */
export const effortWords = (e: Effort, found: Efforts) => `${EFFORT_WORDS[e]} · ${mmss(found[e][0])}–${mmss(found[e][1])} /km`;

export function targetWords(t: EditorTarget): string {
  switch (t.kind) {
    case 'effort': return EFFORT_WORDS[t.effort];
    case 'pace': return `${mmss(t.secondsPerKm)} /km`;
    case 'hr': return t.high == null ? 'Set heart rate' : t.low == null ? `up to ${t.high} bpm` : `${t.low}–${t.high} bpm`;
    case 'feel': return 'By feel';
  }
}

/** The line under a target chip: the runner's pace for a word, what the watch is told for the rest. */
export function targetUnder(t: EditorTarget, found: Efforts): string {
  switch (t.kind) {
    case 'effort': return `${mmss(found[t.effort][0])}–${mmss(found[t.effort][1])} /km`;
    case 'pace': return 'your pace';
    case 'hr': return 'heart rate';
    case 'feel': return 'no alert on the watch';
  }
}

function titleTarget(t: EditorTarget): string {
  switch (t.kind) {
    case 'effort': return ` at ${TITLE_EFFORT[t.effort]}`;
    case 'pace': return ` at ${mmss(t.secondsPerKm)} /km`;
    case 'hr': return t.high == null ? '' : t.low == null ? ` at up to ${t.high} bpm` : ` at ${t.low}–${t.high} bpm`;
    case 'feel': return '';
  }
}

// -- templates --------------------------------------------------------------------------------

const eff = (effort: Effort): EditorTarget => ({ kind: 'effort', effort });
const time = (minutes: number): Length => ({ by: 'time', seconds: minutes * MIN });
const km = (k: number): Length => ({ by: 'distance', metres: k * 1000 });
const warm = (on: boolean): Block & { on: boolean } => ({ on, length: time(10), target: eff('easy') });

export function template(key: TemplateKey): EditorState {
  const base = { template: key, warmup: warm(true), main: null, set: null, finish: null, cooldown: warm(true) } satisfies EditorState;
  switch (key) {
    case 'easy': return { ...base, warmup: warm(false), cooldown: warm(false), main: { length: km(8), target: eff('easy') } };
    case 'long': return { ...base, warmup: warm(false), cooldown: warm(false), main: { length: km(20), target: eff('easy') },
      finish: { on: false, length: km(5), target: eff('marathon') } };
    case 'tempo': return { ...base, set: { reps: 1, rep: time(20), target: eff('threshold'), recovery: null, note: null } };
    case 'intervals': return { ...base, set: { reps: 5, rep: km(1), target: eff('threshold'), recovery: { length: time(2), how: 'jog' }, note: null } };
    case 'strides': return { ...base, warmup: warm(false), cooldown: warm(false), main: { length: km(6), target: eff('easy') },
      set: { reps: 6, rep: { by: 'time', seconds: 20 }, target: { kind: 'feel', effort: 'rep' }, recovery: { length: { by: 'time', seconds: 60 }, how: 'walk' }, note: 'Strides' } };
    case 'hills': return { ...base, set: { reps: 8, rep: { by: 'time', seconds: 60 }, target: { kind: 'feel', effort: 'interval' },
      recovery: { length: { by: 'time', seconds: 90 }, how: 'jog' }, note: 'Uphill' } };
  }
}

/** What a recovery is when reps go from 1 to more and it was off. */
export const defaultRecovery = (key: TemplateKey): Recovery => template(key).set?.recovery ?? { length: time(2), how: 'jog' };

export const typeOf = (s: EditorState): SessionType => ({ easy: 'easy', strides: 'easy', tempo: 'tempo', intervals: 'intervals', hills: 'intervals', long: 'long' } as const)[s.template];
export const TYPE_LABEL: Record<SessionType, string> = { easy: 'Easy', recovery: 'Recovery', tempo: 'Tempo', intervals: 'Intervals', long: 'Long', race: 'Race', strength: 'Strength', rest: 'Rest', other: 'Run' };

// -- state to workout -------------------------------------------------------------------------

const end = (l: Length) => (l.by === 'distance' ? { distance_meters: l.metres } : { duration_seconds: l.seconds });

function aim(t: EditorTarget, found: Efforts): Pick<WorkoutStep, 'pace' | 'hr' | 'open'> {
  switch (t.kind) {
    case 'effort': return { pace: [mmss(found[t.effort][0]), mmss(found[t.effort][1])] };
    case 'pace': return { pace: [mmss(t.secondsPerKm), mmss(t.secondsPerKm)] };
    case 'hr': return { hr: t.high == null ? null : t.low == null ? { max: t.high } : [t.low, t.high] };
    case 'feel': return { open: true };
  }
}

type Tagged = { role: Role | 'repeat'; step: WorkoutStep | WorkoutRepeat; inner?: Role[] };

/** The steps in the order the watch runs them, each tagged with the chip it came from. */
function build(s: EditorState, found: Efforts): Tagged[] {
  const out: Tagged[] = [];
  const block = (role: 'warmup' | 'cooldown' | 'main' | 'finish', b: Block, type: 'warmup' | 'cooldown' | 'interval') =>
    out.push({ role, step: { type, ...end(b.length), ...aim(b.target, found) } });
  if (s.warmup.on) block('warmup', s.warmup, 'warmup');
  if (s.main) block('main', s.main, 'interval');
  if (s.set) {
    const { reps, rep, target, recovery, note } = s.set;
    const work: WorkoutStep = { type: 'interval', ...end(rep), ...aim(target, found), ...(note ? { note } : {}) };
    const rec: WorkoutStep | null = !recovery ? null
      : recovery.how === 'stand' ? { type: 'rest', ...end(recovery.length) }
        : { type: 'recovery', ...end(recovery.length), ...(recovery.how === 'walk' ? { note: 'Walk' } : {}) };
    // A repeat of 1 is never sent: the steps go on as they are.
    if (reps >= 2) out.push({ role: 'repeat', step: { type: 'repeat', times: reps, steps: rec ? [work, rec] : [work] }, inner: rec ? ['rep', 'recovery'] : ['rep'] });
    else { out.push({ role: 'rep', step: work }); if (rec) out.push({ role: 'recovery', step: rec }); }
  }
  if (s.finish?.on) block('finish', s.finish, 'interval');
  if (s.cooldown.on) block('cooldown', s.cooldown, 'cooldown');
  return out;
}

export function titleOf(s: EditorState): string {
  const main = s.main ? `${lengthWords(s.main.length)}${titleTarget(s.main.target)}` : '';
  const set = s.set;
  const setWords = set ? `${set.reps > 1 ? `${set.reps} × ` : ''}${lengthWords(set.rep)}${titleTarget(set.target)}` : '';
  switch (s.template) {
    case 'easy': return `Easy ${main}`.replace(/ at easy$/, '');
    case 'long': {
      const f = s.finish?.on ? s.finish : null;
      if (!f) return `Long run ${s.main ? lengthWords(s.main.length) : ''}${s.main && s.main.target.kind !== 'effort' ? titleTarget(s.main.target) : ''}`.trim();
      const m = s.main!.length, fl = f.length;
      const sum = m.by === 'distance' && fl.by === 'distance' ? lengthWords({ by: 'distance', metres: m.metres + fl.metres }) : `${lengthWords(m)} + ${lengthWords(fl)}`;
      return `Long run ${sum}, last ${lengthWords(fl)}${titleTarget(f.target)}`;
    }
    case 'strides': return `Easy ${s.main ? lengthWords(s.main.length) : ''} + ${set?.reps ?? 0} strides`;
    case 'hills': return `${set?.reps ?? 0} × ${lengthWords(set!.rep)} hills`;
    default: return setWords;
  }
}

/** The workout as authored: received() decides what Garmin gets. */
export function toWorkout(s: EditorState, found: Efforts): WorkoutV1 {
  return { schema: WORKOUT_SCHEMA, name: titleOf(s), sport: 'running', steps: build(s, found).map((t) => t.step) };
}

// -- the problems, and which chip each belongs to ---------------------------------------------

export type EditorProblem = Problem & { fieldId: FieldId | null };

export function problemsOf(s: EditorState, found: Efforts): EditorProblem[] {
  const tagged = build(s, found);
  const w: WorkoutV1 = { schema: WORKOUT_SCHEMA, name: titleOf(s), sport: 'running', steps: tagged.map((t) => t.step) };
  const roleAt = (path: number[]): Role | undefined => {
    const t = tagged[path[0]];
    return !t ? undefined : t.role === 'repeat' ? t.inner?.[path[1] ?? 0] : t.role;
  };
  // The long run's second run is "the faster finish" to a runner, not "rep 2" (the count the validator would use).
  const names = tagged.flatMap((t, i) => (t.role === 'finish' ? [{ path: [i], name: ROLE_NAME.finish }] : []));
  const found_ = validate(w, { strict: true, names }).map((p) => {
    const role = roleAt(p.path);
    const fieldId: FieldId | null = p.field === 'reps' ? 'reps' : role && (p.field === 'length' || p.field === 'target') ? `${role}.${p.field}` : null;
    return { ...p, fieldId };
  });
  // A heart-rate range as wide as nothing (150 to 150) is an alert the watch can't use: the editor says so.
  // (The validator says it for a range that reads as 150 to 150; this adds a flipped pair like 160 to 150, which it reads the other way round. The steppers keep the top above the bottom, so both are for a state that came from somewhere else.)
  const flat: EditorProblem[] = [];
  const check = (path: number[], role: Role, step: WorkoutStep | WorkoutRepeat) => {
    if (isRepeat(step) || !Array.isArray(step.hr) || step.hr[0] < step.hr[1]) return;
    if (found_.some((p) => p.code === 'hr_range' && p.path.join() === path.join())) return;   // the validator already said it
    flat.push({ path, code: 'hr_range', field: 'target', step: ROLE_NAME[role], message: `Make the heart rate range for ${ROLE_NAME[role]} wider.`, fieldId: `${role}.target` });
  };
  tagged.forEach((t, i) => {
    if (isRepeat(t.step)) t.step.steps.forEach((inner, j) => { const role = roleAt([i, j]); if (role) check([i, j], role, inner); });
    else if (t.role !== 'repeat') check([i], t.role, t.step);
  });
  const order = (a: Problem, b: Problem) => (a.path[0] - b.path[0]) || ((a.path[1] ?? -1) - (b.path[1] ?? -1));
  return [...found_, ...flat].sort(order);
}

const ROLE_NAME: Record<Role, string> = { warmup: 'the warm-up', main: 'the run', rep: 'the reps', recovery: 'the recovery', finish: 'the faster finish', cooldown: 'the cool-down' };

// -- totals -----------------------------------------------------------------------------------

const WALK_S_PER_KM = 600;
const mid = ([a, b]: [number, number]) => (a + b) / 2;

/** Seconds per km a target is run at, for the estimate: the word's middle, a custom pace, or the kept effort's middle. */
export const paceOf = (t: EditorTarget, found: Efforts): number => (t.kind === 'pace' ? t.secondsPerKm : mid(found[t.effort]));

function measure(l: Length, pace: number | null): [number, number] {
  if (l.by === 'distance') return [l.metres, pace ? (l.metres / 1000) * pace : 0];
  return [pace ? (l.seconds / pace) * 1000 : 0, l.seconds];
}

const recoveryPace = (how: RecoveryHow, found: Efforts): number | null => (how === 'jog' ? found.easy[1] : how === 'walk' ? WALK_S_PER_KM : null);

/** Distance and time, from the paces at their middle (a jog at the slow end of easy, a walk at 10:00 /km, a stand covers no ground). */
export function totals(s: EditorState, found: Efforts): { metres: number; seconds: number } {
  let metres = 0, seconds = 0;
  const add = ([m, t]: [number, number]) => { metres += m; seconds += t; };
  if (s.warmup.on) add(measure(s.warmup.length, paceOf(s.warmup.target, found)));
  if (s.main) add(measure(s.main.length, paceOf(s.main.target, found)));
  if (s.set) {
    const { reps, rep, target, recovery } = s.set;
    const [wm, wt] = measure(rep, paceOf(target, found));
    const [rm, rt] = recovery ? measure(recovery.length, recoveryPace(recovery.how, found)) : [0, 0];
    metres += reps * wm + reps * rm;
    seconds += reps * wt + reps * rt;
    // A repeat's last recovery is still run: the watch runs every step of the repeat.
  }
  if (s.finish?.on) add(measure(s.finish.length, paceOf(s.finish.target, found)));
  if (s.cooldown.on) add(measure(s.cooldown.length, paceOf(s.cooldown.target, found)));
  return { metres, seconds };
}

export function estimateWords(s: EditorState, found: Efforts): string {
  const t = totals(s, found);
  return `${kmWords(t.metres / 1000)} · about ${durationWords(t.seconds / 60)}`;
}

// -- the reverse reading ----------------------------------------------------------------------

const lengthOf = (st: WorkoutStep): Length | null => (st.duration_seconds != null ? { by: 'time', seconds: st.duration_seconds }
  : st.distance_meters != null ? { by: 'distance', metres: st.distance_meters } : null);

const secs = (p: unknown) => { const [m, x] = String(p).split(':').map(Number); return m * 60 + x; };

/** A received step's target in the editor's words, or null when the editor can't say it. Effort for hr / by feel is filled in after. */
function targetOf(st: WorkoutStep, found: Efforts): EditorTarget | null {
  if (Array.isArray(st.pace)) {
    const fast = secs(st.pace[0]), slow = secs(st.pace[1]);
    for (const e of Object.keys(found) as Effort[]) {
      const [a, b] = found[e];
      const [wa, wb] = widen(a, b);
      if ((fast === a && slow === b) || (fast === wa && slow === wb)) return { kind: 'effort', effort: e };
    }
    if (slow - fast === 10) return { kind: 'pace', secondsPerKm: (fast + slow) / 2, effort: effortOf([fast, slow], found) ?? 'easy' };
    return null;
  }
  if (st.hr != null && typeof st.hr === 'object') {
    if (Array.isArray(st.hr)) return { kind: 'hr', low: st.hr[0], high: st.hr[1], effort: 'easy' };
    return { kind: 'hr', low: null, high: st.hr.max, effort: 'easy' };
  }
  if (st.open) return { kind: 'feel', effort: 'easy' };
  return null;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

function recoveryOf(st: WorkoutStep): Recovery | null {
  const length = lengthOf(st);
  if (!length || st.pace != null || st.hr != null || st.open || st.power != null) return null;
  if (st.type === 'rest') return st.note ? null : { length, how: 'stand' };
  if (st.type !== 'recovery') return null;
  if (!st.note) return { length, how: 'jog' };
  return st.note === 'Walk' ? { length, how: 'walk' } : null;
}

/** The template's own effort for a hr / by-feel target, which received() can't carry. */
function fillEfforts(s: EditorState): EditorState {
  const base = template(s.template);
  const fix = (t: EditorTarget, fallback: Effort): EditorTarget => (t.kind === 'hr' || t.kind === 'feel' ? { ...t, effort: fallback } : t);
  return {
    ...s,
    warmup: { ...s.warmup, target: fix(s.warmup.target, 'easy') },
    cooldown: { ...s.cooldown, target: fix(s.cooldown.target, 'easy') },
    main: s.main ? { ...s.main, target: fix(s.main.target, base.main?.target.effort ?? 'easy') } : null,
    set: s.set ? { ...s.set, target: fix(s.set.target, base.set?.target.effort ?? 'interval') } : null,
    finish: s.finish ? { ...s.finish, target: fix(s.finish.target, 'marathon') } : null,
  };
}

/**
 * A received workout in the editor's shape, or null when it doesn't fit (a pyramid, fartlek, a
 * progression, a recovery at a pace). Checked by making the workout again from the state and
 * comparing, so Edit shows only for what it will give back exactly.
 */
export function fromWorkout(w: WorkoutV1, found: Efforts, hint: TemplateKey | SessionType | null = null): EditorState | null {
  const r = receivedOrNull(w);
  if (!r) return null;
  const steps = [...r.steps];
  const first = steps[0], last = steps[steps.length - 1];
  const wu = first && !isRepeat(first) && first.type === 'warmup' ? (steps.shift() as WorkoutStep) : null;
  const cd = last && steps.length && !isRepeat(last) && last.type === 'cooldown' ? (steps.pop() as WorkoutStep) : null;
  const blockOf = (st: WorkoutStep | WorkoutRepeat | undefined): Block | null => {
    if (!st || isRepeat(st) || st.note) return null;
    const length = lengthOf(st), target = targetOf(st, found);
    return length && target ? { length, target } : null;
  };
  const warmup = (st: WorkoutStep | null) => { const b = st ? blockOf(st) : null; return st && !b ? null : { ...(b ?? template('intervals').warmup), on: !!b }; };
  const wB = warmup(wu), cB = warmup(cd);
  if (!wB || !cB) return null;
  const warmupState = { ...template('intervals').warmup, ...wB };
  const cooldownState = { ...template('intervals').cooldown, ...cB };

  const setOf = (work: WorkoutStep | undefined, rec: WorkoutStep | undefined, reps: number): EditorState['set'] | null => {
    if (!work || isRepeat(work) || work.type !== 'interval') return null;
    const rep = lengthOf(work), target = targetOf(work, found);
    if (!rep || !target) return null;
    const note = work.note ?? null;
    if (note && note !== 'Strides' && note !== 'Uphill') return null;
    const recovery = rec ? recoveryOf(rec) : null;
    if (rec && !recovery) return null;
    return { reps, rep, target, recovery, note };
  };
  const candidate = (key: TemplateKey, parts: Partial<EditorState>): EditorState => fillEfforts({ ...template(key), warmup: warmupState, cooldown: cooldownState, main: null, set: null, finish: null, ...parts, template: key });
  const tempoOrIntervals = (set: NonNullable<EditorState['set']>): TemplateKey => (set.note === 'Uphill' ? 'hills'
    : set.rep.by === 'time' && set.target.kind === 'effort' && (set.target.effort === 'threshold' || set.target.effort === 'marathon') ? 'tempo' : 'intervals');

  let state: EditorState | null = null;
  const [a, b] = steps as (WorkoutStep | WorkoutRepeat | undefined)[];
  if (steps.length === 1 && a && isRepeat(a)) {
    const set = setOf(a.steps[0], a.steps[1], a.times);
    if (set && a.steps.length <= 2) state = candidate(tempoOrIntervals(set), { set });
  } else if (steps.length === 1 && a && !isRepeat(a) && a.note === 'Uphill') {
    // Hills with one rep and no recovery: a repeat of 1 is flattened to its one step.
    const set = setOf(a, undefined, 1);
    if (set) state = candidate('hills', { set });
  } else if (steps.length === 1 && a && !isRepeat(a)) {
    const main = blockOf(a);
    if (main) {
      const hardEffort = main.target.kind === 'effort' && main.target.effort !== 'easy';
      const long = hint === 'long' || (!hardEffort && hint !== 'easy' && (valueOf(main.length) >= (main.length.by === 'distance' ? 16000 : 90 * MIN)));
      if (hardEffort && hint !== 'long') {
        const set = setOf(a, undefined, 1);
        if (set) state = candidate(tempoOrIntervals(set), { set });
      } else state = candidate(long ? 'long' : 'easy', { main, ...(long ? { finish: { ...template('long').finish!, on: false } } : {}) });
    }
  } else if (steps.length === 2 && a && b) {
    if (!isRepeat(a) && isRepeat(b)) {
      const main = blockOf(a), set = setOf(b.steps[0], b.steps[1], b.times);
      if (main && set && b.steps.length <= 2) state = candidate('strides', { main, set });
    } else if (!isRepeat(a) && !isRepeat(b)) {
      if (b.type === 'interval' && b.note === 'Strides') {
        // Strides with one rep and no recovery: the run, then the one stride (its note is what tells it from a faster finish).
        const main = blockOf(a), set = setOf(b, undefined, 1);
        if (main && set) state = candidate('strides', { main, set });
      } else if (b.type === 'interval') {
        const main = blockOf(a), fin = blockOf(b);
        if (main && fin) state = candidate('long', { main, finish: { ...fin, on: true } });
      } else {
        const set = setOf(a, b, 1);       // one rep and its recovery, as the flat steps a repeat of 1 becomes
        if (set) state = candidate(tempoOrIntervals(set), { set });
      }
    }
  } else if (steps.length === 3 && a && b && steps[2] && !isRepeat(a) && !isRepeat(b) && !isRepeat(steps[2]) && b.note === 'Strides') {
    // Strides with one rep and its recovery: the run, the stride, the recovery.
    const main = blockOf(a), set = setOf(b, steps[2], 1);
    if (main && set) state = candidate('strides', { main, set });
  }
  if (!state) return null;
  const again = receivedOrNull(toWorkout(state, found));
  return again && same(again.steps, r.steps) ? state : null;
}

// -- changing the state (each chip's setter) --------------------------------------------------

export function setReps(s: EditorState, reps: number): EditorState {
  if (!s.set) return s;
  const n = Math.min(REPS.max, Math.max(REPS.min, reps));
  // From 1 rep to more, a recovery comes back; at 1 it can be none.
  const recovery = s.set.recovery ?? (n >= 2 ? defaultRecovery(s.template) : null);
  return { ...s, set: { ...s.set, reps: n, recovery } };
}

export function lengthOfRole(s: EditorState, role: Role): Length | null {
  switch (role) {
    case 'warmup': return s.warmup.length;
    case 'cooldown': return s.cooldown.length;
    case 'main': return s.main?.length ?? null;
    case 'finish': return s.finish?.length ?? null;
    case 'rep': return s.set?.rep ?? null;
    case 'recovery': return s.set?.recovery?.length ?? null;
  }
}

export function setLength(s: EditorState, role: Role, l: Length): EditorState {
  switch (role) {
    case 'warmup': return { ...s, warmup: { ...s.warmup, length: l } };
    case 'cooldown': return { ...s, cooldown: { ...s.cooldown, length: l } };
    case 'main': return s.main ? { ...s, main: { ...s.main, length: l } } : s;
    case 'finish': return s.finish ? { ...s, finish: { ...s.finish, length: l } } : s;
    case 'rep': return s.set ? { ...s, set: { ...s.set, rep: l } } : s;
    case 'recovery': return s.set?.recovery ? { ...s, set: { ...s.set, recovery: { ...s.set.recovery, length: l } } } : s;
  }
}

export function targetOfRole(s: EditorState, role: Role): EditorTarget | null {
  switch (role) {
    case 'warmup': return s.warmup.target;
    case 'cooldown': return s.cooldown.target;
    case 'main': return s.main?.target ?? null;
    case 'finish': return s.finish?.target ?? null;
    case 'rep': return s.set?.target ?? null;
    case 'recovery': return null;
  }
}

export function setTarget(s: EditorState, role: Role, t: EditorTarget): EditorState {
  switch (role) {
    case 'warmup': return { ...s, warmup: { ...s.warmup, target: t } };
    case 'cooldown': return { ...s, cooldown: { ...s.cooldown, target: t } };
    case 'main': return s.main ? { ...s, main: { ...s.main, target: t } } : s;
    case 'finish': return s.finish ? { ...s, finish: { ...s.finish, target: t } } : s;
    case 'rep': return s.set ? { ...s, set: { ...s.set, target: t } } : s;
    case 'recovery': return s;
  }
}

/** Standing covers no ground, so it is by time only. */
export function setRecoveryHow(s: EditorState, how: RecoveryHow): EditorState {
  if (!s.set?.recovery) return s;
  const length = how === 'stand' && s.set.recovery.length.by === 'distance'
    ? convertLength('recovery', s.set.recovery.length, 'time', recoverySpeed(s.set.recovery.how)) : s.set.recovery.length;
  return { ...s, set: { ...s.set, recovery: { length, how } } };
}
const recoverySpeed = (how: RecoveryHow) => (how === 'walk' ? WALK_S_PER_KM : 420);

export function setRecoveryOff(s: EditorState): EditorState {
  return s.set && s.set.reps < 2 ? { ...s, set: { ...s.set, recovery: null } } : s;
}

export function setRecoveryOn(s: EditorState): EditorState {
  return s.set && !s.set.recovery ? { ...s, set: { ...s.set, recovery: defaultRecovery(s.template) } } : s;
}

export function setOn(s: EditorState, role: 'warmup' | 'cooldown' | 'finish', on: boolean): EditorState {
  if (role === 'finish') return s.finish ? { ...s, finish: { ...s.finish, on } } : s;
  return { ...s, [role]: { ...s[role], on } };
}

/** Switching the target's kind keeps what it can: the effort for the totals, a pace near the word's middle. */
export function targetKind(t: EditorTarget, kind: EditorTarget['kind'], found: Efforts): EditorTarget {
  const effort = t.effort;
  switch (kind) {
    case 'effort': return { kind, effort };
    case 'pace': return { kind, effort, secondsPerKm: t.kind === 'pace' ? t.secondsPerKm : roundHalfUp(mid(found[effort]) / CUSTOM_PACE.step) * CUSTOM_PACE.step };
    case 'hr': return t.kind === 'hr' ? t : { kind, effort, low: null, high: null };
    case 'feel': return { kind, effort };
  }
}
