// What each training phase is for, in words, for Plan · Block's phase list (the owner's list, item 12). One
// template per kind of phase (Base, Endurance, Build, Peak, Taper), filled with the plan's own numbers: the goal
// race's distance and target, the phase's dates and weekly km, its typical long run and quality sessions, and,
// for the phase you are in, how far through it you are, what was run and what comes next. Pure, no React.
//
// Nothing is made up: a number the plan does not know is left out with the words around it, and a phase whose
// name is not one of the five keeps only the server's own line of purpose. The weekly km and long runs come from
// the plan frame (planModel.ts) and, for the weeks the app holds, the sessions themselves; the typed optional
// calendar fields `longKm` and `quality` (no server sends them yet) fill in the weeks it does not hold.
import { dayDate } from '../../domain/format';
import { distance, unitName } from '../../domain/units';
import type { BlockWeek } from './blockModel';
import type { PlanSession, PlanWeek } from './model';
import { rangeWords, raceNote, type PhaseInfo, type PlanModel } from './planModel';
import { distanceWords, raceKmOf, targetText, type PlanSummary } from './summary';

export type PhaseKind = 'base' | 'endurance' | 'build' | 'peak' | 'taper';

/** The kind of a phase from its name ("Base", "Marathon build", "Taper"), or null for a name that says none of the five. */
export function phaseKind(name: string): PhaseKind | null {
  const n = name.toLowerCase();
  if (/\bbase\b|foundation/.test(n)) return 'base';
  if (/endurance|aerobic/.test(n)) return 'endurance';
  if (/\bbuild\b/.test(n)) return 'build';
  if (/\bpeak\b|specific|sharpen/.test(n)) return 'peak';
  if (/taper/.test(n)) return 'taper';
  return null;
}

/** One week's shape, as far as it is known: its longest long run and how many quality sessions it holds. */
export type WeekShape = { longKm: number | null; quality: number | null };

const QUALITY = new Set(['tempo', 'intervals']);
const isLong = (s: PlanSession) => s.type === 'long';

/** A held week's shape from its sessions (rest days and races left out). */
export function shapeOfWeek(w: PlanWeek): WeekShape {
  const sessions = w.days.flatMap((d) => d.sessions).filter((s) => s.type !== 'rest' && s.type !== 'race');
  const longs = sessions.filter(isLong).map((s) => s.distanceKm).filter((k): k is number => k != null);
  return { longKm: longs.length ? Math.max(...longs) : null, quality: sessions.filter((s) => QUALITY.has(s.type)).length };
}

type CalendarExtras = { n: number; longKm?: number | null; quality?: number | null };

/** Each week's shape: the held week's sessions first, else the calendar's typed optional fields, else unknown. */
export function weekShapes(weeks: BlockWeek[], plan: PlanSummary | null): Map<number, WeekShape> {
  const cal = new Map(((plan?.calendar ?? []) as CalendarExtras[]).map((c) => [c.n, c]));
  const out = new Map<number, WeekShape>();
  for (const w of weeks) {
    const c = cal.get(w.n);
    const held = w.held ? shapeOfWeek(w.held) : null;
    out.set(w.n, {
      longKm: held?.longKm ?? (typeof c?.longKm === 'number' ? c.longKm : null),
      quality: held ? held.quality : typeof c?.quality === 'number' ? c.quality : null,
    });
  }
  return out;
}

export type PhaseFacts = {
  kind: PhaseKind | null;
  /** The goal race's distance (km) and its words ("Marathon"); null when not known. */
  raceKm: number | null;
  /** The target as the plan writes it ("3:15"); null when there is none. */
  target: string | null;
  /** Weekly km over the phase's training weeks (its race week too when that is all it has); `partial` when some weeks are not known. */
  kmLow: number | null; kmHigh: number | null; kmPartial: boolean; kmWeeks: number;
  longLow: number | null; longHigh: number | null;
  /** The usual number of quality sessions a week (the most common among the weeks known); null when none is known. */
  quality: number | null;
  /** Whether the known weeks hold a long run. */
  hasLong: boolean;
};

