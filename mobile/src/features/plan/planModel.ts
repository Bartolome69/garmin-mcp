// The one plan model. Week, Block, Today, the widgets, the sample Coach and the sample data
// all say a week number, a phase, the peak week, the race week or a range of days from here
// and nowhere else, so they cannot disagree: Week N on the Week tab is "Week N of M" on Block
// for the same Monday, the phases cover weeks 1 to M with no gap, and the peak week lies in
// Peak (in Build when the plan has no Peak).
//
// It is the twin of garmin_mcp/domain/plan_frame.py (the server's one table of weeks) and is held
// to the server's answers for every Monday of a 12-, 20- and 25-week plan by
// planFrames.fixture.json (written by scripts/domain_fixtures.py).
//
// Where it reads from, in order of trust:
//   'frame'   the plan object carries `calendar` (a server with the plan frame): every week's
//             Monday, phase and planned km are the server's own;
//   'phases'  an older server's plan object: the weeks are counted from `start`, a week's phase is
//             the phase whose weeks hold it, and kilometres are not known. A peak that lies outside
//             Peak (or Build) is dropped, never drawn;
//   'block'   no plan object at all: only what the block's own strings say, with no dates.
// Nothing is invented: what is not known is null and is left out of the words.
//
// Pure: no React, no clock of its own beyond the device's date for "before" and "after" the plan,
// and every date is read as a calendar date (domain/format.ts), never through a time zone.
import { daysBetween, localToday, mondayOf } from '../../data/today';
import { addDays, dayDate, parseDate, shortDate } from '../../domain/format';
import type { BlockVM } from './model';
import type { PlanCalendarWeek, PlanPhase, PlanSummary } from './summary';

/** The one line of what each phase is for, held equal to the server's PURPOSE (plan_frame.py) by planFrames.fixture.json. */
export const PURPOSE: Record<string, string> = {
  Base: 'Easy volume, one quality session a week',
  Build: 'Threshold and longer long runs',
  Peak: 'The two longest runs, race-pace work',
  Taper: 'Volume down, sharpness kept',
};
/** The label of the race week in a week's title; its phase stays Taper. */
export const RACE_WEEK = 'Race week';
export const BEFORE_PLAN = 'Before your plan';
export const AFTER_PLAN = 'After your plan';
export const BACK_TO_THIS_WEEK = 'Back to this week';
export const THIS_WEEK = 'This week';

const isoDate = (s: string | null | undefined): s is string => !!s && /^\d{4}-\d{2}-\d{2}$/.test(s);

export type WeekInfo = {
  n: number;
  /** The Monday; '' when the model has no dates (a block with no plan object). */
  start: string;
  /** The Sunday; '' when unknown. */
  end: string;
  phase: string | null;
  /** Index into `phases`; -1 when no phase holds the week. */
  phaseIndex: number;
  /** Planned kilometres; null when not known. */
  km: number | null;
  /** The server's kilometres run that week (typed optional calendar field); null when not sent. */
  runKm: number | null;
  /** What the week was planned at before it changed (typed optional calendar field); null when not sent. */
  plannedWas: number | null;
  peak: boolean;
  race: boolean;
  current: boolean;
};

export type PhaseInfo = {
  name: string;
  index: number;
  from: number;
  to: number;
  weeks: number;
  starts: string;
  /** The race day itself when the race week is inside, else the Sunday of the last week. '' when unknown. */
  ends: string;
  kmLow: number | null;
  kmHigh: number | null;
  /** The one line of what the phase is for; null for a label with no wording. */
  purpose: string | null;
  current: boolean;
  hasPeak: boolean;
  hasRace: boolean;
};

export type PlanModel = {
  weeks: number;
  /** 0 outside the plan. The server's, from the phone's date; the app never recomputes it from the clock. */
  currentWeek: number;
  /** Before week 1, inside the plan, or after the last week. */
  state: 'before' | 'during' | 'after';
  /** The Monday of week 1; null when no dates are known. */
  start: string | null;
  raceDate: string | null;
  /** "Sun 25 Apr", printed from the race's own date. */
  raceDay: string | null;
  raceWeek: number | null;
  peakWeek: number | null;
  peakKm: number | null;
  phases: PhaseInfo[];
  weekList: WeekInfo[];
  /** The phases tile weeks 1 to M with no gap and no overlap. */
  covered: boolean;
  source: 'frame' | 'phases' | 'block';
  /** Where the weeks come from: a Garmin-led plan or one Daash made; null when the payload does not say (no plan object). */
  planSource: 'garmin' | 'daash' | null;
};

