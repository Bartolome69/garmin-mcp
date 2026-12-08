// What the editor shows and sends once it has a workout (milestone 14, section 4): the one
// daash.workout.v1 as Garmin receives it (domain/workout.ts received()), worked out into the
// type chip, title, "9.9 km · about 53 min", the step rows Plan draws, and the watch confirm's
// one line. Pure, and on the device, so it works before sign-up and with the Coach off.
//
//   builtFrom()      a received workout (and what the editor knew about it) → Built
//   dayChoices()     the day picker
//   buildProposal()  the watch confirm's one line: Add, or Replace when editing
//
// Targets come from the shared pace engine (domain/paces.ts, the server's twin): the runner's
// basis race, or a 10K of 45:00 until a watch is connected.

import { addDays, DAYS, mmss, parseDate, weekday } from '../../domain/format';
import { effortOf, EFFORT_WORDS, type Effort, type Efforts } from '../../domain/paces';
import { amountWords, isRepeat, stepLines, targetWords, type WorkoutStep, type WorkoutV1 } from '../../domain/workout';
import type { PlanSession, PlanVM, SessionDetail, StepItem, StepRow, Target } from '../plan/model';
import type { SessionType, StructurePart } from '../today/model';
import type { DiffSession, OpDraft, Proposal } from '../watch/model';
import { durationWords, kmWords, TYPE_LABEL } from './editor';

export { durationWords };