const mode = (xs: number[]): number | null => {
  if (!xs.length) return null;
  const counts = new Map<number, number>();
  for (const x of xs) counts.set(x, (counts.get(x) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0][0];
};

export function phaseFacts(p: PhaseInfo, m: PlanModel, plan: PlanSummary | null, shapes: Map<number, WeekShape>): PhaseFacts {
  const inPhase = m.weekList.filter((w) => w.n >= p.from && w.n <= p.to);
  const training = inPhase.filter((w) => !w.race);
  // A phase that is only the race week (a Taper the plan's own phase line leaves to the race week) is read from it.
  const body = training.length ? training : inPhase;
  let kmLow = p.kmLow, kmHigh = p.kmHigh, kmPartial = false;
  if (kmLow == null || kmHigh == null) {
    const known = body.map((w) => w.km).filter((k): k is number => k != null);
    kmLow = known.length ? Math.min(...known) : null;
    kmHigh = known.length ? Math.max(...known) : null;
    kmPartial = known.length > 0 && known.length < body.length;
  }
  const shaped = training.map((w) => shapes.get(w.n)).filter((s): s is WeekShape => !!s);
  const longs = shaped.map((s) => s.longKm).filter((k): k is number => k != null);
  const quality = mode(shaped.map((s) => s.quality).filter((q): q is number => q != null));
  return {
    kind: phaseKind(p.name),
    raceKm: plan ? raceKmOf(plan) : null,
    target: plan ? targetText(plan) : null,
    kmLow, kmHigh, kmPartial, kmWeeks: body.length,
    longLow: longs.length ? Math.round(Math.min(...longs)) : null,
    longHigh: longs.length ? Math.round(Math.max(...longs)) : null,
    quality,
    hasLong: longs.length > 0,
  };
}

// -- the words ------------------------------------------------------------------------------------------------------

const isMarathon = (km: number | null) => km != null && Math.abs(km - 42.2) <= 0.5;
/** "marathon", "half marathon", "10 km", or "race" when the distance is not known. */
const effortWord = (km: number | null) => (km == null ? 'race' : distanceWords(km).replace(/^Marathon$/, 'marathon').replace(/^Half marathon$/, 'half marathon'));
const range = (a: number, b: number, unit = '') => (a === b ? `${a}${unit}` : `${a} to ${b}${unit}`);
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const NUMBER_WORDS = ['No', 'One', 'Two', 'Three', 'Four'];
const sentence = (parts: (string | null)[]): string | null => {
  const kept = parts.filter((x): x is string => !!x);
  if (!kept.length) return null;
  const text = kept.length > 1 ? `${kept.slice(0, -1).join(', ')} and ${kept[kept.length - 1]}` : kept[0];
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}.`;
};

/** The phase's goal: one plain sentence on what it builds, then why it matters, from the template for its kind. */
export function goalOf(f: PhaseFacts, purpose: string | null): string | null {
  const marathon = isMarathon(f.raceKm);
  const towards = f.target ? `, towards your ${f.target} goal` : '';
  switch (f.kind) {
    case 'base': {
      const speed = f.quality == null || f.quality === 0 ? null
        : `${NUMBER_WORDS[f.quality] ?? f.quality} quality ${f.quality === 1 ? 'session keeps' : 'sessions keep'} some speed.`;
      return ['Build the aerobic engine. Mostly easy running so your body handles more volume without getting hurt.', speed].filter(Boolean).join(' ');
    }
    case 'endurance':
      return `Teach your legs to go long. Long runs grow steadily${f.longHigh != null ? `, up to ${f.longHigh} km` : ''}, and most of the week stays easy.`;
    case 'build':
      return marathon
        ? `Get faster at marathon effort. Threshold work and longer long runs raise the pace you can hold${towards}.`
        : `Get faster at ${effortWord(f.raceKm)} effort. Threshold and interval work raise the pace you can hold${towards}.`;
    case 'peak':
      return marathon
        ? 'Rehearse race day. Your two longest runs and race-pace work, including fuelling and kit practice.'
        : 'Rehearse race day. Race-pace sessions and your longest runs, with kit practice.';
    case 'taper':
      return 'Arrive fresh. Volume drops, intensity stays, so you start rested but sharp.';
    default:
      return purpose;
  }
}

/** The goal's first sentence: the collapsed row's one line. */
export const firstSentence = (text: string | null): string | null => (text ? (/^.*?\.(?=\s|$)/.exec(text)?.[0] ?? text) : null);

/** "1 quality session + 1 long run · long run 18 to 24 km · 53 to 77 km a week", from what is known. */
export function typicalOf(f: PhaseFacts): string | null {
  const key = f.quality != null && f.quality > 0
    ? `${plural(f.quality, 'quality session')}${f.hasLong ? ' + 1 long run' : ''}`
    : f.hasLong ? (f.quality === 0 ? '1 long run, the rest easy' : '1 long run') : f.quality === 0 ? 'All easy running' : null;
  const long = f.longLow != null && f.longHigh != null ? `long run ${range(f.longLow, f.longHigh, ' km')}` : null;
  const km = f.kmLow != null && f.kmHigh != null
    ? f.kmWeeks === 1 && !f.kmPartial ? `${f.kmHigh} km planned` : `${range(f.kmLow, f.kmHigh)} km a week${f.kmPartial ? ' so far' : ''}`
    : null;
  const parts = [key, long, km].filter(Boolean);
  return parts.length ? parts.join(' · ') : null;
}

/** One or two signals the runner can check that the phase is working. */
export function successOf(f: PhaseFacts): string | null {
  const marathon = isMarathon(f.raceKm);
  switch (f.kind) {
    case 'base': return sentence(['easy runs feel easy at a steady heart rate', f.kmHigh != null && !f.kmPartial ? (unitName() === 'mi' ? `weekly miles reaches ${Math.round(distance(f.kmHigh))}` : `weekly km reaches ${f.kmHigh}`) : null]);
    case 'endurance': return sentence([f.longHigh != null ? `long run up to ${f.longHigh} km` : 'long runs grow week by week', 'the day after still feels easy']);
    case 'build': return sentence(['threshold sessions hit their pace without a fight', f.longHigh != null ? `long run up to ${f.longHigh} km` : null]);
    case 'peak': return marathon
      ? sentence([f.longHigh != null ? `long run up to ${f.longHigh} km at a steady effort` : 'your longest runs feel steady', 'fuelling and kit tried out'])
      : sentence(['race-pace sessions feel controlled', f.longHigh != null ? `long run up to ${f.longHigh} km` : null]);
    case 'taper': return sentence(['legs feel fresher each week', 'short faster bits feel easy']);
    default: return null;
  }
}

const NEXT_WORDS: Record<PhaseKind, string> = {
  base: 'easy volume grows',
  endurance: 'long runs get longer',
  build: 'threshold work and longer long runs',
  peak: 'your longest runs and race-pace work',
  taper: 'volume drops so you arrive fresh',
};

/** For the phase you are in: how far through it you are, what was run against the plan and the sessions done. */
export function progressOf(p: PhaseInfo, m: PlanModel, weeks: BlockWeek[], today: string): string | null {
  if (!p.current || m.currentWeek < 1) return null;
  const parts = [`Week ${m.currentWeek - p.from + 1} of ${p.weeks}`];
  const started = weeks.filter((w) => w.n >= p.from && w.n <= m.currentWeek);
  if (started.length && started.every((w) => w.run != null && w.km != null)) {
    const run = Math.round(started.reduce((t, w) => t + (w.run as number), 0));
    const planned = Math.round(started.reduce((t, w) => t + (w.km as number), 0));
    parts.push(`${run} of ${planned} km run so far`);
  }
  // Sessions hit: every started week of the phase held, else this week's alone.
  const sessionsOf = (ws: BlockWeek[]) => ws.flatMap((w) => w.held!.days.flatMap((d) => d.sessions))
    .filter((s) => s.type !== 'rest' && s.date <= today);
  if (started.length && started.every((w) => w.held)) {
    const due = sessionsOf(started);
    if (due.length) parts.push(`${due.filter((s) => s.done).length} of ${plural(due.length, 'session')} done`);
  } else {
    const now = weeks.find((w) => w.n === m.currentWeek && w.held);
    const due = now ? sessionsOf([now]) : [];
    if (due.length) parts.push(`this week ${due.filter((s) => s.done).length} of ${plural(due.length, 'session')} done`);
  }
  return parts.join(' · ');
}

/** "Endurance starts Mon 4 Jan: long runs get longer." for the phase you are in; race day after the last. */
export function nextOf(p: PhaseInfo, m: PlanModel): string | null {
  if (!p.current) return null;
  const next = m.phases.find((x) => x.from === p.to + 1);
  if (next) {
    const kind = phaseKind(next.name);
    const when = next.starts ? ` starts ${dayDate(next.starts)}` : ` starts in week ${next.from}`;
    return `Next: ${next.name}${when}${kind ? `: ${NEXT_WORDS[kind]}` : ''}.`;
  }
  return m.raceDay ? `Next: race day, ${m.raceDay}.` : null;
}

export type PhaseCopy = {
  name: string;
  current: boolean;
  /** "Weeks 9 to 17", "Week 25". */
  weeks: string;
  /** The collapsed row's one line: the goal's first sentence. */
  goalLine: string | null;
  goal: string | null;
  /** "28 Dec to 28 Feb": the phase's days. */
  dates: string | null;
  typical: string | null;
  success: string | null;
  progress: string | null;
  next: string | null;
  raceNote: string | null;
  spoken: string;
};

const weeksWords = (from: number, to: number) => (from === to ? `Week ${from}` : `Weeks ${from} to ${to}`);

/** Everything Block's row for a phase says, collapsed and open. */
export function phaseCopy(p: PhaseInfo, m: PlanModel, plan: PlanSummary | null, weeks: BlockWeek[], today: string,
  shapes: Map<number, WeekShape> = weekShapes(weeks, plan)): PhaseCopy {
  const f = phaseFacts(p, m, plan, shapes);
  const goal = goalOf(f, p.purpose);
  const dates = p.starts && p.ends ? rangeWords(p.starts, p.ends) : null;
  const typical = typicalOf(f);
  const success = successOf(f);
  const progress = progressOf(p, m, weeks, today);
  const next = nextOf(p, m);
  const note = p.hasRace ? raceNote(m) : null;
  const w = weeksWords(p.from, p.to);
  const spoken = [
    `${p.name}, ${w.toLowerCase()}${dates ? `, ${dates}` : ''}.`,
    goal,
    typical ? `Typical week: ${typical.replace(/ · /g, ', ').replace(/ \+ /g, ' and ')}.` : null,
    success ? `Signs it is working: ${success}` : null,
    progress ? `${progress.replace(/ · /g, ', ')}.` : null,
    next,
    note,
    p.current ? 'Now.' : null,
  ].filter(Boolean).join(' ');
  return { name: p.name, current: p.current, weeks: w, goalLine: firstSentence(goal), goal, dates, typical, success, progress, next, raceNote: note, spoken };
}