// -- words ----------------------------------------------------------------------------------------

/** "5 to 25 Apr", across a month "28 Dec to 3 Jan". The twin of plan_frame.range_words. */
export function rangeWords(start: string, end: string): string {
  const a = parseDate(start), b = parseDate(end);
  return a.m === b.m ? `${a.d} to ${shortDate(end)}` : `${shortDate(start)} to ${shortDate(end)}`;
}

/** "14 to 20 Dec": a week's seven days in words. */
export const weekRangeWords = (monday: string): string => rangeWords(monday, addDays(monday, 6));

/** The one line for a phase: the server's when it is not just the name echoed, else the table's, else none. */
export function purposeOf(name: string, given?: string | null): string | null {
  if (given && given.trim() && given.trim() !== name) return given;
  return PURPOSE[name] ?? null;
}

/** "55 to 80 km/week", "60 km/week", or null when the range is not known. */
export function kmWords(low: number | null | undefined, high: number | null | undefined): string | null {
  if (low == null || high == null) return null;
  return low === high ? `${low} km/week` : `${low} to ${high} km/week`;
}

// -- the peak and the frame (twins of plan_frame.choose_peak and build_frame) ----------------------

/**
 * The peak week: the week with the most kilometres in Peak, in Build when the plan has no Peak, in any
 * training week otherwise. The race week is never the peak. A tie goes to the latest such week. Null
 * when there is nothing to choose from or any candidate's distance is not known.
 */
export function choosePeak(phases: (string | null)[], km: (number | null)[], raceWeek: number | null): number | null {
  if (!phases.some(Boolean)) return null; // no week has a phase: nothing for a peak to sit inside
  const weeks = phases.map((_, i) => i + 1).filter((n) => n !== raceWeek);
  let pool: number[] = [];
  for (const label of ['Peak', 'Build']) {
    pool = weeks.filter((n) => phases[n - 1] === label);
    if (pool.length) break;
  }
  if (!pool.length) pool = weeks;
  if (!pool.length || pool.some((n) => km[n - 1] == null)) return null;
  return pool.reduce((best, n) => ((km[n - 1] as number) >= (km[best - 1] as number) ? n : best));
}

export type FrameParts = Pick<PlanSummary, 'weeks' | 'phases' | 'calendar' | 'raceWeek' | 'peakWeek' | 'peakKm' | 'startKm' | 'frame'>;

/**
 * The plan frame from one phase label and one distance per week, counted from a Monday: the twin of
 * plan_frame.build_frame, for the sample plan and the tests. Phases are the runs of equal labels, so they
 * tile 1..M by construction.
 */
export function buildFrame(i: { start: string; phases: (string | null)[]; km: (number | null)[]; raceDate: string | null }): FrameParts {
  const m = i.phases.length;
  const first = mondayOf(i.start);
  let raceWeek: number | null = null;
  if (i.raceDate) {
    const k = Math.floor(daysBetween(first, mondayOf(i.raceDate)) / 7) + 1;
    raceWeek = k >= 1 && k <= m ? k : null;
  }
  const peakWeek = choosePeak(i.phases, i.km, raceWeek);
  const calendar: PlanCalendarWeek[] = i.phases.map((phase, k) => ({ n: k + 1, start: addDays(first, 7 * k), phase, km: i.km[k] == null ? null : Math.round(i.km[k] as number) }));
  const phases: PlanPhase[] = [];
  let n = 1;
  while (n <= m) {
    const label = i.phases[n - 1];
    let to = n;
    while (to < m && i.phases[to] === label) to += 1;
    if (label) {
      const body = Array.from({ length: to - n + 1 }, (_, k) => n + k).filter((w) => w !== raceWeek).map((w) => i.km[w - 1]);
      const known = body.length > 0 && body.every((v) => v != null);
      const holdsRace = raceWeek != null && raceWeek >= n && raceWeek <= to;
      phases.push({
        name: label, from: n, to, starts: addDays(first, 7 * (n - 1)),
        ends: holdsRace && i.raceDate ? i.raceDate : addDays(first, 7 * (to - 1) + 6),
        kmLow: known ? Math.round(Math.min(...(body as number[]))) : null,
        kmHigh: known ? Math.round(Math.max(...(body as number[]))) : null,
        purpose: PURPOSE[label] ?? null,
      });
    }
    n = to + 1;
  }
  const peakKm = peakWeek != null && i.km[peakWeek - 1] != null ? Math.round(i.km[peakWeek - 1] as number) : null;
  return { weeks: m, phases, calendar, raceWeek, peakWeek, peakKm, startKm: i.km[0] == null ? null : Math.round(i.km[0] as number), frame: 1 };
}

