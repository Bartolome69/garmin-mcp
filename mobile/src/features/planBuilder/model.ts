// The plan builder (Dec 26), the web app's own (garmin_mcp/app/app.js, "Build a plan") in the native app: the
// answers, the rules that act on them, and the words worked out from them. Nothing here draws or asks the server,
// and no plan is made here: every plan the preview shows is the server's (garmin_mcp/plan_builder.py), from the
// same answers, so both apps build the same one.
import { addDays, DAYS, parseDate, shortDate, weekday } from '../../domain/format';
import { distance, isMiles, KM_PER_MI } from '../../domain/units';
import { daysBetween } from '../../data/today';

export type Tier = 'A' | 'B' | 'C';
export type Level = 'new' | 'regular' | 'exp';
export type Injury = 'none' | 'niggle' | 'back' | 'hurts';
export type OpenGoal = 'faster' | 'base' | 'fit';
export type Dist = '5k' | '10k' | 'half' | 'marathon';
export type RaceDist = Dist | 'ultra';
export type Amount = 'keep' | 'build' | 'more';
export type Style = 'steady' | 'balanced' | 'faster' | 'pick';

/** A race on the races step. `demoted`: made a fun run here, because it sat too close to another. */
export type Race = { id: string; key?: string; name: string; date: string; km: number; meta?: string; tier: Tier; demoted?: boolean };

/** GET /app/api/build: what the runner's watch says, to fill the steps in. */
export type Inputs = {
  avg_km?: number; longest_km?: number; longest_on?: string;
  bars?: { l: string; v: number }[];
  recent?: { name: string; on: string; time: string };
  days?: number; level?: Level; level_line?: string;
  predictions?: { l: string; v: string }[];
  races?: Race[];
  usual_days?: number[]; long_day?: number; parkrun_day?: number;
  faster_ok?: boolean; starts: string;
  window?: { from: string; to: string; said?: string | null };
  thin?: boolean; none?: boolean; today: string;
  replacing?: { count: number; from: string } | null;
};

export type StartOption = { date: string; said: string; note: string };
/** When the plan starts, and every other Monday it could. */
export type Start = StartOption & { picked: boolean; options: StartOption[] };
export type SessionKind = 'race' | 'hard' | 'long' | 'easy';
export type PreviewWeek = {
  n: number; starts: string; phase: string; km: number; dates: string; month: string; race?: 'A' | 'B' | null; recovery?: boolean | null;
  sessions: { kind: SessionKind; type: string; name: string; km: number; day?: string }[];
};
export type Preview = {
  title: string; sub: string; weeks: PreviewWeek[]; peak_week: number; peak_km: number; start_km: number; now_km: number; count: number;
  whys: { k: string; t: string; step: string }[]; checks: string[]; phases: { label: string; weeks: number }[];
};
export type Verdict = { kind: 'realistic' | 'stretch' | 'ambitious'; chip: string; why: string };

/** POST /app/api/build/plan: what a step needs from the answers so far. */
export type PlanAnswer = {
  faster_ok?: boolean; chips?: string[] | null; verdict?: Verdict | null; too_close?: boolean | null; race_note?: string | null;
  /** Absent from a server older than the start choice. */
  start?: Start | null;
  replacing?: { count: number; from: string } | null;
  picked?: string | null; problem?: string | null;
  amounts?: { id: Amount; peak: number; t: string; d: string; rec?: boolean }[];
  preview?: Preview | null;
  elsewhere?: { count: number; first: string } | null;
  waits?: { count: number; until: string; starts: string } | null;
  other_plan?: { name: string; on: string; app?: string } | null;
};

/** GET and POST /app/api/build/send. */
export type SendJob = {
  state: 'none' | 'sending' | 'done' | 'error'; sent?: number; total?: number; weeks?: number; first?: string; said?: string;
  first_date?: string; replaced?: boolean; replaced_later?: boolean;
};

export type Answers = {
  avg_km: number; longest_km: number; level: Level; races: Race[]; goal_time: string | null;
  /** No race in mind: open_goal (and open_distance) say what for. */
  open: boolean; open_goal: OpenGoal; open_distance: Dist;
  days: number; out: number[]; long_day: number;
  /** The Monday picked, or null for the soonest. */
  start: string | null;
  amount: Amount; injury: Injury; style: Style;
  /** Why a race was just made a fun run. */
  note: string;
  /** The race just taken out, with the races as they were, to put back until the races next change. */
  removed?: { race: Race; races: Race[]; open: boolean; goal_time: string | null } | null;
  /** The furthest step seen. */
  reached: number;
};

