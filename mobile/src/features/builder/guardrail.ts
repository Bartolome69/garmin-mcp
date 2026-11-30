// The editor's one quiet line (milestone 14, section 4): "About double your usual threshold
// volume", worked out on the phone from numbers and nothing else, only when it is relevant,
// and never a reason to stop: Save and send stays enabled. Identical with the Coach on or off.
//
// "Usual" is the median of what the plan holds for the weeks it shows plus what this phone sent
// in the last six weeks. It is not what was run: done sessions carry no steps in the plan.
// An absent field means no line, never a made-up one.
//
// TODO(sports-science): the ratios and the caps below are placeholders, like domain/config.py.

import { effortOf, EFFORTS, type Effort, type Efforts } from '../../domain/paces';
import { isRepeat, type WorkoutStep, type WorkoutV1 } from '../../domain/workout';
import type { PlanVM } from '../plan/model';
import type { WatchOp } from '../watch/queue';
import { paceOf, type EditorState } from './editor';

export const GUARDRAIL = {
  /** Work volume at one effort, against the usual for it. Highest line that fits wins. */
  ratios: [
    { from: 3.5, words: 'More than three times' },
    { from: 2.5, words: 'About three times' },
    { from: 1.75, words: 'About double' },
    { from: 1.4, words: 'About half as much again as' },
  ],
  /** Whole-session distance against the longest run lately. */
  longer: [
    { from: 1.9, words: 'About double' },
    { from: 1.5, words: 'About half as long again as' },
    { from: 1.25, words: 'About a quarter longer than' },
  ],
  minSessions: 2,           // sessions with that effort before "usual" means anything
  minLongestKm: 5,
  windowDays: 42,           // what this phone sent counts for six weeks
  /** With nothing to compare against (before sign-up, no plan): work in one session, in minutes. */
  caps: { threshold: 60, interval: 30, rep: 15 } as Partial<Record<Effort, number>>,
};

/** The hardest first: the line speaks of the most demanding effort that stands out. */
const HARDEST: Effort[] = ['rep', 'interval', 'threshold', 'marathon'];
const EFFORT_WORD: Record<Effort, string> = { easy: 'easy', marathon: 'marathon-pace', threshold: 'threshold', interval: 'interval', rep: 'rep' };

export type Load = { work: Partial<Record<Effort, number>>; km: number };

const add = (l: Load['work'], e: Effort | null, seconds: number) => { if (e && e !== 'easy') l[e] = (l[e] ?? 0) + seconds; };

/** Work seconds at each effort, and the distance, of a workout as it goes to the watch. Easy is never counted as quality. */
export function loadOf(w: WorkoutV1, found: Efforts): Load {
  const load: Load = { work: {}, km: 0 };
  const one = (st: WorkoutStep, times: number) => {
    const mid = Array.isArray(st.pace) ? (secs(st.pace[0]) + secs(st.pace[1])) / 2 : null;
    const e = Array.isArray(st.pace) ? effortOf([secs(st.pace[0]), secs(st.pace[1])], found) : null;
    if (st.type === 'interval' && mid) {
      const s = st.duration_seconds ?? ((st.distance_meters ?? 0) / 1000) * mid;
      add(load.work, e, s * times);
    }
    if (st.distance_meters != null) load.km += (st.distance_meters * times) / 1000;
    else if (st.duration_seconds != null && mid) load.km += ((st.duration_seconds / mid) * times);
  };
  for (const st of w.steps) {
    if (isRepeat(st)) st.steps.forEach((x) => one(x, st.times)); else one(st, 1);
  }
  return load;
}

const secs = (p: unknown) => { const [m, x] = String(p).split(':').map(Number); return m * 60 + x; };