// -- the model ------------------------------------------------------------------------------------

type RawPhase = { name: string; from: number; to: number; starts?: string | null; ends?: string | null; kmLow?: number | null; kmHigh?: number | null; purpose?: string | null };
type RawWeek = { n: number; start: string; phase: string | null; km: number | null; runKm?: number | null; plannedWas?: number | null };

function assemble(i: {
  weeks: number; currentWeek: number; state: PlanModel['state']; start: string | null; raceDate: string | null; raceDay: string | null; raceWeek: number | null;
  raw: RawWeek[]; phases: RawPhase[]; peakWeek: number | null; peakKm: number | null; source: PlanModel['source']; planSource?: PlanModel['planSource'];
}): PlanModel {
  const M = i.weeks;
  const phaseAt = (n: number) => i.phases.findIndex((p) => n >= p.from && n <= p.to);
  const nameAt = (n: number): string | null => i.raw.find((w) => w.n === n)?.phase ?? null;
  // A peak that contradicts the phases (outside Peak, or outside Build when there is no Peak, or the race week) is
  // not drawn: an older server's first-of-the-maxima week can be in Build while Peak comes later.
  const names = new Set(i.phases.map((p) => p.name));
  const wanted = names.has('Peak') ? 'Peak' : names.has('Build') ? 'Build' : null;
  // And none with no phase at all: a peak sits inside a phase (the twin of choose_peak).
  const peakOk = i.phases.length > 0 && i.peakWeek != null && i.peakWeek >= 1 && i.peakWeek <= M && i.peakWeek !== i.raceWeek && (!wanted || nameAt(i.peakWeek) === wanted);
  const peakWeek = peakOk ? i.peakWeek : null;
  const peakKm = peakOk ? i.peakKm : null;
  const weekList: WeekInfo[] = i.raw.map((w) => {
    const start = w.start || (i.start ? addDays(i.start, 7 * (w.n - 1)) : '');
    return {
      n: w.n, start, end: start ? addDays(start, 6) : '', phase: w.phase, phaseIndex: w.phase ? phaseAt(w.n) : -1, km: w.km,
      runKm: typeof w.runKm === 'number' ? w.runKm : null, plannedWas: typeof w.plannedWas === 'number' ? w.plannedWas : null,
      peak: w.n === peakWeek, race: w.n === i.raceWeek, current: w.n === i.currentWeek,
    };
  });
  const phases: PhaseInfo[] = i.phases.map((p, index) => {
    const startWeek = weekList[p.from - 1], endWeek = weekList[p.to - 1];
    const holdsRace = i.raceWeek != null && i.raceWeek >= p.from && i.raceWeek <= p.to;
    const starts = startWeek?.start || (isoDate(p.starts) ? p.starts : '');
    const ends = isoDate(p.ends) ? p.ends : holdsRace && i.raceDate ? i.raceDate : endWeek?.end ?? '';
    return {
      name: p.name, index, from: p.from, to: p.to, weeks: p.to - p.from + 1, starts, ends,
      kmLow: p.kmLow ?? null, kmHigh: p.kmHigh ?? null, purpose: purposeOf(p.name, p.purpose),
      current: i.currentWeek >= p.from && i.currentWeek <= p.to,
      hasPeak: peakWeek != null && peakWeek >= p.from && peakWeek <= p.to, hasRace: holdsRace,
    };
  });
  const sorted = [...phases].sort((a, b) => a.from - b.from);
  const covered = sorted.length > 0 && sorted[0].from === 1 && sorted[sorted.length - 1].to === M && sorted.every((p, k) => k === 0 || p.from === sorted[k - 1].to + 1);
  return {
    weeks: M, currentWeek: i.currentWeek, state: i.state, start: i.start, raceDate: i.raceDate, raceDay: i.raceDay, raceWeek: i.raceWeek,
    peakWeek, peakKm, phases, weekList, covered, source: i.source, planSource: i.planSource ?? null,
  };
}

function stateOf(currentWeek: number, start: string | null, today: string): PlanModel['state'] {
  if (currentWeek > 0) return 'during';
  return start && today < start ? 'before' : 'after';
}

const memo = new WeakMap<PlanSummary, { today: string; model: PlanModel }>();