export type StepId = '1' | '2' | '2c' | '3' | '4' | '5' | '6' | '7' | 'hurt';
export const STEPS: readonly StepId[] = ['1', '2', '2c', '3', '4', '5', '6', '7', 'hurt'];
export const STEP_COUNT = 7;
/** A step's place in the seven (the goal without a race is step 2 too); null for the "get it looked at" page. */
export const stepNumber = (s: StepId): number | null => (s === 'hurt' ? null : Number(s[0]));

export const LEVELS: readonly { key: Level; label: string }[] = [
  { key: 'new', label: 'Under 6 months' }, { key: 'regular', label: 'Up to 2 years' }, { key: 'exp', label: '2 years +' }];
const LEVEL_LINES: Record<Level, string> = { new: 'Most weeks, for a few months', regular: 'Most weeks, for over a year', exp: 'Most weeks, for years' };
export const INJURIES: readonly { key: Injury; title: string; sub: string }[] = [
  { key: 'none', title: 'None', sub: 'Running feels fine.' },
  { key: 'niggle', title: 'A niggle now', sub: 'Something’s a bit sore but you can run easy.' },
  { key: 'back', title: 'Coming back from injury', sub: 'You’ve had time off and are running again.' },
  { key: 'hurts', title: 'Something hurts now', sub: 'It hurts to run, or it gets worse as you go.' }];
export const GOALS: readonly { key: OpenGoal; title: string; sub: string }[] = [
  { key: 'faster', title: 'Get faster at a distance', sub: 'Sharper sessions aimed at one distance.' },
  { key: 'base', title: 'Build a base', sub: 'More easy running, ready for a race plan later.' },
  { key: 'fit', title: 'General fitness', sub: 'A steady mix, about the same each week.' }];
export const DISTS: readonly { key: Dist; label: string; km: number }[] = [
  { key: '5k', label: '5K', km: 5 }, { key: '10k', label: '10K', km: 10 }, { key: 'half', label: 'Half', km: 21.1 }, { key: 'marathon', label: 'Marathon', km: 42.2 }];
export const STYLES: readonly { key: Style; title: string; sub: string; based: string }[] = [
  { key: 'steady', title: 'Steady', sub: 'Mostly easy, with one harder day a week.', based: 'Based on 80/20 training' },
  { key: 'balanced', title: 'Balanced', sub: 'Two harder days a week, paced from your race times.', based: 'Based on Jack Daniels style paces' },
  { key: 'faster', title: 'Faster', sub: 'Several controlled threshold sessions, kept in check by heart rate.', based: 'Based on Norwegian singles style' },
  { key: 'pick', title: 'Pick for me', sub: 'Chosen from your days, races and history.', based: '' }];
export const DAYS_LONG = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

/** A goal race's distance as a word for counting: never its name or date. */
export const distWord = (km: number): string => DISTS.find((d) => d.km === km)?.key ?? (km > 42.2 ? 'ultra' : 'other');

// -- the answers ----------------------------------------------------------------------------

/** A race outside the dates a plan can reach: before this block starts, or past the 30 weeks ahead. */
export function outside(r: Pick<Race, 'date'>, i: Inputs): 'before' | 'after' | null {
  const w = i.window;
  return w ? (r.date < w.from ? 'before' : r.date > w.to ? 'after' : null) : null;
}

export function freshAnswers(i: Inputs): Answers {
  const races = (i.races ?? []).map((r) => ({ ...r, tier: outside(r, i) ? 'C' as const : r.tier }));
  return {
    avg_km: i.avg_km ?? 0, longest_km: i.longest_km ?? 0, level: i.level ?? 'regular',
    races, goal_time: null, open: !races.some((r) => r.tier === 'A'), open_goal: 'faster', open_distance: 'half',
    days: i.days ?? 4, out: [], long_day: i.long_day ?? 6, start: null,
    amount: 'build', injury: 'none', style: i.level === 'new' ? 'steady' : 'balanced', note: '', reached: 1,
  };
}

/** The race the plan builds to: the last A race it can reach, or none. */
export function goalRace(a: Answers, i: Inputs): Race | null {
  if (a.open) return null;
  return byDate(a.races.filter((r) => r.tier === 'A' && !outside(r, i))).pop() ?? null;
}

