// daash.workout.v1 on the device: the twin of garmin_mcp/domain/workout.py, held to the
// same answers by garmin_mcp/domain/fixtures/workouts.json (workout.test.ts). Never
// hand-tuned here: when the rules change they change in the Python module first and the
// fixture is regenerated.
//
//   validate      whether a workout can be sent, as problems a runner can fix ("Set a pace for rep 3.")
//   received      THE function: the workout exactly as Garmin receives it, canonical form. The
//                 confirm sheet lists these steps and the server writes these steps.
//   garminWorkout those steps as Garmin's own workout JSON; fromGarmin reads it back
//   stepLines     the lines the confirm sheet lists, one a step
//
// Pure: no React, no network.

import { mmss, roundHalfUp } from './format';

export const WORKOUT_SCHEMA = 'daash.workout.v1';
export const STEP_TYPES = ['warmup', 'interval', 'recovery', 'rest', 'cooldown'] as const;
export type StepType = (typeof STEP_TYPES)[number];
const WORK_TYPES: string[] = ['warmup', 'interval', 'cooldown'];

export const PACE_WINDOW = 5;
const PACE_LIMITS = [90, 1800];
const HR_LIMITS = [60, 230];
const HR_CAP_FLOOR = 60;
const HR_CAP_MIN = 80;
const POWER_LIMITS = [30, 2000];
const MAX_TIMES = 99;
const NAME_MAX = 80;
const NOTE_MAX = 100;

export type PaceValue = string | number | [string | number, string | number];
export type HrValue = [number, number] | { max: number } | string | null;

export type WorkoutStep = {
  type: StepType;
  duration_seconds?: number;
  distance_meters?: number;
  until_lap?: true;
  pace?: PaceValue;
  hr?: HrValue;
  power?: [number, number];
  open?: true;
  note?: string;
};
export type WorkoutRepeat = { type: 'repeat'; times: number; steps: WorkoutStep[] };
export type WorkoutV1 = {
  schema: typeof WORKOUT_SCHEMA;
  name: string;
  sport: 'running';
  description?: string;
  steps: (WorkoutStep | WorkoutRepeat)[];
};

export const isRepeat = (s: WorkoutStep | WorkoutRepeat): s is WorkoutRepeat => s.type === 'repeat';

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v);

// -- reading values ---------------------------------------------------------------------------

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

const CLOCK = /^\s*(\d{1,2}):(\d{2})(?:\.\d+)?\s*(?:\/\s*km)?\s*$/;

function paceSeconds(v: unknown): number | null {
  const n = num(v);
  if (n != null) return n;
  const m = typeof v === 'string' ? CLOCK.exec(v) : null;
  return m && Number(m[2]) < 60 ? Number(m[1]) * 60 + Number(m[2]) : null;
}

function pacePair(pace: unknown): [number, number] | null {
  if (Array.isArray(pace)) {
    if (pace.length !== 2) return null;
    const v = pace.map(paceSeconds);
    if (v.some((x) => x == null)) return null;
    return [Math.min(...(v as number[])), Math.max(...(v as number[]))];
  }
  const v = paceSeconds(pace);
  return v == null ? null : [v, v];
}

/** A pace range in whole seconds per km as the watch gets it: a range under 10 s is its centre, 5 s either side. */
export function widen(fastIn: number, slowIn: number): [number, number] {
  const fast = Math.min(fastIn, slowIn), slow = Math.max(fastIn, slowIn);
  const lo = roundHalfUp(fast), hi = roundHalfUp(slow);
  if (hi - lo < 2 * PACE_WINDOW) {
    const centre = roundHalfUp((fast + slow) / 2);
    return [centre - PACE_WINDOW, centre + PACE_WINDOW];
  }
  return [lo, hi];
}

/** A step's pace ("4:05", ["4:32", "4:37"] or seconds) as (fast, slow) whole seconds per km on the watch. */
export function paceBounds(pace: unknown): [number, number] {
  const pair = pacePair(pace);
  if (!pair) throw new Error(`Could not read ${JSON.stringify(pace)} as a pace.`);
  return widen(pair[0], pair[1]);
}