/** The plan model from the plan object (Plan, Today and the reveal all carry it). The same object and day give the same model. */
export function planModel(plan: PlanSummary, today: string = localToday()): PlanModel {
  const known = memo.get(plan);
  if (known && known.today === today) return known.model;
  const model = buildModel(plan, today);
  memo.set(plan, { today, model });
  return model;
}

function buildModel(plan: PlanSummary, today: string): PlanModel {
  const M = plan.weeks;
  const framed = (plan.frame ?? 0) >= 1 && Array.isArray(plan.calendar) && plan.calendar.length === M;
  const raceDate = isoDate(plan.raceDate) ? plan.raceDate : null;
  let raceWeek: number | null = null;
  if (framed) raceWeek = plan.raceWeek ?? null;
  else if (raceDate) {
    const k = Math.floor(daysBetween(plan.start, mondayOf(raceDate)) / 7) + 1;
    raceWeek = k >= 1 && k <= M ? k : null;
  }
  const phaseName = (n: number) => plan.phases.find((p) => n >= p.from && n <= p.to)?.name ?? null;
  const raw: RawWeek[] = framed
    ? (plan.calendar as PlanCalendarWeek[]).map((w) => ({ n: w.n, start: w.start, phase: w.phase, km: w.km, runKm: w.runKm, plannedWas: w.plannedWas }))
    : Array.from({ length: M }, (_, k) => ({ n: k + 1, start: addDays(plan.start, 7 * k), phase: phaseName(k + 1), km: null }));
  return assemble({
    weeks: M, currentWeek: plan.currentWeek, state: stateOf(plan.currentWeek, plan.start, today), start: plan.start, raceDate,
    raceDay: raceDate ? dayDate(raceDate) : plan.raceDay, raceWeek, raw, phases: plan.phases, peakWeek: plan.peakWeek, peakKm: plan.peakKm,
    source: framed ? 'frame' : 'phases', planSource: planSourceOf(plan),
  });
}

/** Where the plan's weeks come from: the server's `source`, else (an older server) a Garmin-led plan's id, "garmin:LM"; null with no id. */
export function planSourceOf(plan: Pick<PlanSummary, 'id' | 'source'>): 'garmin' | 'daash' | null {
  if (plan.source === 'garmin' || plan.source === 'daash') return plan.source;
  if (!plan.id) return null;
  return plan.id.startsWith('garmin:') ? 'garmin' : 'daash';
}

/**
 * The model from the block's own strings, for a server that sends no plan object: its weeks, phases, this
 * week and peak line. No dates (its phases' starts are words), no kilometres by week, no race week.
 */
export function planFromBlock(block: BlockVM): PlanModel | null {
  if (!block || !(block.totalWeeks > 0) || !Array.isArray(block.phases)) return null;
  const M = block.totalWeeks;
  const m = /^Peak week (\d+)(?: · (\d+) km)?$/.exec(block.peak ?? '');
  const lead = block.phases.find((p) => p.from === 1);
  const start = lead && isoDate(lead.starts) ? lead.starts : null;
  const name = (n: number) => block.phases.find((p) => n >= p.from && n <= p.to)?.name ?? null;
  return assemble({
    weeks: M, currentWeek: block.currentWeek, state: block.currentWeek > 0 ? 'during' : /^Starts /.test(block.now ?? '') ? 'before' : 'after', start,
    raceDate: null, raceDay: block.raceDate || null, raceWeek: null,
    raw: Array.from({ length: M }, (_, k) => ({ n: k + 1, start: start ? addDays(start, 7 * k) : '', phase: name(k + 1), km: null })),
    phases: block.phases.map((p) => ({ name: p.name, from: p.from, to: p.to, starts: p.starts, purpose: p.purpose ?? p.focus })),
    peakWeek: m ? Number(m[1]) : null, peakKm: m && m[2] ? Number(m[2]) : null, source: 'block',
  });
}

// -- reading it -----------------------------------------------------------------------------------

/** A week's number in the plan, 0 outside it (before week 1, after the last, or with no dates). */
export function weekNumberOf(m: PlanModel, monday: string): number {
  if (!m.start) return 0;
  const k = Math.floor(daysBetween(m.start, mondayOf(monday)) / 7) + 1;
  return k >= 1 && k <= m.weeks ? k : 0;
}

export const weekAt = (m: PlanModel, n: number): WeekInfo | null => m.weekList[n - 1] ?? null;

export function phaseOfWeek(m: PlanModel, n: number): PhaseInfo | null {
  const w = weekAt(m, n);
  return w && w.phaseIndex >= 0 ? m.phases[w.phaseIndex] ?? null : null;
}