export const byDate = (races: Race[]): Race[] => [...races].sort((x, y) => x.date.localeCompare(y.date));

/**
 * What the server is sent: the answers alone, without the screen's own notes. With no race in mind an A race is
 * raced as a B, and races the plan can't reach are left out.
 */
export function sendable(a: Answers, i: Inputs) {
  const { races, open, note: _note, reached: _reached, removed: _removed, ...rest } = a;
  return { ...rest, races: races.filter((r) => !outside(r, i)).map((r) => ({ name: r.name, date: r.date, km: r.km, tier: open && r.tier === 'A' ? 'B' as const : r.tier })) };
}

/** One B race every 3 weeks, and none in the 10 days before the goal: the others become fun runs, and `note` says which. */
export function settle(a: Answers, i: Inputs, changed: string | null): Answers {
  const races = a.races.map((r) => ({ ...r }));
  const goal = goalRace({ ...a, races }, i);
  let note = '';
  let last: Race | null = null;
  for (const r of byDate(races)) {
    if (r.tier !== 'B' || outside(r, i)) continue;
    const toGoal = goal ? daysBetween(r.date, goal.date) : -1;
    const nearGoal = goal !== null && toGoal >= 0 && toGoal <= 10;
    const nearLast = last !== null && daysBetween(last.date, r.date) < 21;
    if (nearGoal || nearLast) {
      const drop: Race = nearLast && r.id === changed ? last! : r;
      drop.tier = 'C';
      drop.demoted = true;
      note = nearGoal ? `${drop.name} is too close to ${goal!.name}, so it’s now a fun run.`
        : `Racing more often than every 3 weeks leaves little room for training. ${drop.name} is now a fun run.`;
      if (drop === last) last = r;
    } else last = r;
  }
  return { ...a, races, note };
}

/** A race marked A, B or C by the runner. */
export function setTier(a: Answers, i: Inputs, id: string, tier: Tier): Answers {
  const races = a.races.map((r) => (r.id === id ? { ...r, tier, demoted: false } : r));
  return settle({ ...a, races, removed: null, open: tier === 'A' ? false : a.open }, i, id);
}

/** Two A races can't both be peaked for: the pair, and the weeks between them. */
export function twoGoals(a: Answers): { early: Race; weeks: number } | null {
  const goals = byDate(a.races.filter((r) => r.tier === 'A'));
  if (a.open || goals.length < 2) return null;
  return { early: goals[0], weeks: Math.round(daysBetween(goals[0].date, goals[goals.length - 1].date) / 7) };
}

/** A race typed in: the goal when there's none yet and it's 10 km or more, else a race on the way. */
export function addRace(a: Answers, i: Inputs, r: { id: string; name: string; date: string; dist: RaceDist; km: number }): Answers {
  const first = r.km >= 10 && !a.races.some((x) => x.tier === 'A');
  const race: Race = { id: r.id, name: r.name, date: r.date, km: r.km, tier: first ? 'A' : r.km >= 10 ? 'B' : 'C',
    meta: `${r.dist === 'ultra' ? `Ultra · ${r.km} km` : DISTS.find((d) => d.key === r.dist)!.label} · added` };
  return settle({ ...a, races: [...a.races, race], removed: null, open: first ? false : a.open }, i, r.id);
}

/** A race out of this plan. One on the calendar stays there. With no A race left, there is no race in mind. */
export function removeRace(a: Answers, i: Inputs, id: string): Answers {
  const race = a.races.find((r) => r.id === id);
  if (!race) return a;
  const goal = goalRace(a, i)?.id === id;
  // A race made a fun run for sitting too close to another is weighed again without this one.
  const races = a.races.filter((r) => r.id !== id).map((r) => (r.demoted ? { ...r, tier: 'B' as const, demoted: false } : r));
  return settle({ ...a, races, removed: { race, races: a.races, open: a.open, goal_time: goal ? a.goal_time : null },
    goal_time: goal ? null : a.goal_time, open: a.open || !races.some((r) => r.tier === 'A') }, i, null);
}

/** The race just taken out, back as it was. */
export function restoreRace(a: Answers, i: Inputs): Answers {
  const was = a.removed;
  return was ? settle({ ...a, races: was.races, open: was.open, goal_time: a.goal_time ?? was.goal_time, removed: null }, i, null) : a;
}