type Hr = { how: 'range'; value: [number, number] } | { how: 'cap'; value: number } | { how: 'zone'; value: number };

function readHr(hr: unknown): Hr | null {
  if (isObj(hr)) {
    const n = Object.keys(hr).length === 1 && 'max' in hr ? num(hr.max) : null;
    return n != null && n >= HR_CAP_MIN && n <= HR_LIMITS[1] ? { how: 'cap', value: roundHalfUp(n) } : null;
  }
  if (typeof hr === 'string') {
    const m = /^\s*z([1-5])\s*$/i.exec(hr);
    return m ? { how: 'zone', value: Number(m[1]) } : null;
  }
  if (Array.isArray(hr) && hr.length === 2) {
    const v = hr.map(num);
    if (v.some((x) => x == null)) return null;
    const low = roundHalfUp(Math.min(...(v as number[]))), high = roundHalfUp(Math.max(...(v as number[])));
    if (low <= HR_CAP_FLOOR && high >= HR_CAP_MIN && high <= HR_LIMITS[1]) return { how: 'cap', value: high };
    if (HR_CAP_FLOOR < low && high <= HR_LIMITS[1]) return { how: 'range', value: [low, high] };
  }
  return null;
}

function readPower(power: unknown): [number, number] | null {
  if (Array.isArray(power) && power.length === 2) {
    const v = power.map(num);
    if (v.every((x) => x != null && x >= POWER_LIMITS[0] && x <= POWER_LIMITS[1])) {
      return [roundHalfUp(Math.min(...(v as number[]))), roundHalfUp(Math.max(...(v as number[])))];
    }
  }
  return null;
}

// -- naming steps, for messages ---------------------------------------------------------------

const kindOf = (st: unknown): string => (isObj(st) ? String(st.type ?? '').trim().toLowerCase() : '');
const cap = (t: string) => t.slice(0, 1).toUpperCase() + t.slice(1);
const own = (name: string) => cap(name) + (name.endsWith('s') ? "'" : "'s");
const key = (path: number[]) => path.join(',');

function names(steps: unknown[]): Map<string, string> {
  const top = steps.flatMap((st, i) => (kindOf(st) === 'interval' ? [[i]] : []));
  const inner = steps.flatMap((st, i) => (kindOf(st) === 'repeat' && isObj(st) && Array.isArray(st.steps)
    ? (st.steps as unknown[]).flatMap((x, j) => (kindOf(x) === 'interval' ? [[i, j]] : [])) : []));
  const out = new Map<string, string>();
  if (!inner.length) {
    top.forEach((p, k) => out.set(key(p), top.length === 1 ? 'the run' : `rep ${k + 1}`));
  } else {
    top.forEach((p, k) => out.set(key(p), top.length === 1 ? 'the run' : `run ${k + 1}`));
    inner.forEach((p, k) => out.set(key(p), inner.length === 1 ? 'the reps' : `rep ${k + 1}`));
  }
  const restOf = (items: unknown[], prefix: number[]) => {
    let before: string | undefined;
    items.forEach((st, i) => {
      if (!isObj(st)) return;
      const path = [...prefix, i];
      const kind = kindOf(st);
      if (kind === 'warmup') out.set(key(path), 'the warm-up');
      else if (kind === 'cooldown') out.set(key(path), 'the cool-down');
      else if (kind === 'interval') before = out.get(key(path));
      else if (kind === 'recovery' || kind === 'rest') out.set(key(path), before ? `the recovery after ${before}` : 'the recovery');
      else if (kind === 'repeat') {
        out.set(key(path), 'the repeat');
        if (!prefix.length && Array.isArray(st.steps)) restOf(st.steps, path);
      } else out.set(key(path), `step ${i + 1}`);
    });
  };
  restOf(steps, []);
  return out;
}

// -- validation -------------------------------------------------------------------------------

export type ProblemField = 'length' | 'target' | 'reps' | 'name' | 'type' | null;
export type Problem = { path: number[]; code: string; field: ProblemField; step: string; message: string };