/** The same, from the editor's own state, where a heart rate or by-feel step still knows its effort. */
export function loadOfState(s: EditorState, found: Efforts): Load {
  const load: Load = { work: {}, km: 0 };
  const run = (l: { by: 'distance'; metres: number } | { by: 'time'; seconds: number }, pace: number, effort: Effort | null, times = 1, quality = true) => {
    const seconds = l.by === 'time' ? l.seconds : (l.metres / 1000) * pace;
    if (quality) add(load.work, effort, seconds * times);
    load.km += (l.by === 'distance' ? l.metres / 1000 : (l.seconds / pace)) * times;
  };
  const block = (b: { length: Parameters<typeof run>[0]; target: EditorState['warmup']['target'] }, quality: boolean) =>
    run(b.length, paceOf(b.target, found), b.target.effort, 1, quality);
  if (s.warmup.on) block(s.warmup, false);
  if (s.main) block(s.main, s.main.target.effort !== 'easy');
  if (s.set) {
    run(s.set.rep, paceOf(s.set.target, found), s.set.target.effort, s.set.reps);
    if (s.set.recovery && s.set.recovery.how !== 'stand') run(s.set.recovery.length, s.set.recovery.how === 'walk' ? 600 : found.easy[1], null, s.set.reps, false);
  }
  if (s.finish?.on) block(s.finish, true);
  if (s.cooldown.on) block(s.cooldown, false);
  return load;
}

export type Baseline = { loads: Load[]; longestKm: number | null };

/** What the person usually does: the plan's sessions with steps, and what this phone sent lately. */
export function baselineOf(vm: PlanVM | null, ops: WatchOp[], found: Efforts, opts: { replacingId?: string | null; now: number }): Baseline {
  const loads: Load[] = [];
  const seen = new Set<string>();
  let longest: number | null = null;
  for (const w of vm?.weeks ?? []) for (const d of w.days) for (const s of d.sessions) {
    if (s.type === 'rest' || s.id === opts.replacingId) continue;
    seen.add(s.id);
    if (s.distanceKm != null && (longest == null || s.distanceKm > longest)) longest = s.distanceKm;
    if (!s.done && s.detail?.workout) loads.push(loadOf(s.detail.workout, found));
  }
  const since = opts.now - GUARDRAIL.windowDays * 864e5;
  for (const o of ops) {
    if (!o.workout || o.kind === 'remove' || !o.sentAt || o.sentAt < since || seen.has(o.sessionId) || o.sessionId === opts.replacingId) continue;
    seen.add(o.sessionId);
    const w = o.workout as WorkoutV1;
    loads.push(loadOf(w, found));
    const km = o.after?.distanceKm;
    if (km != null && (longest == null || km > longest)) longest = km;
  }
  return { loads, longestKm: longest };
}

const median = (xs: number[]) => { const s = [...xs].sort((a, b) => a - b); const m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

/** The one line, or null. `rule` is the back-to-back check on the chosen day, which takes the slot first. */
export function guardrailLine(load: Load, base: Baseline, rule: string | null): string | null {
  if (rule) return rule;
  for (const e of HARDEST) {
    const mine = load.work[e];
    if (!mine) continue;
    const usual = base.loads.map((l) => l.work[e] ?? 0).filter((v) => v > 0);
    if (usual.length < GUARDRAIL.minSessions) continue;
    const r = mine / median(usual);
    const hit = GUARDRAIL.ratios.find((x) => r >= x.from);
    if (hit) return `${hit.words} your usual ${EFFORT_WORD[e]} volume`;
  }
  if (base.longestKm != null && base.longestKm >= GUARDRAIL.minLongestKm) {
    const r = load.km / base.longestKm;
    const hit = GUARDRAIL.longer.find((x) => r >= x.from);
    if (hit) return `${hit.words} your longest run lately (${Math.round(base.longestKm)} km)`;
  }
  if (base.longestKm == null && base.loads.length < GUARDRAIL.minSessions) {
    for (const e of EFFORTS) {
      const cap = GUARDRAIL.caps[e];
      const minutes = (load.work[e] ?? 0) / 60;
      if (cap && minutes > cap) return `A lot of ${EFFORT_WORD[e]} for one session: about ${Math.round(minutes)} min`;
    }
  }
  return null;
}