/** The same race twice: the same name on the same day, however it was typed. */
export function sameRace(x: Pick<Race, 'name' | 'date'>, y: Pick<Race, 'name' | 'date'>): boolean {
  const plain = (s: string) => s.trim().replace(/\s+/g, ' ').toLowerCase();
  return x.date === y.date && plain(x.name) === plain(y.name);
}

/** Why a typed race can't be added, or null when it can. */
export function raceProblem(name: string, date: string | null, dist: RaceDist, km: number, i: Inputs, races: readonly Race[] = []): string | null {
  if (!name.trim() || !date) return 'Give the race a name and a date, like 14 Mar 2027.';
  const from = i.window?.from ?? i.today;
  if (date < from || (i.window && date > i.window.to)) {
    return i.window?.said ?? `Pick a date from ${shortDate(from)}${i.window ? ` to ${shortDate(i.window.to)}` : ''}: that’s as far as a plan can reach.`;
  }
  if (races.some((r) => sameRace(r, { name, date }))) return `${name.trim()} is already in your races on that day.`;
  if (dist === 'ultra' && !(km >= 43 && km <= 250)) return isMiles() ? 'An ultra is 27 to 155 miles.' : 'An ultra is 43 to 250 km.';
  return null;
}

/** Days a week: fewer free days than that gives some of the days off back. */
export function setDays(a: Answers, days: number): Answers {
  return { ...a, days, out: 7 - a.out.length < days ? a.out.slice(0, 7 - days) : a.out };
}

/** A day the runner can't run, on or off; null when it would leave fewer days than they want to run. */
export function toggleOut(a: Answers, d: number): Answers | null {
  if (a.out.includes(d)) return { ...a, out: a.out.filter((x) => x !== d) };
  if (6 - a.out.length < a.days) return null;
  const out = [...a.out, d].sort((x, y) => x - y);
  return { ...a, out, long_day: a.long_day === d ? [6, 5, 0, 1, 2, 3, 4].find((x) => !out.includes(x))! : a.long_day };
}

export function setInjury(a: Answers, injury: Injury): Answers {
  return { ...a, injury, amount: injury !== 'none' && a.amount === 'more' ? 'build' : a.amount };
}

/** What the server's answer rules out: a start it can no longer have, an amount or a style no longer offered. */
export function reconcile(a: Answers, step: StepId, d: PlanAnswer): Answers {
  let next = a;
  if (d.start && a.start && d.start.date !== a.start) next = { ...next, start: null };
  if (step === '4' && d.amounts && !d.amounts.some((o) => o.id === a.amount)) next = { ...next, amount: d.amounts.length > 1 ? 'build' : 'keep' };
  if (step === '6' && d.faster_ok === false && a.style === 'faster') next = { ...next, style: 'balanced' };
  return next;
}

// -- from the Coach -------------------------------------------------------------------------

export type CoachRace = { name: string; dist: RaceDist | null; month: string | null };

/**
 * The race and day the Coach's message named. A race already on the calendar that day (or that month, at that
 * distance) becomes the goal; a day it doesn't have is added as the goal; with only a distance or a month, `ask`
 * is what Add a race opens with, for the day to be picked.
 */
export function coachPrefill(a: Answers, i: Inputs, said: { dist?: string; date?: string; month?: string; name?: string }, id: string): { answers: Answers; ask: CoachRace | null } {
  const dist = ([...DISTS.map((d) => d.key), 'ultra'] as string[]).includes(said.dist ?? '') ? said.dist as RaceDist : null;
  const km = dist === 'ultra' ? 50 : DISTS.find((d) => d.key === dist)?.km ?? null;
  const near = (r: Race) => km !== null && (Math.abs(r.km - km) < 0.6 || (dist === 'ultra' && r.km > 42.2));
  const goal = (races: Race[], pick: string) => settle({ ...a, open: false,
    races: races.map((r) => (r.id === pick ? { ...r, tier: 'A' as const } : r.tier === 'A' ? { ...r, tier: 'B' as const } : r)) }, i, pick);
  const hit = a.races.find((r) => !outside(r, i)
    && (said.date ? r.date === said.date : !!said.month && r.date.startsWith(said.month) && near(r)));
  if (hit) return { answers: goal(a.races, hit.id), ask: null };
  if (said.date && km !== null && dist && !outside({ date: said.date }, i)) {
    const label = DISTS.find((d) => d.key === dist)?.label ?? 'Ultra';
    return { answers: goal([...a.races, { id, name: said.name || label, date: said.date, km, meta: `${label} · added`, tier: 'A' }], id), ask: null };
  }
  return { answers: a, ask: { name: said.name ?? '', dist, month: said.date?.slice(0, 7) ?? said.month ?? null } };
}