const problem = (path: number[], code: string, field: ProblemField, step: string, message: string): Problem => ({ path, code, field, step, message });

const TARGET_WORDS: Record<string, string> = { pace: 'a pace', hr: 'a heart rate', power: 'a power target' };
export const NOT_A_WORKOUT = "That workout isn't one Daash can send.";
export const ONLY_RUNNING = 'Only running workouts go to the watch from the app for now.';

function stepProblems(st: Obj, path: number[], name: string, strict: boolean): Problem[] {
  const out: Problem[] = [];
  const kind = kindOf(st);
  const ends: string[] = [];
  for (const k of ['duration_seconds', 'distance_meters']) if (st[k] != null) ends.push(k);
  if (st.until_lap === true) ends.push('until_lap');
  if (!ends.length) out.push(problem(path, 'no_end', 'length', name, `Set a length for ${name}.`));
  else if (ends.length > 1) out.push(problem(path, 'two_ends', 'length', name, `Give ${name} a time or a distance, not both.`));
  else {
    const n = ends[0] !== 'until_lap' ? num(st[ends[0]]) : 1;
    if (n == null || roundHalfUp(n) < 1) out.push(problem(path, 'no_end', 'length', name, `Set a length for ${name}.`));
  }

  const given = ['pace', 'hr', 'power'].filter((k) => st[k] != null);
  const unsetHr = 'hr' in st && st.hr == null && !given.length;
  if (given.length > 1) {
    out.push(problem(path, 'two_targets', 'target', name, `${cap(name)} has ${TARGET_WORDS[given[0]]} and ${TARGET_WORDS[given[1]]}. Keep one.`));
  } else if (given[0] === 'pace') {
    const pair = pacePair(st.pace);
    if (!pair) out.push(problem(path, 'bad_pace', 'target', name, `${own(name)} pace isn't readable. Use min:sec per km, like 4:05.`));
    else {
      const [fast, slow] = widen(pair[0], pair[1]);
      if (!(PACE_LIMITS[0] <= fast && slow <= PACE_LIMITS[1])) out.push(problem(path, 'bad_pace', 'target', name, `${own(name)} pace is outside 1:30 to 30:00 per km.`));
    }
  } else if (given[0] === 'hr') {
    const read = readHr(st.hr);
    if (!read) out.push(problem(path, 'bad_hr', 'target', name, `${own(name)} heart rate isn't readable. Use two numbers between 60 and 230, like 150 to 165.`));
    // A range as wide as nothing (150 to 150) is an alert the watch can't use.
    else if (read.how === 'range' && read.value[0] >= read.value[1]) out.push(problem(path, 'hr_range', 'target', name, `Make the heart rate range for ${name} wider.`));
  } else if (given[0] === 'power') {
    if (!readPower(st.power)) out.push(problem(path, 'bad_power', 'target', name, `${own(name)} power isn't readable. Use two numbers in watts, like 240 to 260.`));
  } else if (unsetHr && (strict || WORK_TYPES.includes(kind))) {
    out.push(problem(path, 'no_target', 'target', name, `Set a heart rate for ${name}.`));
  } else if (strict && WORK_TYPES.includes(kind) && st.open !== true) {
    out.push(problem(path, 'no_target', 'target', name, `Set a pace for ${name}.`));
  }
  return out;
}

/**
 * Why this workout can't be sent, as problems in step order; empty when it can.
 * Always: the schema, a name, running, at least one step; each step a known type with
 * exactly one end and at most one readable target; repeats of 1 to 99, no repeat inside.
 * strict (the editor and the Coach): every warm-up, cool-down and run also carries a
 * pace, a heart rate or power, or says open: true for by feel. Recoveries need none.
 * names (optional): what a caller calls a step by its path, where it knows better than the count
 * does: the editor's second run on a long run is "the faster finish", not "rep 2".
 */
