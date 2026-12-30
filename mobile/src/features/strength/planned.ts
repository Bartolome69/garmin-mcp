// The plan's strength session as a workout to do. The server sends the steps Garmin has, as words for the session screen
// (garmin_mcp/native.py _step_rows): a repeat of "10 reps" · "Goblet squat" with a "90 s" rest after it. The weight is not
// sent, so a first workout's weights are blank unless the exercise has been logged on this phone before.
import type { PlanSession, StepItem, StepRow } from '../plan/model';
import { onlyBody } from './catalogue';
import { minutesOf, movementKey, type Movement, type PlannedExercise, type PlannedWorkout, type Workout } from './model';
import { foldName, movementFor, saysEquipment } from './staples';

/** "10 reps", "45 s", "1:30", "2 min" as a count; null for a step with neither (until lap). */
export function readAmount(text: string): { timed: boolean; amount: number } | null {
  let m = /^(\d+)\s*reps?\b/i.exec(text);
  if (m) return { timed: false, amount: Number(m[1]) };
  m = /^(\d+)\s*s\b/i.exec(text);
  if (m) return { timed: true, amount: Number(m[1]) };
  m = /^(\d+):(\d{2})$/.exec(text.trim());
  if (m) return { timed: true, amount: Number(m[1]) * 60 + Number(m[2]) };
  m = /^(\d+)\s*min\b/i.exec(text);
  return m ? { timed: true, amount: Number(m[1]) * 60 } : null;
}

/** Where the plan doesn't say what an exercise is done with, it is done the way it was last time: a choice made once stays. */
function asLastTime(m: Movement, saved: Workout[]): Movement {
  const name = foldName(m.name);
  const last = saved.flatMap((w) => w.exercises).find((e) => foldName(e.name) === name && e.measure === m.measure);
  return last ? { ...m, equipment: last.equipment, load: last.load } : m;
}

function setOf(step: StepRow, rest: StepRow | undefined, saved: Workout[]): PlannedExercise | null {
  const count = readAmount(step.name);
  const [label, ...notes] = step.detail.split(' · ');
  if (!count || !label?.trim()) return null;
  const note = notes.join(' · ').trim();
  // The server's note is the weight's kind alone ("Dumbbell") when Garmin's name leaves it out: that is the equipment, not a note.
  const kit = /^(dumbbell|barbell|kettlebell)$/i.test(note) ? note : null;
  const pause = rest ? readAmount(rest.name) : null;
  const read = movementFor(label, { timed: count.timed, kit });
  return { ...(kit || saysEquipment(label) ? read : asLastTime(!read.equipment && onlyBody(read.name) ? { ...read, equipment: 'bodyweight', load: 'body' } : read, saved)), sets: 1, amount: count.amount, kg: null, rest: pause?.timed ? pause.amount : null, note: kit ? null : note || null };
}

const same = (a: PlannedExercise, b: PlannedExercise): boolean => movementKey(a) === movementKey(b) && a.measure === b.measure && a.note === b.note;
/** How many sets from `i` make one round, when the sets after them do the same again; 0 when nothing repeats. */
function roundAt(sets: PlannedExercise[], i: number): number {
  for (let n = 1; i + 2 * n <= sets.length; n += 1) if (sets.slice(i, i + n).every((s, k) => same(s, sets[i + n + k]))) return n;
  return 0;
}

/**
 * Sets in the order they are done, as exercises. The same one again is one more set of it, and exercises taken in turn
 * (A, B, A, B, A, B) are a superset of A and B. Garmin holds a workout either way: as a repeat, or with each round written out.
 */
function fromSets(sets: PlannedExercise[]): PlannedExercise[] {
  const out: PlannedExercise[] = [];
  for (let i = 0, n = 0; i < sets.length;) {
    const round = roundAt(sets, i) || 1;
    const again = (at: number) => sets.slice(at, at + round).findIndex((s, k) => !same(s, sets[i + k]));
    let end = i + round;
    while (end + round <= sets.length && again(end) < 0) end += round;
    // The last round can stop part way, unless what is left starts a superset of its own.
    if (end > i + round && !roundAt(sets, end)) { const part = again(end); end = part < 0 ? sets.length : end + part; }
    const found: PlannedExercise[][] = [];
    for (const s of sets.slice(i, end)) {
      const its = found.find((f) => same(f[0], s));
      if (its) its.push(s); else found.push([s]);
    }
    if (found.length > 1) n += 1;
    found.forEach((its, k) => {
      const amounts = its.map((s) => s.amount), rest = its.find((s) => s.rest != null)?.rest ?? null;
      out.push({ ...its[0], sets: its.length, ...(amounts.some((a) => a !== amounts[0]) ? { amounts } : null),
        // Straight on to the next one, where the plan has no rest between them.
        rest: rest ?? (k < found.length - 1 ? 0 : null), ...(found.length > 1 ? { superset: `s${n}` } : null) });
    });
    i = end;
  }
  return out;
}

/** A planned strength session's exercises, in order; empty when the server sent none that can be read. */
export function exercisesOf(steps: StepItem[], saved: Workout[] = []): PlannedExercise[] {
  const sets: PlannedExercise[] = [];
  for (const item of steps) {
    const rows = item.kind === 'repeat' ? item.steps : [item];
    const once = rows.flatMap((row, i) => {
      if (row.kind === 'rest' || row.kind === 'recovery') return [];
      const after = rows[i + 1];
      return setOf(row, after && (after.kind === 'rest' || after.kind === 'recovery') ? after : undefined, saved) ?? [];
    });
    for (let n = item.kind === 'repeat' ? item.times : 1; n > 0; n -= 1) sets.push(...once);
  }
  return fromSets(sets);
}

export function plannedFrom(s: Pick<PlanSession, 'id' | 'title' | 'type' | 'detail'>, saved: Workout[] = []): PlannedWorkout | null {
  if (s.type !== 'strength') return null;
  return { title: s.title, sessionId: s.id, exercises: exercisesOf(s.detail?.steps ?? [], saved) };
}

/** About how long it takes: the time it took last, else 40 s a set and its rest, to the nearest 5 minutes. */
export function aboutMinutes(p: PlannedWorkout, defaultRest: number, last: Workout | null): number {
  if (last) return minutesOf(last);
  const secs = p.exercises.reduce((n, e) => n + e.sets * ((e.measure === 'time' ? e.amount : 40) * (e.perSide ? 1.5 : 1) + (e.rest ?? defaultRest)), 0);
  return Math.max(5, Math.round(secs / 300) * 5);
}