/** From Today's race card: that race is the goal, and any other main race becomes a build-up one. Null when it isn't on the calendar read. */
export function pickRace(a: Answers, i: Inputs, key: string): Answers | null {
  const hit = a.races.find((r) => r.key === key && !outside(r, i));
  return hit ? settle({ ...a, open: false,
    races: a.races.map((r) => (r.id === hit.id ? { ...r, tier: 'A' as const } : r.tier === 'A' ? { ...r, tier: 'B' as const } : r)) }, i, hit.id) : null;
}

// -- words ----------------------------------------------------------------------------------

export const levelLine = (a: Answers, i: Inputs): string => (i.level === a.level && i.level_line ? i.level_line : LEVEL_LINES[a.level]);

/** One step of a number the runner sets: a whole km, or a whole mile for a runner on miles. */
export function stepKm(km: number, by: 1 | -1, max: number): number {
  const next = isMiles() ? Math.round((Math.round(distance(km)) + by) * KM_PER_MI * 100) / 100 : km + by;
  return Math.max(0, Math.min(max, next));
}

/** What an injury changes about the plan. */
export function injuryLines(a: Answers): string[] {
  if (a.injury === 'niggle') return ['A gentler build: about 5% a week, not 10%.', 'Easy running only for the first 3 weeks.', 'Build more is off. You can change this later.'];
  if (a.injury === 'back') return [`Starts at ${Math.round(Math.max(6, a.avg_km) * 0.7)} km a week, below your recent average.`, 'Easy running only for the first 3 weeks.', 'An easier week every third week.'];
  return [];
}

/** Why Build more isn't among the amounts. */
export function noMoreLine(a: Answers): string {
  if (a.level === 'new') return 'Build more isn’t offered on a first plan. It opens up once you’ve finished one.';
  return a.injury === 'niggle' || a.injury === 'back' ? 'Build more isn’t offered while you’re carrying a niggle.' : '';
}

/** Why the Faster style can't be picked, or '' when it can. */
export function fasterNote(a: Answers, i: Inputs, p: PlanAnswer, source: string): string {
  if (a.days < 4) return `Needs 4 or more days a week and heart-rate data. You picked ${a.days} days.`;
  if (!i.faster_ok) return `Needs heart-rate data from ${source}, which it doesn’t have yet.`;
  if (a.level === 'new') return 'Opens up once you’ve finished a plan.';
  if (a.injury === 'niggle' || a.injury === 'back') return 'Not while you’re easing back.';
  return p.faster_ok === false ? 'Not offered for this plan.' : '';
}

/** A week against the one before it (week 1 against now). `tone`: a jump over 4 km is amber, an easier week green. */
export function weekChange(p: Preview, k: number): { text: string; tone: 'muted' | 'warn' | 'good' } {
  const w = p.weeks[k];
  const by = w.km - (k ? p.weeks[k - 1].km : p.now_km);
  if (!k) return { text: by === 0 ? 'Same as you run now' : `${by > 0 ? '+' : '−'}${Math.abs(by)} km on now`, tone: 'muted' };
  if (by === 0) return { text: 'Same as last week', tone: 'muted' };
  return by > 0 ? { text: `+${by} km on last week`, tone: by > 4 ? 'warn' : 'muted' }
    : { text: `${w.phase === 'Taper' ? 'Tapering' : 'Easier week'}: −${Math.abs(by)} km`, tone: 'good' };
}

/** The preview's chart in words, with its numbers. */
export function chartSpoken(p: Preview): string {
  const races = p.weeks.filter((w) => w.race).map((w) => w.n);
  return `Weekly distance over ${p.weeks.length} weeks: ${p.start_km} km in week 1, up to ${p.peak_km} km in week ${p.peak_week}. You run ${p.now_km} km a week now.`
    + (races.length ? ` Race ${races.length === 1 ? 'week' : 'weeks'} ${races.join(' and ')}.` : '');
}