export function validate(workout: unknown, opts: { strict?: boolean; names?: { path: number[]; name: string }[] } = {}): Problem[] {
  const strict = opts.strict ?? false;
  if (!isObj(workout) || workout.schema !== WORKOUT_SCHEMA) return [problem([], 'not_workout', null, '', NOT_A_WORKOUT)];
  const out: Problem[] = [];
  if (typeof workout.name !== 'string' || !workout.name.trim()) out.push(problem([], 'no_name', 'name', '', 'Give the workout a name.'));
  if (String(workout.sport ?? 'running').trim().toLowerCase() !== 'running') out.push(problem([], 'sport', null, '', ONLY_RUNNING));
  const steps = workout.steps;
  if (!Array.isArray(steps) || !steps.length) return [...out, problem([], 'empty', null, '', 'Add at least one step.')];
  const named = names(steps);
  for (const n of opts.names ?? []) named.set(key(n.path), n.name);

  const walk = (items: unknown[], prefix: number[]) => {
    items.forEach((st, i) => {
      const path = [...prefix, i];
      const kind = kindOf(st);
      if (kind === 'repeat' && isObj(st)) {
        if (prefix.length) { out.push(problem(path, 'nested', null, 'the repeat', "Daash can't send repeats inside repeats yet.")); return; }
        const times = st.times;
        if (typeof times !== 'number' || !Number.isInteger(times) || times < 1) out.push(problem(path, 'bad_times', 'reps', 'the repeat', 'Set the repeats to 1 or more.'));
        else if (times > MAX_TIMES) out.push(problem(path, 'bad_times', 'reps', 'the repeat', `Set the repeats to ${MAX_TIMES} or fewer.`));
        if (!Array.isArray(st.steps) || !st.steps.length) out.push(problem(path, 'empty', null, 'the repeat', 'Add a step to the repeat.'));
        else walk(st.steps, path);
      } else if ((STEP_TYPES as readonly string[]).includes(kind) && isObj(st)) {
        out.push(...stepProblems(st, path, named.get(key(path)) ?? `step ${i + 1}`, strict));
      } else {
        out.push(problem(path, 'bad_type', 'type', `step ${i + 1}`,
          `Step ${i + 1} isn't a kind Daash knows. Use warm-up, run, recovery, rest, cool-down or repeat.`));
      }
    });
  };
  walk(steps, []);
  return out;
}

// -- the workout as Garmin receives it --------------------------------------------------------

function noteOf(v: unknown): string | null {
  const t = typeof v === 'string' ? v.trim().slice(0, NOTE_MAX).trim() : '';
  return t || null;
}

function receivedStep(st: Obj): WorkoutStep {
  const kind = kindOf(st) as StepType;
  const out: WorkoutStep = { type: kind };
  if (st.duration_seconds != null) out.duration_seconds = roundHalfUp(Number(st.duration_seconds));
  else if (st.distance_meters != null) out.distance_meters = roundHalfUp(Number(st.distance_meters));
  else out.until_lap = true;
  if (st.pace != null) {
    const [fast, slow] = paceBounds(st.pace);
    out.pace = [mmss(fast), mmss(slow)];
  } else if (st.hr != null) {
    const h = readHr(st.hr)!;
    out.hr = h.how === 'range' ? [h.value[0], h.value[1]] : h.how === 'cap' ? { max: h.value } : `z${h.value}`;
  } else if (st.power != null) {
    out.power = readPower(st.power)!;
  } else if (WORK_TYPES.includes(kind)) {
    out.open = true;
  }
  const note = noteOf(st.note);
  if (note) out.note = note;
  return out;
}

function receivedSteps(steps: Obj[]): (WorkoutStep | WorkoutRepeat)[] {
  const out: (WorkoutStep | WorkoutRepeat)[] = [];
  for (const st of steps) {
    if (kindOf(st) === 'repeat') {
      const inner = receivedSteps(st.steps as Obj[]) as WorkoutStep[];
      if (Number(st.times) === 1) out.push(...inner);
      else out.push({ type: 'repeat', times: Number(st.times), steps: inner });
    } else out.push(receivedStep(st));
  }
  return out;
}