/** "Week 7 of 20 · Build", "Week 20 of 20 · Race week", "Week 7 of 20" when no phase is known. '' outside the plan. */
export function weekLabel(m: PlanModel, n: number): string {
  const w = weekAt(m, n);
  if (!w) return '';
  const head = `Week ${w.n} of ${m.weeks}`;
  return w.race ? `${head} · ${RACE_WEEK}` : w.phase ? `${head} · ${w.phase}` : head;
}

/** "Week 7 of 20" for this week, or null outside the plan: the phrase the server's kicker carries. */
export const weekOf = (m: PlanModel): string | null => (m.currentWeek > 0 ? `Week ${m.currentWeek} of ${m.weeks}` : null);

/** The title of the week starting on `monday`, inside the plan or not. '' when the model has no dates. */
export function weekTitle(m: PlanModel, monday: string): string {
  if (!m.start) return '';
  const n = weekNumberOf(m, monday);
  return n ? weekLabel(m, n) : mondayOf(monday) < m.start ? BEFORE_PLAN : AFTER_PLAN;
}

/** A title as it is spoken: the dot is a pause. */
export const spoken = (words: string): string => words.replace(/ · /g, ', ');

export type WeekHeading = {
  title: string;
  /** Whole weeks from this week to the one shown. */
  delta: number;
  relative: 'this' | 'next' | 'last' | null;
  isCurrent: boolean;
  /** "Next week" or "Last week" for the weeks beside this one, else null (the range is the label). */
  relativeWord: string | null;
};

/**
 * What the Week header says about the week shown: its title from the plan model (the server's own title
 * when there is no plan object), and how it stands to this week. The relative word starts the second line;
 * the range of days is said once there.
 */
export function weekHeading(m: PlanModel | null, monday: string, currentMonday: string, serverTitle: string): WeekHeading {
  const delta = Math.round(daysBetween(currentMonday, monday) / 7);
  const relative = delta === 0 ? 'this' : delta === 1 ? 'next' : delta === -1 ? 'last' : null;
  const own = m && m.source !== 'block' ? weekTitle(m, monday) : '';
  return { title: own || serverTitle, delta, relative, isCurrent: delta === 0, relativeWord: relative === 'next' ? 'Next week' : relative === 'last' ? 'Last week' : null };
}

/** The second line of the header: "Next week · 30 Nov to 6 Dec · 0 of 54 km", or the server's own line as it is. */
export const summaryLine = (summary: string, h: Pick<WeekHeading, 'relativeWord'>): string => (h.relativeWord ? `${h.relativeWord} · ${summary}` : summary);

/**
 * The second line of the header for a week whose sessions are not here (yet): its days and, when the plan knows it, its planned
 * distance: "14 to 20 Dec · 54 km planned". Never a count of sessions done, and never a number the plan does not know.
 */
export function pendingSummary(m: PlanModel | null, monday: string): string {
  const range = weekRangeWords(monday);
  const n = m ? weekNumberOf(m, monday) : 0;
  const km = m && n ? weekAt(m, n)?.km ?? null : null;
  return km != null ? `${range} · ${km} km planned` : range;
}

/** The race week, said once: "Race week is week 20, Sun 25 Apr." */
export const raceNote = (m: PlanModel): string | null => (m.raceWeek ? `Race week is week ${m.raceWeek}${m.raceDay ? `, ${m.raceDay}` : ''}.` : null);

/** "Peak week 17 · 80 km", "Peak week 17" when its distance is not known, null when the peak is not known. */
export function peakText(m: PlanModel): string | null {
  if (m.peakWeek == null) return null;
  return m.peakKm != null ? `Peak week ${m.peakWeek} · ${m.peakKm} km` : `Peak week ${m.peakWeek}`;
}

/** The peak as a stat value: "Week 17 · 80 km". */
export const peakValue = (m: PlanModel): string | null => (m.peakWeek == null ? null : m.peakKm != null ? `Week ${m.peakWeek} · ${m.peakKm} km` : `Week ${m.peakWeek}`);

/** What the header's first stat says: "Week 7 of 20", "Starts Mon 7 Dec" before the plan, "Plan finished" after. */
export function nowValue(m: PlanModel): string {
  if (m.currentWeek > 0) return `Week ${m.currentWeek} of ${m.weeks}`;
  if (m.state === 'before' && m.start) return `Starts ${dayDate(m.start)}`;
  return m.state === 'before' ? 'Not started' : 'Plan finished';
}