const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
/** "Base 5 weeks · Build 5 · Taper 2". */
export const phaseLine = (p: Preview): string => p.phases.map((x, i) => `${sentence(x.label)} ${x.weeks}${i ? '' : x.weeks === 1 ? ' week' : ' weeks'}`).join(' · ');

/** What the plan takes off, and what stays. */
export function replaceLine(r: { count: number; from: string }, a: Answers): string {
  return `Replaces the ${r.count} ${r.count === 1 ? 'session' : 'sessions'} of your current plan from ${r.from}. ${a.start ? 'Everything before then stays.' : 'Weeks you’ve already run stay.'}`;
}

/** Runs from somewhere else on the plan's days, or a sign of another app's plan. `ask`: both would go on, so the runner says which. */
export function elsewhereWords(p: PlanAnswer, calendar: string): { text: string; ask: boolean } | null {
  const { elsewhere: e, waits: w, other_plan: o } = p;
  if (e) {
    const n = e.count === 1 ? '1 of this plan’s run days already has a run' : `${e.count} of this plan’s run days already have a run`;
    return { ask: true, text: `${n} from somewhere else on ${calendar} (first ${e.first}), maybe another app’s plan. Both would go to your watch.` };
  }
  if (w) {
    return { ask: false, text: `You’ve ${w.count === 1 ? 'a run' : `${w.count} runs`} already on ${calendar} until ${w.until}, maybe another app’s plan, so this one starts after them, on ${w.starts} and nothing doubles up. To start sooner, take them off there first.` };
  }
  if (o) {
    return { ask: false, text: `Your run “${o.name}” on ${o.on} looks like it’s from ${o.app ? `your ${o.app}` : 'another'} plan. If you’re still following it, pause it there before sending this one, or both plans will be on your watch.` };
  }
  return null;
}

/** How long is left, from how fast the sessions have gone on so far. */
export type SendClock = { at: number; from: number; last: number; moved: number };
export const startClock = (sent: number, now: number): SendClock => ({ at: now, from: sent, last: sent, moved: now });
export const tickClock = (c: SendClock, sent: number, now: number): SendClock => (sent > c.last ? { ...c, last: sent, moved: now } : c);
export function timeLeft(j: SendJob, c: SendClock, now: number): string {
  const sent = j.sent ?? 0, total = j.total ?? 0;
  if (now - c.moved > 20000) return 'Taking longer than usual';
  const done = sent - c.from;
  if (done < 3) return total > 60 ? 'About a minute or two' : 'About a minute';
  const secs = ((now - c.at) / done) * (total - sent) / 1000;
  if (secs < 10) return 'Nearly there';
  if (secs < 50) return `About ${Math.ceil(secs / 10) * 10} seconds left`;
  const mins = Math.round(secs / 60);
  return mins <= 1 ? 'About a minute left' : `About ${mins} minutes left`;
}

/** Where a finished send goes next: Today when the first run is within the week, else Plan on the plan's first week. */
export function landing(j: SendJob, today: string): { to: 'today' } | { to: 'plan'; week: string | null } {
  const first = j.first_date;
  if (!first) return { to: 'plan', week: null };
  if (!j.replaced && daysBetween(today, first) <= 7) return { to: 'today' };
  return { to: 'plan', week: addDays(first, -weekday(first)) };
}

/** "MAR 14" on a race's row. */
export function dateMark(iso: string): { month: string; day: string } {
  const [day, month] = shortDate(iso).split(' ');
  return { month: month.toUpperCase(), day };
}
/** "Mar 2027", from "2027-03". */
export function monthWords(month: string): string {
  return `${shortDate(`${month}-01`).split(' ')[1]} ${parseDate(`${month}-01`).y}`;
}
export { DAYS };

// -- kept on the phone ----------------------------------------------------------------------

/** The answers so far, so leaving part way loses nothing. */
export type Draft = { starts: string; replace: boolean; answers: Answers; at: number };
export const DRAFT_KEY = 'build:draft';
export const ADULT_KEY = 'build:adult';
const DRAFT_MS = 14 * 86400000;

/** A draft still worth picking up: past step 1, two weeks old at most, and for the same start and the same kind of build. */
export function usableDraft(d: Draft | null, i: Inputs, replace: boolean, now: number): Answers | null {
  return d && d.answers?.reached >= 2 && now - d.at < DRAFT_MS && d.starts === i.starts && d.replace === replace ? d.answers : null;
}