/**
 * The workout exactly as Garmin receives it, canonical: names and notes cut to length,
 * ends as whole seconds or metres, every pace the range the watch gets (paceBounds), a
 * heart-rate cap as {max}, a run with no target marked open, a repeat of 1 as its steps.
 * Doing it twice changes nothing. A workout with a problem (validate) is refused: throws
 * with the first problem's message, never a partial workout.
 */
export function received(workout: unknown): WorkoutV1 {
  const problems = validate(workout);
  if (problems.length) throw new Error(problems[0].message);
  const w = workout as Obj;
  const head = { schema: WORKOUT_SCHEMA, name: (w.name as string).trim().slice(0, NAME_MAX).trim(), sport: 'running' } as const;
  const description = typeof w.description === 'string' && w.description.trim() ? { description: w.description.trim() } : {};
  return { ...head, ...description, steps: receivedSteps(w.steps as Obj[]) };
}

/** received() without throwing: null when the workout has a problem. */
export function receivedOrNull(workout: unknown): WorkoutV1 | null {
  try { return received(workout); } catch { return null; }
}

// -- Garmin's own workout JSON ----------------------------------------------------------------

const STEP_TYPE_IDS: Record<string, [number, number]> = { warmup: [1, 1], cooldown: [2, 2], interval: [3, 3], recovery: [4, 4], rest: [5, 5] };
const CONDITIONS: Record<string, [number, number]> = { 'lap.button': [1, 1], time: [2, 2], distance: [3, 3] };
const TARGETS: Record<string, [number, number]> = { 'no.target': [1, 1], 'power.zone': [2, 2], 'heart.rate.zone': [4, 4], 'pace.zone': [6, 6] };
const RUNNING = { sportTypeId: 1, sportTypeKey: 'running', displayOrder: 1 };

const targetType = (k: string) => ({ workoutTargetTypeId: TARGETS[k][0], workoutTargetTypeKey: k, displayOrder: TARGETS[k][1] });

export type GarminStep = Record<string, unknown>;

/** Canonical (received) steps as Garmin's workoutSteps. */
export function garminSteps(steps: (WorkoutStep | WorkoutRepeat)[]): GarminStep[] {
  let order = 0;
  const one = (st: WorkoutStep | WorkoutRepeat): GarminStep => {
    order += 1;
    if (isRepeat(st)) {
      const mine = order;
      return { type: 'RepeatGroupDTO', stepOrder: mine, stepType: { stepTypeId: 6, stepTypeKey: 'repeat', displayOrder: 6 },
        numberOfIterations: st.times, workoutSteps: st.steps.map(one),
        endCondition: { conditionTypeId: 7, conditionTypeKey: 'iterations', displayOrder: 7, displayable: false },
        endConditionValue: st.times, smartRepeat: false };
    }
    const [typeId, typeOrder] = STEP_TYPE_IDS[st.type];
    const [condition, value]: [string, number | null] = st.duration_seconds != null ? ['time', st.duration_seconds]
      : st.distance_meters != null ? ['distance', st.distance_meters] : ['lap.button', null];
    const out: GarminStep = {
      type: 'ExecutableStepDTO', stepOrder: order,
      stepType: { stepTypeId: typeId, stepTypeKey: st.type, displayOrder: typeOrder },
      endCondition: { conditionTypeId: CONDITIONS[condition][0], conditionTypeKey: condition, displayOrder: CONDITIONS[condition][1], displayable: true },
    };
    if (value != null) out.endConditionValue = value;
    if (st.pace != null) {
      const [fast, slow] = (st.pace as [string, string]).map((p) => paceSeconds(p) as number);
      out.targetType = targetType('pace.zone');
      out.targetValueOne = 1000 / slow;
      out.targetValueTwo = 1000 / fast;
    } else if (st.hr != null) {
      const h = readHr(st.hr)!;
      out.targetType = targetType('heart.rate.zone');
      if (h.how === 'zone') out.zoneNumber = h.value;
      else {
        out.targetValueOne = h.how === 'cap' ? HR_CAP_FLOOR : h.value[0];
        out.targetValueTwo = h.how === 'cap' ? h.value : h.value[1];
      }
    } else if (st.power != null) {
      out.targetType = targetType('power.zone');
      out.targetValueOne = st.power[0];
      out.targetValueTwo = st.power[1];
    } else out.targetType = targetType('no.target');
    if (st.note) out.description = st.note;
    return out;
  };
  return steps.map(one);
}