export type Built = {
  type: SessionType;
  typeLabel: string;             // "Tempo"
  title: string;                 // "5 × 1 km at threshold": the session's name, on the plan and the watch
  sub: string;                   // "Tempo · 9.9 km · 4:30–4:40 /km", as Plan rows have it
  distanceKm: number;
  minutes: number;
  estimate: string;              // "9.9 km · about 53 min"
  targets: string;               // the first work step's target as the watch gets it: "4:30–4:40 /km"
  detail: SessionDetail;         // the step rows, drawn like a planned session's
  workout: WorkoutV1;            // exactly what Garmin receives
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const longDay = (iso: string) => { const { m, d } = parseDate(iso); return `${DAYS[weekday(iso)]} ${d} ${MONTHS[m - 1]}`; };
const shortDay = (iso: string) => `${DAYS[weekday(iso)]} ${parseDate(iso).d}`;

const secs = (p: unknown) => { const [m, x] = String(p).split(':').map(Number); return m * 60 + x; };
const WALK_S_PER_KM = 600;

/** Seconds per km a received step is likely run at, for an estimate only. null: it covers no ground (standing). */
function paceFor(st: WorkoutStep, found: Efforts): number | null {
  if (Array.isArray(st.pace)) return (secs(st.pace[0]) + secs(st.pace[1])) / 2;
  if (st.type === 'rest') return null;
  if (st.type === 'recovery') return st.note === 'Walk' ? WALK_S_PER_KM : found.easy[1];
  return (found.easy[0] + found.easy[1]) / 2;
}

/** Distance and time of a received workout from the paces at their middle. For the editor's own state, editor.totals() knows more. */
export function workoutTotals(w: WorkoutV1, found: Efforts): { metres: number; seconds: number } {
  let metres = 0, seconds = 0;
  const one = (st: WorkoutStep, times: number) => {
    const pace = paceFor(st, found);
    if (st.distance_meters != null) { metres += st.distance_meters * times; seconds += pace ? (st.distance_meters / 1000) * pace * times : 0; }
    else if (st.duration_seconds != null) { seconds += st.duration_seconds * times; metres += pace ? (st.duration_seconds / pace) * 1000 * times : 0; }
  };
  for (const st of w.steps) { if (isRepeat(st)) st.steps.forEach((x) => one(x, st.times)); else one(st, 1); }
  return { metres, seconds };
}

/** What a received workout is, when it didn't come from the editor: by its hardest work and its length. */
export function typeOfWorkout(w: WorkoutV1, found: Efforts): SessionType {
  const work: { effort: Effort | null; repeated: boolean }[] = [];
  for (const st of w.steps) {
    const each = isRepeat(st) ? st.steps.map((x) => [x, true] as const) : ([[st, false]] as const);
    for (const [x, repeated] of each) if (x.type === 'interval' && Array.isArray(x.pace) && !x.note) {
      work.push({ effort: effortOf([secs(x.pace[0]), secs(x.pace[1])], found), repeated });
    }
  }
  const hard = work.filter((x) => x.effort && x.effort !== 'easy');
  if (hard.some((x) => x.effort === 'interval' || x.effort === 'rep') || (hard.length && hard.every((x) => x.repeated) && w.steps.some((s) => isRepeat(s)))) return 'intervals';
  if (w.steps.some((s) => isRepeat(s) && s.steps.some((x) => x.type === 'interval' && x.open))) return 'intervals';
  const km = workoutTotals(w, found).metres / 1000;
  if (hard.length) return 'tempo';
  return km >= 18 ? 'long' : 'easy';
}

function rowOf(st: WorkoutStep, found: Efforts): StepRow {
  const amount = amountWords(st);
  const effort = Array.isArray(st.pace) ? effortOf([secs(st.pace[0]), secs(st.pace[1])], found) : null;
  const target: Target = Array.isArray(st.pace) ? { kind: 'pace', zone: null, range: [secs(st.pace[0]), secs(st.pace[1])] }
    : Array.isArray(st.hr) ? { kind: 'hr', range: [st.hr[0], st.hr[1]] }
      : Array.isArray(st.power) ? { kind: 'power', range: [st.power[0], st.power[1]] } : { kind: 'none' };
  switch (st.type) {
    case 'warmup': case 'cooldown':
      return { kind: st.type, name: st.type === 'warmup' ? 'Warm-up' : 'Cool-down', detail: `${amount}${effort ? ` ${EFFORT_WORDS[effort].toLowerCase()}` : ''}`, target };
    case 'recovery': case 'rest':
      return { kind: st.type, name: amount, detail: st.type === 'rest' ? 'Stand' : st.note === 'Walk' ? 'Walk' : 'Jog', target: { kind: 'none' } };
    case 'interval': {
      const detail = st.note ?? (effort ? EFFORT_WORDS[effort] : st.open ? 'By feel' : st.hr != null && !Array.isArray(st.hr) ? targetWords(st) : target.kind === 'hr' ? 'Heart rate' : 'Your pace');
      return { kind: 'work', name: amount, detail, target };
    }
  }
}

function structureOf(w: WorkoutV1, found: Efforts): StructurePart[] {
  const parts: StructurePart[] = [];
  const weight = (st: WorkoutStep) => { const t = workoutTotals({ ...w, steps: [st] }, found).seconds; return t; };
  const part = (st: WorkoutStep): StructurePart['part'] => {
    if (st.type === 'warmup') return 'wu';
    if (st.type === 'cooldown') return 'cd';
    if (st.type === 'recovery' || st.type === 'rest') return 'rec';
    const e = Array.isArray(st.pace) ? effortOf([secs(st.pace[0]), secs(st.pace[1])], found) : null;
    return e === 'easy' ? 'easy' : 'work';
  };
  for (const st of w.steps) {
    if (isRepeat(st)) for (let i = 0; i < st.times; i++) st.steps.forEach((x) => parts.push({ part: part(x), weight: weight(x) }));
    else parts.push({ part: part(st), weight: weight(st) });
  }
  return parts.filter((p) => p.weight > 0);
}

function legendOf(w: WorkoutV1): string[] {
  const out: string[] = [];
  for (const st of w.steps) {
    if (isRepeat(st)) {
      const work = st.steps.find((x) => x.type === 'interval'), rec = st.steps.find((x) => x.type !== 'interval');
      out.push(`${st.times} × ${work ? amountWords(work) : ''}${rec ? ` · ${amountWords(rec)} ${rec.type === 'rest' ? 'stand' : rec.note === 'Walk' ? 'walk' : 'jog'}` : ''}`);
    } else out.push(st.type === 'warmup' ? `Warm-up ${amountWords(st)}` : st.type === 'cooldown' ? `Cool-down ${amountWords(st)}` : amountWords(st));
  }
  return out.slice(0, 3);
}

/** The step rows Plan draws, from the same received steps the confirm sheet lists and the watch gets. */
export function detailOf(w: WorkoutV1, found: Efforts, o: { date: string; estimate: string; type: SessionType }): SessionDetail {
  const items: StepItem[] = w.steps.map((s) => (isRepeat(s) ? { kind: 'repeat', times: s.times, steps: s.steps.map((x) => rowOf(x, found)) } : rowOf(s, found)));
  return { meta: `${longDay(o.date)} · ${o.estimate}`, structure: structureOf(w, found), legend: legendOf(w), steps: items, adjustable: false, workout: w };
}

/**
 * Everything the editor shows and sends from a received workout. `totals` is what the editor knew
 * (its own state carries efforts a received workout can't); absent, they are worked out from the steps.
 */
export function builtFrom(w: WorkoutV1, o: { found: Efforts; date: string; type?: SessionType; totals?: { metres: number; seconds: number } }): Built {
  const type = o.type ?? typeOfWorkout(w, o.found);
  const { metres, seconds } = o.totals ?? workoutTotals(w, o.found);
  const estimate = `${kmWords(metres / 1000)} · about ${durationWords(seconds / 60)}`;
  const main = w.steps.flatMap((s) => (isRepeat(s) ? s.steps : [s])).find((s) => s.type === 'interval' && s.pace != null) ?? w.steps.flatMap((s) => (isRepeat(s) ? s.steps : [s])).find((s) => s.type === 'interval');
  const targets = main ? targetWords(main) : '';
  const typeLabel = TYPE_LABEL[type];
  const pace = main && Array.isArray(main.pace) ? `${mmss(secs(main.pace[0]))}–${mmss(secs(main.pace[1]))} /km` : null;
  return {
    type, typeLabel, title: w.name, sub: [typeLabel, kmWords(metres / 1000), pace].filter(Boolean).join(' · '),
    distanceKm: +(metres / 1000).toFixed(1), minutes: Math.round(seconds / 60), estimate, targets,
    detail: detailOf(w, o.found, { date: o.date, estimate, type }), workout: w,
  };
}

/** The lines the confirm sheet lists for a workout: the same function the tests hold to the shared fixtures. */
export const listedSteps = (w: WorkoutV1): string[] => stepLines(w).map((l) => l.text);

// -- the day, and the confirm ------------------------------------------------------------

export type DayChoice = { date: string; label: string; long: string; planned: string | null };

/** Today and the next 13 days, each with what's already planned there. */
export function dayChoices(vm: PlanVM | null, today: string, days = 14): DayChoice[] {
  const planned = new Map<string, string>();
  for (const w of vm?.weeks ?? []) for (const d of w.days) {
    const s = d.sessions.find((x) => !x.done && x.type !== 'rest');
    if (s) planned.set(d.date, s.title);
  }
  return Array.from({ length: days }, (_, i) => {
    const date = addDays(today, i);
    return { date, label: i === 0 ? 'Today' : i === 1 ? 'Tomorrow' : shortDay(date), long: longDay(date), planned: planned.get(date) ?? null };
  });
}

/** The first day from today with nothing planned on it. */
export function firstFreeDay(choices: DayChoice[]): string {
  return (choices.find((c) => !c.planned) ?? choices[1] ?? choices[0]).date;
}

/** The op a builder save sends: it carries the workout, so the watch gets exactly what the sheet listed. */
export type BuildOp = OpDraft & { workout: WorkoutV1 };

export function builtSession(b: Built, id: string, date: string): DiffSession & { detail: SessionDetail } {
  return { id, date, type: b.type, typeLabel: b.typeLabel, title: b.title, sub: b.sub, distanceKm: b.distanceKm, detail: b.detail };
}

/** Save and send: one line on the watch confirm. Add a new session, or Replace the one being edited. */
export function buildProposal(b: Built, opts: { id: string; date: string; replacing?: PlanSession | null }): Proposal {
  const { id, date, replacing } = opts;
  const after = builtSession(b, replacing?.id ?? id, date);
  const before: DiffSession | null = replacing
    ? { id: replacing.id, date: replacing.date, type: replacing.type, typeLabel: replacing.typeLabel, title: replacing.title, sub: replacing.sub, distanceKm: replacing.distanceKm }
    : null;
  const moved = replacing && replacing.date !== date;
  const ops: OpDraft[] = moved
    ? [
      { kind: 'remove', sessionId: replacing.id, date: replacing.date, dayLabel: shortDay(replacing.date), what: replacing.title, withWhat: null, before, after: null },
      { kind: 'add', sessionId: replacing.id, date, dayLabel: shortDay(date), what: b.title, withWhat: null, before: null, after, workout: b.workout },
    ]
    : [{
      kind: replacing ? 'replace' : 'add', sessionId: after.id, date, dayLabel: shortDay(date),
      what: replacing ? replacing.title : b.title, withWhat: replacing ? b.title : null, before, after, workout: b.workout,
    }];
  return {
    id: `build:${after.id}:${date}`, source: 'build', kicker: longDay(date), title: b.title, subtitle: b.estimate,
    days: [], load: null, rule: null, disclaimer: null, ops,
  };
}