export type PhaseLine = { title: string; dates: string; km: string | null; purpose: string | null; raceNote: string | null; spoken: string };

/** One phase's legend row: its name, its weeks and days, its weekly kilometres and its one line of purpose. */
export function phaseLine(p: PhaseInfo, m: PlanModel): PhaseLine {
  const weeksWords = p.from === p.to ? `Week ${p.from}` : `Weeks ${p.from} to ${p.to}`;
  const days = p.starts && p.ends ? rangeWords(p.starts, p.ends) : null;
  const km = kmWords(p.kmLow, p.kmHigh);
  const note = p.hasRace ? raceNote(m) : null;
  const head = [`${p.name}, ${weeksWords.toLowerCase()}`, days, km ? km.replace('km/week', 'km a week') : null].filter(Boolean).join(', ');
  return {
    title: p.name,
    dates: [weeksWords, days].filter(Boolean).join(' · '),
    km,
    purpose: p.purpose,
    raceNote: note,
    spoken: [`${head}.`, p.purpose ? `${p.purpose}.` : null, note, p.current ? 'Now.' : null].filter(Boolean).join(' '),
  };
}

/** The timeline's whole spoken summary: the legend rows are the readable content; this is the picture in words. */
export function timelineSpoken(m: PlanModel): string {
  const parts = [`Plan timeline, ${m.weeks} weeks.`];
  if (m.phases.length) parts.push(`${m.phases.map((p) => `${p.name} ${p.from === p.to ? `week ${p.from}` : `weeks ${p.from} to ${p.to}`}`).join(', ')}.`);
  if (m.currentWeek > 0) {
    // The week and the phase that holds it (the race week is in Taper): the picture's "now" in words.
    const phase = phaseOfWeek(m, m.currentWeek)?.name;
    const race = weekAt(m, m.currentWeek)?.race;
    parts.push(`You are in week ${m.currentWeek}${phase ? `, ${phase}${race ? ', race week' : ''}` : race ? ', race week' : ''}.`);
  }
  else if (m.state === 'before' && m.start) parts.push(`The plan starts ${dayDate(m.start)}.`);
  else if (m.state === 'after') parts.push('The plan has finished.');
  if (m.peakWeek != null) parts.push(`Peak week is week ${m.peakWeek}.`);
  if (m.raceWeek != null) parts.push(`Race week is week ${m.raceWeek}.`);
  return parts.join(' ');
}

export type SinglePhase = { title: string; dates: string; km: string | null; raceNote: string | null; spoken: string; current: boolean };

/**
 * The one legend row of a plan that names no phase (a Garmin-led plan whose workouts carry none): never a made-up
 * phase, only what is known: the plan's weeks and days, its weekly kilometres when every training week's distance is
 * known, and the race week. Null when the plan has phases (their rows say it) or no weeks.
 */
export function singlePhase(m: PlanModel): SinglePhase | null {
  if (m.phases.length || m.weeks < 1) return null;
  const title = m.planSource === 'garmin' ? 'Plan from Garmin Coach' : 'Your plan';
  const weeksWords = m.weeks === 1 ? 'Week 1' : `Weeks 1 to ${m.weeks}`;
  const first = m.weekList[0]?.start || m.start || '';
  const last = m.weekList[m.weeks - 1]?.end || '';
  const end = m.raceDate && m.raceWeek ? m.raceDate : last;
  const days = first && end ? rangeWords(first, end) : null;
  const body = m.weekList.filter((w) => !w.race);
  const known = body.length > 0 && body.every((w) => w.km != null);
  const km = known ? kmWords(Math.min(...body.map((w) => w.km as number)), Math.max(...body.map((w) => w.km as number))) : null;
  const note = raceNote(m);
  const current = m.currentWeek > 0;
  const spoken = [`${title}.`, `${[weeksWords, days].filter(Boolean).join(', ')}.`, km ? `${km.replace('km/week', 'kilometres a week')}.` : null, note, current ? `You are in week ${m.currentWeek}.` : null].filter(Boolean).join(' ');
  return { title, dates: [weeksWords, days].filter(Boolean).join(' · '), km, raceNote: note, spoken, current };
}

/** "20 weeks to London Marathon", the one way every surface titles the block. */
export function planTitle(plan: PlanSummary): string {
  return plan.name ? `${plan.weeks} weeks to ${plan.name}` : plan.raceDate ? `${plan.weeks} weeks to race day` : `${plan.weeks} weeks of training`;
}