/** A received workout as the Garmin workout JSON that is uploaded. */
export function garminWorkout(w: WorkoutV1): Record<string, unknown> {
  const out: Record<string, unknown> = { workoutName: w.name, sportType: { ...RUNNING } };
  if (w.description) out.description = w.description;
  out.workoutSegments = [{ segmentOrder: 1, sportType: { ...RUNNING }, workoutSteps: garminSteps(w.steps) }];
  return out;
}

function readStep(step: Obj): WorkoutStep | null {
  let kind = String((isObj(step.stepType) ? step.stepType.stepTypeKey : '') ?? '').toLowerCase();
  if (kind === 'other') kind = 'interval';
  if (!(STEP_TYPES as readonly string[]).includes(kind)) return null;
  const out: WorkoutStep = { type: kind as StepType };
  const condition = String((isObj(step.endCondition) ? step.endCondition.conditionTypeKey : '') ?? '').toLowerCase();
  const value = num(step.endConditionValue);
  if (condition === 'time' && value && value > 0) out.duration_seconds = Math.max(1, roundHalfUp(value));
  else if (condition === 'distance' && value && value > 0) out.distance_meters = Math.max(1, roundHalfUp(value));
  else if (condition === 'lap.button' || condition === 'lap_button') out.until_lap = true;
  else return null;
  const tkey = String((isObj(step.targetType) ? step.targetType.workoutTargetTypeKey : undefined) ?? 'no.target').toLowerCase();
  const one = num(step.targetValueOne), two = num(step.targetValueTwo);
  const zone = step.zoneNumber;
  if (tkey === 'pace.zone' && one && two && one > 0 && two > 0) {
    const [fast, slow] = [1000 / one, 1000 / two].sort((a, b) => a - b);
    out.pace = [mmss(roundHalfUp(fast)), mmss(roundHalfUp(slow))];
  } else if (tkey === 'heart.rate.zone' && one && two) {
    const low = roundHalfUp(Math.min(one, two)), high = roundHalfUp(Math.max(one, two));
    out.hr = low <= HR_CAP_FLOOR ? { max: high } : [low, high];
  } else if (tkey === 'heart.rate.zone' && typeof zone === 'number' && Number.isInteger(zone) && zone >= 1 && zone <= 5) {
    out.hr = `z${zone}`;
  } else if (tkey === 'power.zone' && one && two) {
    out.power = [roundHalfUp(Math.min(one, two)), roundHalfUp(Math.max(one, two))];
  } else if (tkey === 'no.target') {
    if (WORK_TYPES.includes(kind)) out.open = true;
  } else return null;
  const note = noteOf(step.description);
  if (note) out.note = note;
  return out;
}

/** A Garmin running workout's JSON as daash.workout.v1, canonical. null when it holds a step this shape can't say. */
export function fromGarmin(workout: unknown): WorkoutV1 | null {
  if (!isObj(workout)) return null;
  const sport = String((isObj(workout.sportType) ? workout.sportType.sportTypeKey : undefined) ?? 'running').toLowerCase();
  if (sport !== 'running') return null;
  const read = (items: unknown, depth: number): (WorkoutStep | WorkoutRepeat)[] | null => {
    const out: (WorkoutStep | WorkoutRepeat)[] = [];
    const list = (Array.isArray(items) ? items : []).filter(isObj).sort((a, b) => (Number(a.stepOrder) || 0) - (Number(b.stepOrder) || 0));
    for (const step of list) {
      if (step.type === 'RepeatGroupDTO' || step.numberOfIterations) {
        const times = num(step.numberOfIterations) || num(step.endConditionValue) || 0;
        const inner = depth === 0 ? read(step.workoutSteps, depth + 1) : null;
        if (!inner || !inner.length || !(times >= 1 && times <= MAX_TIMES)) return null;
        if (Math.trunc(times) === 1) out.push(...inner);
        else out.push({ type: 'repeat', times: Math.trunc(times), steps: inner as WorkoutStep[] });
        continue;
      }
      const made = readStep(step);
      if (!made) return null;
      out.push(made);
    }
    return out;
  };
  const steps: (WorkoutStep | WorkoutRepeat)[] = [];
  for (const segment of Array.isArray(workout.workoutSegments) ? workout.workoutSegments : []) {
    const found = isObj(segment) ? read(segment.workoutSteps, 0) : null;
    if (!found) return null;
    steps.push(...found);
  }
  const name = String(workout.workoutName ?? '').trim().slice(0, NAME_MAX).trim();
  if (!steps.length || !name) return null;
  const out: WorkoutV1 = { schema: WORKOUT_SCHEMA, name, sport: 'running', steps };
  if (typeof workout.description === 'string' && workout.description.trim()) out.description = workout.description.trim();
  return out;
}

// -- the confirm sheet's words -----------------------------------------------------------------

const STEP_LABELS: Record<StepType, string> = { warmup: 'Warm-up', cooldown: 'Cool-down', interval: 'Run', recovery: 'Recover', rest: 'Stand' };

const g = (x: number) => String(Number(x.toPrecision(6)));

// TODO(miles): a miles setting is later; today every distance is km.
/** "1 km", "800 m", "10 min", "90 s", "2 min 30 s", "until lap". */
export function amountWords(st: WorkoutStep): string {
  if (st.distance_meters != null) return st.distance_meters >= 1000 ? `${g(st.distance_meters / 1000)} km` : `${g(st.distance_meters)} m`;
  if (st.duration_seconds != null) {
    const s = Math.trunc(st.duration_seconds);
    if (s % 60 === 0) return `${s / 60} min`;
    return s < 120 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
  }
  return 'until lap';
}

/** "4:30–4:40 /km", "165–175 bpm", "up to 140 bpm", "Heart rate zone 4", "240–260 W", "by feel", "jog", "walk". */
export function targetWords(st: WorkoutStep): string {
  if (st.pace != null) { const [a, b] = st.pace as [string, string]; return `${a}–${b} /km`; }
  if (st.hr != null) {
    const h = readHr(st.hr);
    if (!h) return '';
    return h.how === 'range' ? `${h.value[0]}–${h.value[1]} bpm` : h.how === 'cap' ? `up to ${h.value} bpm` : `Heart rate zone ${h.value}`;
  }
  if (st.power != null) return `${st.power[0]}–${st.power[1]} W`;
  if (st.open) return 'by feel';
  if (st.type === 'recovery') return String(st.note ?? '').trim().toLowerCase() === 'walk' ? 'walk' : 'jog';
  return '';
}

export type StepLine = { depth: 0 | 1; repeat?: number; label?: string; amount?: string; target?: string; note?: string; text: string };

/** A received workout as the lines the confirm sheet lists, in the order the watch runs them. */
export function stepLines(w: WorkoutV1): StepLine[] {
  const out: StepLine[] = [];
  const add = (st: WorkoutStep | WorkoutRepeat, depth: 0 | 1) => {
    if (isRepeat(st)) {
      out.push({ depth, repeat: st.times, text: `${st.times} ×` });
      for (const x of st.steps) add(x, 1);
      return;
    }
    const target = targetWords(st);
    let note = st.note ?? '';
    if (st.type === 'recovery' && ['walk', 'jog'].includes(note.trim().toLowerCase()) && st.pace == null && st.hr == null) note = '';
    const label = STEP_LABELS[st.type], amount = amountWords(st);
    out.push({ depth, label, amount, target, note, text: [label, amount, target, note].filter(Boolean).join(' · ') });
  };
  for (const st of w.steps) add(st, 0);
  return out;
}
