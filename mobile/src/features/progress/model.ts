// Progress, worked out in one pure function from what the app already has (the plan payload, its
// plan object, the runs list) plus the optional `progress` extras a server may send with the plan.
// Every number shown is one of those numbers or computed from them here; the words around them are
// the app's. A section whose data is absent is left out (or says "Not enough data yet"); nothing is
// ever made up. The extras are typed and optional: the server sends the ones the runner's data supports
// (garmin_mcp/progress_screen.py), sample data sends synthetic ones (progress.fixture.json).
// The web app runs this same file, bundled by scripts/progress-web.js (garmin_mcp/app/progress-core.js):
// run that after a change here. No React and no Expo in it or in what it imports.
import { addDays, dayDate, finishTime, mmss, parseDate, shortDate } from '../../domain/format';
import { distance, isMiles, paceSeconds, paceUnit, unitWord } from '../../domain/units';
import { daysBetween, mondayOf } from '../../data/today';
import { stripSegments, type StripSegment } from '../plan/blockModel';
import { trimWeek, type LoadWeek, type PlanVM } from '../plan/model';
import { phaseOfWeek, planModel, planSourceOf, weekLabel, type PlanModel } from '../plan/planModel';
import { distanceWords, predictedText, raceKmOf, targetText } from '../plan/summary';

export { distanceWords, raceKmOf };
import { avgRun, easyHard, longShare, MIN_RUNS, type AvgRunVM, type EffortRun, type TileTone } from './tiles';
import { deeperOf, weekAgainst, type Deeper, type WeekVM } from './deeper';
import { hasDate, lastMondays, weeklyDoneKm, withDates, type DatedRun } from './volume';

// -- the extras (all optional; what a server would send as `progress` on GET /plan) --------------------------------

export type Signal = {
  /** good: it supports the estimate (a check); warn: it holds it back (a "!"). */
  tone: 'good' | 'warn';
  title: string;
  /** One line under the title ("Half marathon 1:31:40 on 18 Oct → 3:12"). */
  line: string;
  /** The longer line shown when the card is open; the short one stays otherwise. */
  detail?: string | null;
};

export type RaceEstimate = {
  seconds: number;
  lowSeconds: number;
  highSeconds: number;
  /** Garmin's own race prediction, in seconds, and what it is based on (a server sentence), when known. */
  garminSeconds?: number | null;
  garminNote?: string | null;
  signals: Signal[];
  /** What would sharpen it ("Racing the 10 km on Saturday will update this."). */
  sharpen?: string | null;
  /** How it is worked out, the card's footnote when open. */
  footnote?: string | null;
};

export type BestSession = { paceSeconds: number; title: string; date: string };
export type Recap = { month: string; text: string };
export type PacePoint = { date: string; paceSeconds: number };
export type RepPoint = { date: string; paceSeconds: number; hr: number };
export type EasyFitness = { hr: number; points: PacePoint[]; /** Share of easy-day time in the easy zone this week, 0 to 100. */ easyShare?: number | null };
export type QualityKind = { key: string; label: string; points: RepPoint[] };
/** start: the week's Monday, which a server's rows carry and the sample's don't. race: the week's race, run or still to come. */
export type LongWeek = { n: number; start?: string | null; km: number | null; plannedKm: number | null; race?: { title: string | null; km: number | null } | null };
export type DriftRow = { date: string; km: number; bpm: number };
/** byDate: these are the last weeks by date, not the plan's weeks (no plan running, or one that has only begun). */
export type LongFitness = { weeks: LongWeek[]; byDate?: boolean; peak?: { low: number; high: number; from: number; to: number } | null; drift?: DriftRow[] | null };
export type Fitness = { easy?: EasyFitness | null; quality?: { kinds: QualityKind[] } | null; long?: LongFitness | null };
/** when: what is said in place of the day ("Week of 7 Dec", "7 Dec, a race"). */
export type RecordRow = { title: string; date: string; value: string; when?: string | null };
/** A section still to fill: how far along it is. why: it waits on something other than more runs. month, from: the recap's
 *  month and the day it arrives. */
export type Coming = { key: string; have: number; need: number; why?: string | null; month?: string | null; from?: string | null };
export type Backfill = { weeks: number; source: string };

export type ProgressExtras = {
  raceEstimate?: RaceEstimate | null;
  bestSession?: BestSession | null;
  recap?: Recap | null;
  fitness?: Fitness | null;
  records?: RecordRow[] | null;
  backfill?: Backfill | null;
  coming?: Coming[] | null;
  /** Runs whose laps are being read from the watch's service right now: worth asking again in a few seconds. */
  reading?: number | null;
};

/** The plan payload with the extras a server may add (additive; absent today). */
export type PlanWithProgress = PlanVM & { progress?: ProgressExtras | null; longRun?: PlanLongRun | null };

/** The plan's longest long run (the plan payload's longRun, additive Dec 22): its km, plan week and day. */
export type PlanLongRun = { km: number; week: number; date: string };

// -- the view model -------------------------------------------------------------------------------------------------

/** One snapshot tile. value, of and unit are in km; where one is a distance or a pace, the figure it comes from rides
 *  along (km, ofKm, paceKm: km, or seconds per km) so the view can draw it in the runner's unit. */
export type Tile = { key: string; label: string; value: string; unit?: string; of?: string; sub: string | null; spoken: string;
  km?: number; ofKm?: number; paceKm?: number;
  /** The macro tiles (tiles.ts): the value's tone, a closing line, the change on the 4 weeks before, and a small picture. */
  tone?: TileTone; note?: { text: string; tone: TileTone } | null; diff?: AvgRunVM['diff']; viz?: TileViz | null;
  /** The run the tile is about: tapping the tile opens its page. */
  runId?: string };

/** A tile's picture: a pace-per-heartbeat line, the easy / steady / hard bar, or a bar a week (the long run's share,
 *  hard sessions). A week's bar: its height (0 to 1) and what it is. */
export type TileViz =
  | { kind: 'spark'; points: number[]; tone: TileTone }
  | { kind: 'split'; easy: number; mid: number; hard: number }
  | { kind: 'goal'; done: number }
  | { kind: 'bars'; bars: TileBar[] };
/** week: what the tile says while this bar is tapped, in place of its own figure and the line under it. */
export type TileBar = { h: number; is: 'long' | 'over' | 'race' | 'hard' | 'none'; start: string; week: { value: string; unit?: string; sub: string } };
export const TILE_HINT = { all: 'Tap for each week', one: 'Tap again to clear' };

export type EstimateVM = {
  kind: 'estimate';
  headline: string;
  value: string;
  range: string;
  forLine: string;
  status: { tone: 'good' | 'warn' | 'muted'; word: string };
  bar: { low: number; high: number; now: number; goal: number | null };
  gap: string;
  garmin: string | null;
  signals: Signal[];
  sharpen: string | null;
  footnote: string | null;
};

/**
 * Until Daash's own race model exists (the owner defines it; see OPEN_QUESTIONS 28): Garmin's prediction, labelled "Garmin's
 * estimate", with the server's reason when it is out of date ("no race since Sep"), and no range and no signals.
 */
export type GarminEstimateVM = {
  kind: 'garmin'; value: string; target: string | null; note: string | null;
  /** The goal race's distance in words ("Marathon", "Half marathon", "10 km"), so the times say which race they are for; null when not known. */
  distance: string | null;
};

export type VolumeWeek = {
  start: string; done: number; planned: number | null; current: boolean; up: boolean;
  /** Per cent against the km run the week before (this week: its plan's); null for the first week or after a week with none. */
  change: number | null;
  /** 80% of the week's planned km (the consistency target, drawn as a dashed mark); null for a week with no plan. */
  target: number | null;
};
export type VolumeVM = {
  headline: string;
  weeks: VolumeWeek[];
  average: number;
  /** How many finished weeks the average covers (0: only this week has runs). */
  span: number;
  /** One sentence on the shape of the last weeks: a run of rises, a cutback, a steady stretch. */
  insight: string | null;
  /** The base: the average km run over the last (up to) 4 finished weeks; null before a week has finished. */
  base: { km: number; weeks: number } | null;
  /** A 10% build on the base (the band's top). */
  build: number | null;
  /** This week's plan against the base; null without a plan this week. tone 'big': over RAMP on both the base and last week. */
  thisWeek: { planned: number; pct: number; tone: 'light' | 'steady' | 'over' | 'big' | 'return' } | null;
  /** The card's one sentence: this week's plan against the base (or, without a plan, the insight). */
  line: { text: string; warn: boolean } | null;
  /** The last (up to) 6 finished weeks that had a plan, oldest first: true where the runner reached 80% of it. */
  hits: { marks: boolean[]; hit: number } | null;
  /** The load warning and its "Trim week N" (from the plan's trends), when the runner changed a week over its band. */
  warning: string | null;
  trim: string | null;
  /** "6 of 8 finished weeks reached 80% of their planned km." Null with no finished week that had a plan. */
  consistency: string | null;
};

/** The plan's phases as a strip (Block's, with initials where a name does not fit) and where this week sits in it. */
export type PlanStripVM = {
  weeks: number;
  current: number;
  segments: StripSegment[];
  /** "Week 5 of 25 · Base". */
  title: string;
  /** "Endurance starts Mon 4 Jan." when the next phase is known; null otherwise. */
  next: string | null;
  spoken: string;
  /** Each week's planned km, with its longest planned run or its race where known. Null when the plan doesn't say its km. */
  bars: PlanBar[] | null;
};
export type PlanBar = { n: number; start: string; km: number | null; long: { km: number; race: boolean } | null };

export type LoadVM = { weeks: LoadWeek[]; headline: string; spoken: string };

/** One line of "Still to come": what it will show, and how close it is (dots and their words; null when it only takes time). */
export type ComingVM = { key: string; title: string; text: string; dots: { have: number; need: number; words: string } | null };

export type ProgressVM = {
  label: string | null;
  sync: string | null;
  /** The plan hasn't begun and the history was imported: the headlines speak of the weeks imported. */
  first: boolean;
  /** What the server couldn't read this time, in a sentence; null when it read everything. */
  problem: string | null;
  raceLabel: string;
  estimate: EstimateVM | GarminEstimateVM | null;
  tiles: Tile[];
  recap: Recap | null;
  fitness: Fitness | null;
  volume: VolumeVM | null;
  /** The plan's phase strip; null with no plan or a plan with no weeks. */
  plan: PlanStripVM | null;
  /** Weekly training load against each week's band (the plan payload's trends.load); null when no week has a band. */
  load: LoadVM | null;
  records: RecordRow[];
  /** The sections there isn't enough for yet. Empty when everything shows, or when the server doesn't say. */
  coming: ComingVM[];
  /** This week's distance, runs and time beside last week's; null with no run in either. */
  week: WeekVM | null;
  /** What Daash Pro adds, whole or (Free) as titles with one line each; null for someone it has nothing to do with. */
  deeper: Deeper | null;
  empty: boolean;
};

export const EMPTY_WORDS = 'Progress appears after your first synced runs.';
/** One read failed on the server: said, so what is missing isn't taken for what the runner hasn't done. */
export const PROBLEMS = {
  runs: 'Your runs couldn’t be read just now, so some of this is missing. Try again in a moment.',
  plan: 'Your plan couldn’t be read just now, so what depends on it is missing. Try again in a moment.',
};
export const NOT_ENOUGH = 'Not enough data yet';

const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const monthOf = (iso: string): string => MONTHS_LONG[parseDate(iso).m - 1];
export const km1 = (n: number): string => (Math.round(n * 10) / 10).toFixed(Number.isInteger(Math.round(n * 10) / 10) ? 0 : 1);
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const pct = (n: number): string => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(Math.round(n))}%`;
/** A pace a runner reads: "3:41 /km". */
export const paceText = (s: number): string => `${mmss(s)} /km`;

/** The race in short: its name and day ("London Marathon 25 Apr"). */
function raceWords(m: PlanModel | null, name: string | null): string | null {
  if (!name) return null;
  return m?.raceDate ? `${name} ${shortDate(m.raceDate)}` : name;
}

export function buildProgress(i: { plan: PlanWithProgress | null; runs: readonly DatedRun[]; today: string; missing?: readonly string[] | null; deeper?: unknown }): ProgressVM {
  const { plan, today } = i;
  // A run with no ISO date from the server has its day read from its printed "when" (an older server), never guessed.
  const runs = withDates(i.runs, today);
  const summary = plan?.plan ?? null;
  const extras = plan?.progress ?? null;
  const m = summary ? planModel(summary, today) : null;
  const race = raceWords(m, summary?.name ?? null);
  const before = m?.state === 'before';
  const startDay = m?.start ? dayDate(m.start) : null;

  const label = m && m.state === 'during' && m.currentWeek > 0
    ? [`Week ${m.currentWeek} of ${m.weeks}`, race].filter(Boolean).join(' · ')
    : before && startDay ? [`Plan starts ${startDay}`, race].filter(Boolean).join(' · ') : null;
  const sync = extras?.backfill ? `Imported ${plural(extras.backfill.weeks, 'week')} of runs from ${extras.backfill.source}.` : null;
  const raceLabel = ['Race estimate', summary?.name && m?.raceDate ? `${summary.name}, ${shortDate(m.raceDate)}` : summary?.name ?? null].filter(Boolean).join(' · ');

  const vm: ProgressVM = {
    label, sync, first: before && !!extras?.backfill, raceLabel,
    problem: i.missing?.includes('runs') ? PROBLEMS.runs : i.missing?.includes('plan') ? PROBLEMS.plan : null,
    estimate: estimateOf(plan, m, extras, before),
    tiles: tilesOf(m, runs, today, extras, plan?.longRun ?? null),
    recap: extras?.recap ?? null,
    fitness: fitnessOf(extras?.fitness, ranThisWeek(runs, today)),
    volume: volumeOf(plan, m, runs, today, before),
    plan: m ? stripOf(m, extras?.fitness?.long) : null,
    load: loadOf(plan),
    records: extras?.records ?? [],
    coming: comingOf(extras?.coming, runs, today),
    week: weekAgainst(runs, today),
    deeper: deeperOf(i.deeper as Parameters<typeof deeperOf>[0]),
    empty: false,
  };
  vm.empty = !vm.problem && !vm.estimate && !vm.tiles.length && !vm.fitness && !vm.volume && !vm.load && !vm.records.length;
  return vm;
}

/** How long to wait before asking again while the server is still reading runs, in ms, by how often it has been asked. Then it
 *  is left for the next visit. */
const ASK_AGAIN = [5000, 8000, 15000, 30000];
export function askAgainIn(plan: PlanWithProgress | null | undefined, asked: number): number | null {
  return (plan?.progress?.reading ?? 0) > 0 ? ASK_AGAIN[asked] ?? null : null;
}

/** progress_seen's yes or no for each section: which were on the screen, and nothing of what they said. */
export function sectionsSeen(vm: ProgressVM, also: { confidence: boolean; strength: boolean }): Record<string, boolean> {
  return {
    has_confidence: also.confidence, has_estimate: !also.confidence && !!vm.estimate, has_plan: !!vm.plan, has_tiles: vm.tiles.length > 0,
    has_recap: !!vm.recap, has_volume: !!vm.volume, has_fitness: !!vm.fitness, has_strength: also.strength, has_training: !!vm.load,
    has_records: vm.records.length > 0, has_coming: vm.coming.length > 0,
  };
}

// -- still to come --------------------------------------------------------------------------------------------------

export const COMING_TITLE = 'Still to come';
export const COMING_NOTE = 'These appear once there’s enough to go on.';

const COMING: Record<string, (c: Coming) => Pick<ComingVM, 'title' | 'text'> & { of: string | null }> = {
  easy: (c) => (c.why === 'heart_rate'
    ? { title: 'Easy pace', text: 'Whether your easy runs are getting quicker at the same heart rate. Needs runs recorded with heart rate.', of: null }
    : { title: 'Easy pace', text: 'Whether your easy runs are getting quicker at the same heart rate. Counts easy runs of 3 km or more.', of: 'weeks' }),
  long: () => ({ title: 'Long runs', text: 'Your longest run, week by week.', of: 'weeks' }),
  quality: (c) => (c.why === 'reading'
    ? { title: 'Quality', text: 'Your pace and heart rate in the reps. Reading your recent sessions now, this can take a minute.', of: null }
    : { title: 'Quality', text: 'Your pace and heart rate in the reps, from tempo and interval sessions.', of: 'sessions of one kind' }),
  recap: (c) => ({ title: 'Month recap', text: `${c.month} in a sentence, from ${shortDate(c.from!)}.`, of: c.have < c.need ? `runs in ${c.month}` : null }),
};

/** What the server says is still to fill, in words; and the averages (tiles.ts), which wait for runs in finished weeks. */
function comingOf(rows: readonly Coming[] | null | undefined, runs: readonly DatedRun[], today: string): ComingVM[] {
  if (!Array.isArray(rows)) return [];
  const out: ComingVM[] = [];
  const line = (key: string, title: string, text: string, have: number, need: number, of: string | null) =>
    out.push({ key, title, text, dots: of ? { have: Math.min(have, need), need, words: `${Math.min(have, need)} of ${need} ${of}` } : null });
  if (!avgRun(runs, today)) {
    // The four weeks the averages will read from next Monday on, this one finished.
    const monday = mondayOf(today), from = addDays(monday, -21);
    const have = runs.filter((r) => hasDate(r) && r.date >= from && r.date <= today).length;
    const text = 'Your average run, hard sessions and the long run’s share of the week.';
    if (have < MIN_RUNS) line('averages', 'Averages', text, have, MIN_RUNS, 'runs');
    else line('averages', 'Averages', `${text} From Monday, when this week is finished.`, have, MIN_RUNS, null);
  }
  for (const c of rows) {
    if (!COMING[c.key] || (c.key === 'recap' && !(c.month && c.from))) continue;
    const { title, text, of } = COMING[c.key](c);
    line(c.key, title, text, c.have, c.need, of);
  }
  return out;
}

export const comingSpoken = (c: ComingVM): string => `${c.title}. ${c.text}${c.dots ? ` ${c.dots.words} so far.` : ''}`;

// -- race estimate --------------------------------------------------------------------------------------------------

function estimateOf(plan: PlanWithProgress | null, m: PlanModel | null, extras: ProgressExtras | null, before: boolean): EstimateVM | GarminEstimateVM | null {
  const summary = plan?.plan ?? null;
  const e = extras?.raceEstimate;
  const goal = summary?.targetSeconds ?? null;
  if (e && e.lowSeconds <= e.seconds && e.seconds <= e.highSeconds) {
    const value = finishTime(e.seconds);
    const goalText = goal != null ? finishTime(goal) : null;
    const minutes = goal != null ? Math.round(Math.abs(e.seconds - goal) / 60) : null;
    const inside = goal != null && goal >= e.lowSeconds && goal <= e.highSeconds;
    let headline: string;
    let status: EstimateVM['status'];
    if (before && extras?.backfill) {
      headline = `Your first estimate is ${value}, from ${plural(extras.backfill.weeks, 'week')} of runs imported from ${extras.backfill.source}.`;
      status = { tone: 'muted', word: 'First estimate, from imported runs' };
    } else if (goal == null || minutes == null) {
      headline = `Your estimate is ${value}.`;
      status = { tone: 'muted', word: 'No goal time set' };
    } else if (e.seconds <= goal) {
      headline = minutes === 0 ? `On track: your estimate is your ${goalText} goal.` : `On track: your estimate is ${plural(minutes, 'minute')} inside your ${goalText} goal.`;
      status = { tone: 'good', word: `Goal ${goalText} is ${inside ? 'inside' : 'slower than'} the range` };
    } else if (inside) {
      headline = `On track: your estimate is ${plural(minutes, 'minute')} off your ${goalText} goal, and inside its range.`;
      status = { tone: 'good', word: `Goal ${goalText} is inside the range` };
    } else {
      headline = `Your estimate is ${plural(minutes, 'minute')} off your ${goalText} goal, outside its range.`;
      status = { tone: 'warn', word: `Goal ${goalText} is quicker than the range` };
    }
    const weeksLeft = m?.raceWeek != null ? (before ? m.raceWeek - 1 : m.raceWeek - m.currentWeek) : null;
    const gapWords = goal != null && minutes != null
      ? (e.seconds > goal ? `${minutes} min to your ${goalText} goal` : `${minutes} min inside your ${goalText} goal`) : null;
    const weeksWords = weeksLeft != null && weeksLeft >= 0 ? `${plural(weeksLeft, 'week')} ${before ? 'from plan start' : 'to go'}` : null;
    const gap = [[gapWords, weeksWords].filter(Boolean).join(' · '), 'Shaded: the likely range.'].filter(Boolean).join('. ');
    const garmin = e.garminSeconds != null ? `Garmin says ${finishTime(e.garminSeconds)}${e.garminNote ? `, ${e.garminNote}` : ''}.` : null;
    return {
      kind: 'estimate', headline, value,
      range: `(${finishTime(e.lowSeconds)}–${finishTime(e.highSeconds)})`,
      forLine: summary?.name ? `for ${summary.name}${m?.raceDate ? `, ${shortDate(m.raceDate)}` : ''}` : '',
      status, bar: { low: e.lowSeconds, high: e.highSeconds, now: e.seconds, goal },
      gap, garmin, signals: e.signals ?? [], sharpen: e.sharpen ?? null, footnote: e.footnote ?? null,
    };
  }
  // No estimate from Daash's model (today's server sends none): Garmin's own prediction, when the app has it. That is the
  // typed optional `garminPrediction`, or a Garmin-led plan's predicted time (the server reads it from Garmin's race
  // predictor). A plan Daash made predicts from the runner's own race, which is not Garmin's: then nothing is shown.
  if (!summary) return null;
  const km = raceKmOf(summary);
  // A time that cannot be a finish time for the goal race's distance (a half's time for a marathon, from an older server
  // that read the wrong race) is left out rather than shown under the marathon's name.
  const fits = (secs: number | null) => secs == null || km == null || plausibleFinish(secs, km);
  const predictedSecs = summary.garminPrediction ? secondsOf(summary.garminPrediction) : summary.predictedSeconds;
  const garmin = summary.garminPrediction ?? (planSourceOf(summary) === 'garmin' ? predictedText(summary) : null);
  if (!garmin || !fits(predictedSecs)) return null;
  const target = fits(summary.targetSeconds) ? targetText(summary) : null;
  return { kind: 'garmin', value: garmin, target, note: summary.garminNote?.trim() || null, distance: km != null ? distanceWords(km) : null };
}

// -- the goal race's distance ---------------------------------------------------------------------------------------

/** Quicker than 2:50 /km for the whole race is not a finish time (faster than any world record): it is another race's time. */
export const plausibleFinish = (seconds: number, km: number): boolean => seconds / km >= 170;

/** "3:21" or "3:21:10" (hours first for these race times), "42:30" under an hour, as seconds; null when it does not read. */
function secondsOf(t: string): number | null {
  const p = t.trim().split(':').map(Number);
  if (p.some((x) => !Number.isFinite(x))) return null;
  if (p.length === 3) return p[0] * 3600 + p[1] * 60 + p[2];
  if (p.length === 2) return p[0] < 10 ? p[0] * 3600 + p[1] * 60 : p[0] * 60 + p[1];
  return null;
}

// -- the plan strip and the training load ---------------------------------------------------------------------------

/** The plan's weeks with their km, when enough of them are known to draw. */
function planBars(m: PlanModel, long: LongFitness | null | undefined): PlanBar[] | null {
  const longest = new Map((long?.byDate ? [] : long?.weeks ?? []).filter((w) => w.start).map((w) => [w.start as string, w]));
  const bars = m.weekList.filter((w) => w.start).map((w) => {
    const of = longest.get(w.start);
    const race = of?.plannedKm == null && of?.race?.km != null;
    const km = race ? of!.race!.km : of?.plannedKm;
    return { n: w.n, start: w.start, km: w.km != null && w.km > 0 ? w.km : null, long: km != null ? { km, race } : null };
  });
  return bars.filter((b) => b.km != null).length >= 2 ? bars : null;
}

export const planAxis = (): string => `Planned ${shortUnit()} each week`;
/** The tapped week's readout: "Week 18, 1 Mar · 84 km, longest 32 km", "Week 20, 15 Mar · 74 km, race 21.1 km". */
export function planWeekText(b: PlanBar): string {
  const u = (n: number) => `${km1(distance(n))} ${shortUnit()}`;
  return `Week ${b.n}, ${shortDate(b.start)} · ${b.km == null ? 'nothing planned yet' : u(b.km)}${b.km != null && b.long ? `, ${b.long.race ? 'race' : 'longest'} ${u(b.long.km)}` : ''}`;
}
/** The week the link under the strip opens: the tapped one, else this week, else the plan's first. */
export function planLink(p: PlanStripVM, picked: string | null): { start: string; label: string } | null {
  const bars = p.bars ?? [], on = bars.find((b) => b.start === picked), now = bars.find((b) => b.n === p.current);
  const b = on ?? now ?? bars[0];
  return b ? { start: b.start, label: on || !now ? `See week ${b.n} in Plan` : 'See this week in Plan' } : null;
}

function stripOf(m: PlanModel, long?: LongFitness | null): PlanStripVM | null {
  const segments = stripSegments(m);
  if (!segments.length || m.weeks < 1) return null;
  const now = m.currentWeek > 0 ? phaseOfWeek(m, m.currentWeek) : null;
  const after = now ? m.phases.find((p) => p.from === now.to + 1) ?? null : m.state === 'before' ? m.phases[0] ?? null : null;
  const title = m.currentWeek > 0 ? weekLabel(m, m.currentWeek) : m.state === 'before' && m.start ? `Plan starts ${dayDate(m.start)}` : 'Plan finished';
  const next = after && after.starts ? `${after.name} starts ${dayDate(after.starts)}.` : null;
  const spoken = [`${title.replace(/ · /g, ', ')}.`, `Phases: ${segments.map((s) => `${s.spokenName} ${s.from === s.to ? `week ${s.from}` : `weeks ${s.from} to ${s.to}`}`).join(', ')}.`, next].filter(Boolean).join(' ');
  const bars = planBars(m, long);
  const kms = bars ? ` Planned each week: ${bars.filter((b) => b.km != null).map((b) => `week ${b.n} ${km1(b.km!)} km`).join(', ')}.` : '';
  return { weeks: m.weeks, current: m.currentWeek, segments, title, next, spoken: spoken + kms, bars };
}

function loadOf(plan: PlanWithProgress | null): LoadVM | null {
  const weeks = (plan?.trends?.load?.weeks ?? []).filter((w) => w && typeof w.load === 'number');
  if (!weeks.some((w) => w.low != null && w.high != null)) return null;
  const done = weeks.filter((w) => w.state === 'done' && w.low != null && w.high != null);
  const inside = done.filter((w) => w.load >= (w.low as number) && w.load <= (w.high as number)).length;
  const over = done.filter((w) => w.load > (w.high as number)).length;
  const headline = done.length
    ? `${inside === done.length ? (done.length === 1 ? 'Last week' : `All ${done.length} finished weeks`) : `${inside} of ${plural(done.length, 'finished week')}`} sat inside ${done.length === 1 ? 'its' : 'their'} load band${over ? `, ${over} above it` : ''}.`
    : 'Your weekly load against each week’s band, from what is planned.';
  const spoken = `Weekly training load: ${weeks.map((w) => `${shortDate(w.starts)} ${Math.round(w.load)}${w.low != null && w.high != null ? `, band ${Math.round(w.low)} to ${Math.round(w.high)}` : ''}${w.state === 'planned' ? ' planned' : w.state === 'current' ? ' this week' : ''}`).join('; ')}.`;
  return { weeks, headline, spoken };
}

/** The tapped week's readout: "Week 3, 7 Dec · load 333, in band 300 to 366", "Week 5, 21 Dec · plan 337, over band 290 to 330". */
export function loadWeekText(w: LoadWeek): string {
  const when = w.state === 'current' ? 'This week' : w.number ? `Week ${w.number}, ${shortDate(w.starts)}` : `Week of ${shortDate(w.starts)}`;
  const n = Math.round(w.load), band = w.low != null && w.high != null ? { low: Math.round(w.low), high: Math.round(w.high) } : null;
  // Judged on the exact figures, as the headline is.
  const at = band ? `, ${w.load > w.high! ? 'over' : w.load < w.low! ? 'under' : 'in'} band ${band.low} to ${band.high}` : '';
  return `${when} · ${w.state === 'planned' ? 'plan' : 'load'} ${n}${at}`;
}

/** The race estimate in words for a screen reader's reading of the goal bar. */
export function goalBarSpoken(e: EstimateVM): string {
  const b = e.bar;
  return `Estimate ${finishTime(b.now)}, likely range ${finishTime(b.low)} to ${finishTime(b.high)}`
    + (b.goal != null ? `, goal ${finishTime(b.goal)}.` : '.');
}

// -- snapshot -------------------------------------------------------------------------------------------------------

function tilesOf(m: PlanModel | null, runs: readonly DatedRun[], today: string, extras: ProgressExtras | null,
  longRun: PlanLongRun | null): Tile[] {
  const tiles: Tile[] = [];
  // Dec 22: the macro tiles replace This week and Sessions (Plan shows the week). Each is left out without the data it needs.
  tiles.push(...macroTiles(runs as readonly EffortRun[], today));
  const dated = runs.filter(hasDate);
  // Longest run: inside the block when the runs carry dates and the block has begun, else the list's 12 weeks. A race is
  // never the longest run (Dec 22: a half marathon stood in for a marathon block's long runs). Tapping it opens the run;
  // with a plan, a bar to the plan's longest long run (the plan payload's longRun, additive).
  const runsOnly = runs.filter((r) => (r as EffortRun).type !== 'race');
  const inBlock = m?.state === 'during' && m.start && dated.length === runs.length ? runsOnly.filter((r) => hasDate(r) && r.date >= m.start!) : null;
  const pool = inBlock && inBlock.length ? inBlock : runsOnly;
  if (pool.length) {
    const longest = pool.reduce((a, r) => (r.totalKm > a.totalKm ? r : a)) as EffortRun;
    const when = hasDate(longest) ? shortDate(longest.date) : null;
    const label = inBlock && inBlock.length ? 'Longest run this block' : 'Longest run';
    // The run's time and pace beside its day (pace in km: Text shows it per mile for a runner in miles).
    const secs = longest.seconds && longest.seconds > 0 ? longest.seconds : null;
    const time = secs ? mmss(secs) : longest.duration || null;
    const pace = secs && longest.totalKm > 0 ? `${mmss(secs / longest.totalKm)}\u00a0/km` : null;
    const sub = [inBlock && inBlock.length ? null : 'last 12 weeks', when, time, pace].filter(Boolean).join(' · ') || null;
    const goal = longRun && longRun.km > 0 ? longRun : null;
    const note = !goal ? null : longest.totalKm >= goal.km ? 'As long as your plan’s longest run'
      : `Plan builds to ${km1(goal.km)} km in week ${goal.week}`;
    tiles.push({ key: 'longest', label, value: km1(longest.totalKm), unit: 'km', km: longest.totalKm, sub,
      runId: longest.id,
      note: note ? { text: note, tone: 'text' } : null,
      viz: goal ? { kind: 'goal', done: Math.min(1, longest.totalKm / goal.km) } : null,
      spoken: `${label}, ${km1(longest.totalKm)} kilometres${when ? `, ${when}` : ''}${time ? `, ${time}` : ''}${note ? `. ${note}` : ''}` });
  }
  const best = extras?.bestSession;
  if (best) {
    const sub = `${best.title} · ${shortDate(best.date)}`;
    tiles.push({ key: 'best', label: 'Best session this month', value: mmss(best.paceSeconds), unit: '/km', paceKm: best.paceSeconds, sub,
      spoken: `Best session this month, ${mmss(best.paceSeconds)} per kilometre, ${sub.replace(' · ', ', ')}` });
  }
  return tiles;
}

function macroTiles(runs: readonly EffortRun[], today: string): Tile[] {
  const out: Tile[] = [];
  const avg = avgRun(runs, today);
  if (avg) {
    const sub = `${avg.hr != null ? `at ${avg.hr} bpm` : 'no heart rate'} · last 4 weeks`;
    out.push({ key: 'average', label: 'Your average run', value: mmss(avg.paceKm), unit: '/km', paceKm: avg.paceKm, sub,
      diff: avg.diff, tone: 'text', note: avg.note ? { text: avg.note, tone: avg.tone } : null,
      viz: avg.trend.length ? { kind: 'spark', points: avg.trend, tone: avg.tone } : null,
      spoken: `Your average run, ${mmss(avg.paceKm)} per kilometre, ${sub.replace(' · ', ', ')}${avg.note ? `. ${avg.note}` : ''}` });
  }
  const split = easyHard(runs, today);
  if (split?.kind === 'zones') {
    out.push({ key: 'split', label: 'Easy / hard', value: String(split.easy), of: `/ ${100 - split.easy}`, sub: '% of running time, last 4 weeks',
      tone: split.tone, note: { text: split.note, tone: 'text' }, viz: { kind: 'split', easy: split.easy, mid: split.mid, hard: split.hard },
      spoken: `Easy and hard, ${split.easy}% easy and ${100 - split.easy}% harder, of running time over the last 4 weeks. ${split.note}` });
  } else if (split) {
    const most = Math.max(1, ...split.weeks);
    out.push({ key: 'split', label: 'Hard sessions', value: String(split.perWeek), unit: 'a week', sub: 'last 4 weeks, by session type',
      note: { text: split.note, tone: 'text' }, viz: { kind: 'bars', bars: split.weeks.map((n, i) => ({ h: n / most, is: n ? 'hard' : 'none', start: split.starts[i],
        week: { value: String(n), sub: `${n === 1 ? 'hard session' : 'hard sessions'}, week of ${shortDate(split.starts[i])}` } })) },
      spoken: `Hard sessions, ${split.perWeek} a week over the last 4 weeks: ${split.weeks.map((n, i) => `${n} in the week of ${shortDate(split.starts[i])}`).join(', ')}. ${split.note}` });
  }
  const share = longShare(runs, today);
  if (share) {
    const top = Math.max(share.limit / 100, ...share.weeks.map((w) => w.share ?? 0));
    out.push({ key: 'share', label: 'Long run share', value: String(share.pct), unit: '%', sub: 'of the week, last 4 weeks', tone: share.tone,
      note: { text: share.note, tone: 'text' },
      viz: { kind: 'bars', bars: share.weeks.map((w) => ({ h: (w.share ?? 0) / top,
        is: w.share == null ? 'none' : w.race ? 'race' : w.share * 100 > share.limit ? 'over' : 'long', start: w.start,
        week: { value: String(Math.round((w.share ?? 0) * 100)), unit: '%', sub: w.share == null ? `no runs, week of ${shortDate(w.start)}`
          : `${km1(w.longKm)} km of ${km1(w.km)} km, ${w.race ? 'race week' : 'week'} of ${shortDate(w.start)}` } })) },
      spoken: `Long run share, ${share.pct}% of the week over the last 4 weeks: ${share.weeks.map((w) => `${w.share == null ? 'no runs' : `${Math.round(w.share * 100)}%`} in the week of ${shortDate(w.start)}`).join(', ')}. ${share.note}` });
  }
  return out;
}

/** A tile's figures, in the runner's unit: km and pace per km underneath, miles and per mile for a runner who reads miles. */
export function tileFigures(t: Tile): { value: string; of?: string; unit?: string } {
  if (isMiles() && t.km != null) return { value: km1(distance(t.km)), of: t.ofKm != null ? `of ${km1(distance(t.ofKm))}` : t.of, unit: 'mi' };
  if (isMiles() && t.paceKm != null) return { value: mmss(paceSeconds(t.paceKm)), of: t.of, unit: '/mi' };
  return { value: t.value, of: t.of, unit: t.unit };
}

// -- fitness --------------------------------------------------------------------------------------------------------

export type FitnessTab = 'easy' | 'quality' | 'long';
export const FITNESS_TABS: { key: FitnessTab; label: string }[] = [
  { key: 'easy', label: 'Easy' }, { key: 'quality', label: 'Quality' }, { key: 'long', label: 'Long runs' },
];

/** Whether a run is dated in the week of `today` so far: null when the runs carry no dates (it cannot be told). */
function ranThisWeek(runs: readonly DatedRun[], today: string): boolean | null {
  if (!weeklyDoneKm(runs, [mondayOf(today)], today)) return null;
  return runs.some((r) => hasDate(r) && r.date >= mondayOf(today) && r.date <= today);
}

/** `ran`: whether this week has a run yet. With none, a share of this week's easy-day time cannot exist, so it is left out. */
function fitnessOf(f: Fitness | null | undefined, ran: boolean | null = null): Fitness | null {
  if (!f) return null;
  const easy = f.easy && f.easy.points.length >= 2 ? (ran === false ? { ...f.easy, easyShare: null } : f.easy) : null;
  const kinds = (f.quality?.kinds ?? []).filter((k) => k.points.length >= 2);
  const long = f.long && f.long.weeks.length ? f.long : null;
  if (!easy && !kinds.length && !long) return null;
  return { easy, quality: kinds.length ? { kinds } : null, long };
}

export const fitnessTabs = (f: Fitness): FitnessTab[] => FITNESS_TABS.map((t) => t.key).filter((k) => !!f[k]);

const change = (s: number) => Math.abs(Math.round(s));

/** What the latest point is compared with: "September", or "the week of 1 Dec" when both are in one month. */
const since = (a: string, b: string, week: boolean): string =>
  (a.slice(0, 7) !== b.slice(0, 7) ? monthOf(a) : week ? `the week of ${shortDate(a)}` : shortDate(a));

/** "Easy pace at 142 bpm is 11 s/km quicker than in September." */
export function easyHeadline(e: EasyFitness, first = false): string {
  const a = e.points[0], b = e.points[e.points.length - 1];
  const d = a.paceSeconds - b.paceSeconds;
  const way = d >= 0 ? 'quicker' : 'slower';
  if (first) return `In the ${plural(e.points.length, 'week')} imported, easy pace at ${e.hr} bpm got ${change(d)} s/km ${way}.`;
  const then = since(a.date, b.date, true);
  return d === 0 ? `Easy pace at ${e.hr} bpm is the same as in ${then}.` : `Easy pace at ${e.hr} bpm is ${change(d)} s/km ${way} than in ${then}.`;
}

export function easySpoken(e: EasyFitness): string {
  return `Easy pace at ${e.hr} beats per minute, week by week: ${e.points.map((p) => `${shortDate(p.date)} ${mmss(paceSeconds(p.paceSeconds))}`).join(', ')}.`;
}

/** The tapped week's readout: "Week of 7 Dec · 5:34 /km". The heart rate it is at is in the headline. */
export const easyPointText = (p: PacePoint): string => `Week of ${shortDate(p.date)} · ${mmss(paceSeconds(p.paceSeconds))} ${paceUnit()}`;

/** The easy-days share's target (the owner's answer, 3 Dec): drawn as a dashed line, never a colour. */
export const EASY_SHARE_TARGET = 80;

/** "Easy days actually easy: 84% of easy-day time this week, 80% target." */
export function easyShareSpoken(share: number): string {
  return `Easy days actually easy: ${Math.round(share)}% of easy-day time this week, ${EASY_SHARE_TARGET}% target.`;
}

/** "Threshold reps got 4 s/km quicker since October while heart rate fell 3 bpm." */
export function qualityHeadline(k: QualityKind): string {
  const a = k.points[0], b = k.points[k.points.length - 1];
  const d = a.paceSeconds - b.paceSeconds, h = b.hr - a.hr;
  const pace = d === 0 ? 'held the same pace' : `got ${change(d)} s/km ${d > 0 ? 'quicker' : 'slower'}`;
  const hr = h === 0 ? 'heart rate held' : `heart rate ${h < 0 ? 'fell' : 'rose'} ${Math.abs(h)} bpm`;
  return `${k.label} reps ${pace} since ${since(a.date, b.date, false)} while ${hr}.`;
}

export function qualitySpoken(k: QualityKind): string {
  return `${k.label} reps, pace and heart rate: ${k.points.map((p) => `${shortDate(p.date)} ${mmss(paceSeconds(p.paceSeconds))} at ${p.hr}`).join(', ')}.`;
}

export const QUALITY_NOTE = 'Reps only, warm-up and recoveries left out. Your latest sessions are here, and older ones you have opened.';
export const DRIFT_NOTE = 'Cardiac drift: how much heart rate rose in the second half of a long run at steady pace. Runs with big pace changes are left out, and so are older runs you haven’t opened.';

/** Two pace gridlines on 10-second steps that hold every point, the quicker first. */
export function paceGrid(paces: number[]): [number, number] {
  const lo = Math.floor(Math.min(...paces) / 10) * 10;
  const hi = Math.ceil(Math.max(...paces) / 10) * 10;
  return [lo, hi === lo ? lo + 10 : hi];
}

/** Two heart rate gridlines on 5-beat steps that hold every point, the lower first. */
export function hrGrid(hrs: number[]): [number, number] {
  const lo = Math.floor(Math.min(...hrs) / 5) * 5;
  return [lo, Math.max(lo + 5, Math.ceil(Math.max(...hrs) / 5) * 5)];
}

/** Where each point sits along its chart, 0 to 1, by its date: a week off leaves its gap. */
export function alongDates(points: readonly { date: string }[]): number[] {
  const first = points[0]?.date ?? '', span = first ? daysBetween(first, points[points.length - 1].date) : 0;
  return points.map((p) => (span > 0 ? daysBetween(first, p.date) / span : 0));
}

/** The last week's name under a weekly chart: "This week", or its Monday when the latest point is older. */
export const lastWeekLabel = (monday: string, today: string): string => (monday === mondayOf(today) ? 'This week' : shortDate(monday));

/** The weeks named under the long runs chart: the first, every fifth and the last of the plan, or every fourth by date. */
export function longTicks(l: LongFitness): { n: number; label: string }[] {
  const last = l.weeks.length;
  if (l.byDate) return l.weeks.filter((w, i) => w.start && i % 4 === 0).map((w) => ({ n: w.n, label: shortDate(w.start!) }));
  return l.weeks.filter((w) => w.n === 1 || w.n % 5 === 0 || (w.n === last && last % 5 > 1)).map((w) => ({ n: w.n, label: String(w.n) }));
}

/** A week of the long runs chart: how long its bar is and what it stands for. Null when nothing was run or is planned. */
export function longBar(w: LongWeek): { km: number; run: boolean; race: boolean } | null {
  const race = !!w.race && w.plannedKm == null;  // a week with a long run planned too is that long run's
  const km = w.km ?? w.plannedKm ?? w.race?.km ?? null;
  return km == null ? null : { km, run: w.km != null, race };
}

const shortUnit = () => (unitWord() === 'km' ? 'km' : 'mi');
/** What the long runs chart's two axes are, written on it. */
export const longAxes = (l: LongFitness): { y: string; x: string } => ({ y: `Longest run each week, ${shortUnit()}`, x: l.byDate ? 'Week starting' : 'Week of your plan' });
/** A week of it, to remember which one was tapped. */
export const longKey = (w: LongWeek): string => w.start ?? String(w.n);

/** The tapped bar's readout: "Week 5, 30 Nov · 21.3 km run of 22 planned", "Week 10, 4 Jan · 22 km planned", "Week 20, 15 Mar · City Half, 21.1 km". */
export function longWeekText(l: LongFitness, w: LongWeek): string {
  const u = (n: number) => km1(distance(n));
  const when = l.byDate && w.start ? `Week of ${shortDate(w.start)}` : `Week ${w.n}${w.start ? `, ${shortDate(w.start)}` : ''}`;
  const bar = longBar(w);
  if (!bar) return `${when} · ${w.race ? w.race.title ?? 'Race' : 'no long run'}`;
  // Kept to one line on a phone, so the chart under it stays put: a race to come is named, not also called planned.
  const km = `${u(bar.km)} ${shortUnit()}`;
  if (bar.race) return `${when} · ${w.race!.title ?? 'Race'}, ${km}${bar.run ? ' run' : ''}`;
  return `${when} · ${km} ${bar.run ? 'run' : 'planned'}${bar.run && w.plannedKm != null ? ` of ${u(w.plannedKm)} planned` : ''}`;
}

/** The tapped session's readout: "24 Dec · 4:05 /km at 162 bpm". */
export const repPointText = (p: RepPoint): string => `${shortDate(p.date)} · ${mmss(paceSeconds(p.paceSeconds))} ${paceUnit()} at ${p.hr} bpm`;

/** The point nearest a tap, both 0 to 1 along the chart (alongDates). */
export function nearestPoint(along: readonly number[], at: number): number {
  return along.reduce((best, x, i) => (Math.abs(x - at) < Math.abs(along[best] - at) ? i : best), 0);
}

const range = (a: number, b: number, unit = '') => (a === b ? `${a}${unit}` : `${a} to ${b}${unit}`);
/** The peak long run's distance in words: "30 to 33 km", or "33 km". */
export const peakKmWords = (p: { low: number; high: number }): string => range(p.low, p.high, ' km');

/** "Long runs are on plan: 18.4 km so far, building to 30 to 33 km in weeks 17 to 19." */
export function longHeadline(l: LongFitness): string {
  const done = l.weeks.filter((w) => w.km != null);
  const last = done[done.length - 1];
  const longest = done.reduce((a, w) => Math.max(a, w.km ?? 0), 0);
  if (l.byDate) return `Your longest run in the last ${plural(l.weeks.length, 'week')} is ${km1(longest)} km.`;
  const onPlan = last && last.plannedKm != null ? (last.km ?? 0) >= last.plannedKm * 0.9 : null;
  const head = onPlan ? 'Long runs are on plan: ' : 'Long runs: ';
  const peak = l.peak ? `, building to ${range(l.peak.low, l.peak.high, ' km')} in ${l.peak.from === l.peak.to ? 'week' : 'weeks'} ${range(l.peak.from, l.peak.to)}` : '';
  return `${head}${km1(longest)} km so far${peak}.`;
}

export function longSpoken(l: LongFitness): string {
  const u = (n: number) => km1(distance(n));  // bare figures: in the runner's unit, with the unit said in words
  const race = (w: LongWeek) => (longBar(w)?.race ? `${w.km != null ? ', ' : ''}race${w.km == null ? `, ${u(w.race!.km!)} planned` : ''}` : '');
  const rows = l.weeks.filter((w) => longBar(w)).map((w) => `${l.byDate && w.start ? `week of ${shortDate(w.start)}` : `week ${w.n}`} ${w.km != null ? `${u(w.km)} run` : ''}${w.plannedKm != null ? `${w.km != null ? ', ' : ''}${u(w.plannedKm)} planned` : ''}${race(w)}`.trim());
  return `Longest run each week${l.weeks.some((w) => w.plannedKm != null) ? ' against the plan' : ''}: ${rows.join('; ')}.` + (l.peak ? ` Peak ${range(Math.round(distance(l.peak.low)), Math.round(distance(l.peak.high)))} ${unitWord() === 'km' ? 'kilometres' : 'miles'} in ${l.peak.from === l.peak.to ? 'week' : 'weeks'} ${range(l.peak.from, l.peak.to)}.` : '');
}

/** "Cardiac drift: +4 bpm on the last long run, falling from +7." (rows newest first) */
export function driftLine(rows: DriftRow[]): string | null {
  if (!rows.length) return null;
  const sign = (n: number) => `${n >= 0 ? '+' : '−'}${Math.abs(n)}`;
  const [now, ...older] = rows;
  const first = older[older.length - 1];
  const trend = first ? `, ${first.bpm > now.bpm ? 'falling' : first.bpm < now.bpm ? 'rising' : 'level'} from ${sign(first.bpm)}` : '';
  return `Cardiac drift: ${sign(now.bpm)} bpm on the last long run${trend}.`;
}

// -- weekly volume --------------------------------------------------------------------------------------------------

export const VOLUME_WEEKS = 12;

function volumeOf(plan: PlanWithProgress | null, m: PlanModel | null, runs: readonly DatedRun[], today: string, before: boolean): VolumeVM | null {
  const mondays = lastMondays(today, VOLUME_WEEKS);
  const done = weeklyDoneKm(runs, mondays, today);
  if (!done) return null;
  // First connect: never a blank chart. Weeks before the first run are dropped (a backfill shorter than 12 weeks shows what it has).
  const firstRun = runs.filter(hasDate).reduce<string | null>((a, r) => (!a || r.date < a ? r.date : a), null);
  if (!firstRun) return null;
  const from = Math.max(0, mondays.findIndex((d) => d >= mondayOf(firstRun)));
  const plannedAt = (monday: string): number | null => m?.weekList.find((w) => w.start === monday)?.km ?? null;
  const weeks: VolumeWeek[] = mondays.slice(from).map((start, i) => ({
    start, done: done[from + i], planned: plannedAt(start), current: start === mondayOf(today), up: false, change: null, target: null,
  }));
  for (const w of weeks) w.target = w.planned != null && w.planned > 0 ? Math.round(w.planned * CONSISTENCY * 10) / 10 : null;
  // ↑: a finished week more than 10% up on the week before it; this week by its plan when it has one.
  const size = (w: VolumeWeek) => (w.current ? w.planned ?? null : w.done);
  weeks.forEach((w, i) => {
    const prev = weeks[i - 1];
    const now = size(w);
    if (prev && now != null && prev.done > 0 && now > prev.done * 1.1) w.up = true;
    if (prev && now != null && prev.done > 0) w.change = Math.round((now / prev.done - 1) * 100);
  });
  const finished = weeks.filter((w) => !w.current);
  const average = finished.length ? Math.round(finished.reduce((a, w) => a + w.done, 0) / finished.length) : Math.round(weeks[0].done);
  const cur = weeks.find((w) => w.current) ?? null;
  const prev = cur ? weeks[weeks.indexOf(cur) - 1] : undefined;
  const span = finished.length;
  // Before a week has finished there is only this week to speak of.
  let headline = `${km1(weeks[weeks.length - 1].done)} km so far this week.`;
  const load = plan?.trends?.load;
  const over = load ? trimWeek(load.weeks) : null;
  const warning = load?.warning && (over || !load.weeks.some((w) => w.over)) ? load.warning : null;
  const planned = finished.filter((w) => w.target != null);
  const hit = planned.filter((w) => w.done >= (w.target as number)).length;
  const consistency = consistencyLine(hit, planned.length);
  // Option D (owner's pick, 21 Dec): the base is the last 4 finished weeks' km RUN (fewer early on), the band runs from
  // it to a 10% build, and this week's plan is judged against it. A runner coming back to a level they held in the
  // last 12 weeks (their best 4-week stretch) is "back toward" it, not warned.
  const lastFour = finished.slice(-4);
  const base = lastFour.length ? { km: round1(lastFour.reduce((a, w) => a + w.done, 0) / lastFour.length), weeks: lastFour.length } : null;
  const build = base ? round1(base.km * 1.1) : null;
  let best = 0;
  for (let i = 3; i < finished.length; i++) best = Math.max(best, finished.slice(i - 3, i + 1).reduce((a, w) => a + w.done, 0) / 4);
  const thisWeek = base && base.km > 0 && cur?.planned != null && !before
    ? judgeWeek(cur.planned, base.km, prev?.done ?? 0, round1(best)) : null;
  const insight = insightLine(finished);
  if (base) {
    // The stats row's spoken form (and the screen reader's header for the card).
    const avg = base.weeks === 1 ? 'last week' : `over the last ${base.weeks} weeks`;
    headline = `You averaged ${Math.round(base.km)} km a week ${avg}. A 10% build is ${Math.round(base.km * 1.1)} km.`
      + (thisWeek ? ` This week's plan is ${km1(thisWeek.planned)} km, ${against(thisWeek.planned, base.km, 'that average')}.` : '');
  }
  const line = thisWeek && base ? { text: weekLine(thisWeek, base, round1(best)), warn: thisWeek.tone === 'big' && !warning }
    : insight ? { text: insight, warn: false } : null;
  const withPlan = finished.filter((w) => w.target != null).slice(-6);
  const hits = withPlan.length ? { marks: withPlan.map((w) => w.done >= (w.target as number)), hit: withPlan.filter((w) => w.done >= (w.target as number)).length } : null;
  return { headline, weeks, average, span, insight, base, build, thisWeek, line, hits, warning, trim: warning ? over?.trim ?? null : null, consistency };
}

const round1 = (n: number) => Math.round(n * 10) / 10;

/** This week's plan against the base: its % and how to read it (big = over RAMP on the base AND on last week's run). */
export function judgeWeek(planned: number, base: number, lastRun: number, best: number): NonNullable<VolumeVM['thisWeek']> {
  const pct = Math.round((planned / base - 1) * 100);
  const tone = pct < -10 ? 'light'
    : pct <= 10 ? 'steady'
      : best >= base * (1 + RAMP) && planned <= best * 1.1 ? 'return'
        : pct > RAMP * 100 && planned > lastRun * (1 + RAMP) ? 'big' : 'over';
  return { planned, pct, tone };
}

/** The card's one sentence for this week's plan, by its tone. */
export function weekLine(w: NonNullable<VolumeVM['thisWeek']>, base: { km: number; weeks: number }, best: number): string {
  const avg = base.weeks === 1 ? 'last week' : `your ${base.weeks}-week average`;
  switch (w.tone) {
    case 'light': return `A lighter week: the plan is ${-w.pct}% under ${avg}.`;
    case 'steady': return `A steady week: the plan is within 10% of ${avg}.`;
    case 'return': return `The plan takes you back toward the ${km1(best)} km weeks you ran recently.`;
    case 'big': return `This week's plan is ${w.pct}% above ${avg}. A 10% build would be about ${Math.round(base.km * 1.1)} km.`;
    default: return `This week's plan is ${w.pct}% above ${avg}, a little more than a 10% build.`;
  }
}

/** A planned week this far above both last week's run and the 4-week average is "a big step up". */
export const RAMP = 0.25;

/**
 * One sentence on the shape of the finished weeks (km run): a run of rises, a cutback just taken, or a steady
 * stretch. Observations, never rules; null when none fits.
 */
export function insightLine(finished: readonly VolumeWeek[]): string | null {
  const f = finished.filter((w) => w.done > 0);
  if (f.length < 2) return null;
  const last = f[f.length - 1], before = f[f.length - 2];
  let streak = 0;
  for (let i = f.length - 1; i > 0 && f[i].done > f[i - 1].done * 1.05; i--) streak++;
  if (streak >= 3) {
    const from = f[f.length - 1 - streak].done;
    const step = Math.round((Math.pow(last.done / from, 1 / streak) - 1) * 100);
    return `Up ${streak} weeks in a row, about ${step}% a week. A lighter week soon would let it sink in.`;
  }
  if (last.done < before.done * 0.9) {
    return `Last week was a lighter week, ${Math.round((1 - last.done / before.done) * 100)}% down on the one before.`;
  }
  const four = f.slice(-4);
  if (four.length === 4) {
    const mean = four.reduce((a, w) => a + w.done, 0) / 4;
    if (four.every((w) => Math.abs(w.done / mean - 1) <= 0.1)) return `Steady: your last 4 weeks were all within 10% of ${Math.round(mean)} km.`;
  }
  return null;
}

/** "69% more than the 44.5 km you ran last week", "12% less than …", "the same as …": a figure against another, in words. */
export function against(now: number, base: number, what: string): string {
  const p = Math.round((now / base - 1) * 100);
  return p === 0 ? `the same as ${what}` : `${Math.abs(p)}% ${p > 0 ? 'more' : 'less'} than ${what}`;
}

/** A week counts as consistent at this share of its planned km (the dashed "80% target" mark). */
export const CONSISTENCY = 0.8;

/**
 * The consistency line. It counts only the finished weeks that had a plan (the ones with a dashed target), so it
 * says so: "3 of 3 finished weeks" under a 12-week chart read as if the other 9 had been left out.
 */
export function consistencyLine(hit: number, of: number): string | null {
  if (of <= 0) return null;
  const share = `${Math.round(CONSISTENCY * 100)}%`;
  if (of === 1) return hit ? `The one week you had a plan for reached ${share} of its planned km.` : `The one week you had a plan for came in under ${share} of its planned km.`;
  if (hit === of) return `All ${of} weeks you had a plan for reached ${share} of their planned km.`;
  return `${hit} of the ${of} weeks you had a plan for reached ${share} of their planned km.`;
}

/** The tapped bar's readout: "Week of 16 Nov · 35.2 km run of 41 planned · −9% on the week before", "This week · 44.5 km run so far of 49 planned · plan +12% on last week". */
export function volumeWeekText(w: VolumeWeek): string {
  const u = (n: number) => km1(distance(n));
  const unit = unitWord() === 'km' ? 'km' : 'mi';
  const when = w.current ? 'This week' : `Week of ${shortDate(w.start)}`;
  const done = `${u(w.done)} ${unit} run${w.current ? ' so far' : ''}`;
  const change = w.change == null ? '' : w.current ? (w.planned != null ? ` · plan ${pct(w.change)} on last week` : '')
    : ` · ${pct(w.change)} on the week before`;
  return `${when} · ${done}${w.planned != null ? ` of ${u(w.planned)} planned` : ''}${change}`;
}

export function volumeSpoken(v: VolumeVM): string {
  const u = (n: number) => km1(distance(n));  // bare figures: in the runner's unit, with the unit said in words
  const rows = v.weeks.map((w) => `${shortDate(w.start)} ${u(w.done)} run${w.current ? ' so far' : ''}${w.planned != null ? ` of ${u(w.planned)} planned` : ''}`);
  return `Weekly ${unitWord() === 'km' ? 'kilometres' : 'miles'}, ${plural(v.weeks.length, 'week')}: ${rows.join('; ')}. Average ${v.average} km${v.span ? ` over ${plural(v.span, 'week')}` : ''}.${v.consistency ? ` ${v.consistency}` : ''}`;
}

/** What the volume card shows, saying only what is drawn: no band before a week has finished, no plan's rule without a plan. */
export const volumeNote = (v: VolumeVM): string => ['Bars are the km you ran.',
  v.base ? 'The green band runs from your average over the last 4 weeks to 10% above it, a steady build.' : '',
  v.hits ? 'Plan reached means at least 80% of that week\'s planned km.' : '', v.base ? 'A guide, not a rule.' : ''].filter(Boolean).join(' ');
export const LOAD_NOTE = 'Each week’s load against the band its plan allows. An observation to watch, not a rule.';

/** The card's three figures: the 4-week average, a 10% build and this week's plan against it (or this week's km so far). Empty before a week has finished. */
export function volumeStats(v: VolumeVM): { label: string; value: string; sub: string; warn: boolean }[] {
  if (!v.base || v.build == null) return [];
  const cur = v.weeks.find((w) => w.current);
  const out = [
    { label: v.base.weeks === 1 ? 'Last week' : `${v.base.weeks}-week avg`, value: `${Math.round(v.base.km)} km`, sub: 'a week', warn: false },
    { label: '10% build', value: `${Math.round(v.build)} km`, sub: 'a steady step', warn: false },
  ];
  if (v.thisWeek) out.push({ label: 'This week', value: pct(v.thisWeek.pct), sub: `${km1(v.thisWeek.planned)} km planned`, warn: v.thisWeek.tone === 'big' });
  else if (cur) out.push({ label: 'This week', value: `${km1(cur.done)} km`, sub: 'run so far', warn: false });
  return out;
}

/** What the green band is, under the chart; null when there is none. */
export const volumeKey = (v: VolumeVM): string | null => (!v.base || !v.build ? null
  : `${Math.round(v.base.km)} km to ${Math.round(v.build)} km: ${v.base.weeks === 1 ? 'last week' : `${v.base.weeks}-week avg`} to a 10% build`);

/** "3 of last 6 weeks", beside the dots, and the same said in full. */
export function hitWords(hits: NonNullable<VolumeVM['hits']>): { text: string; spoken: string } {
  const n = hits.marks.length;
  return {
    text: n === 1 ? (hits.hit ? 'Last planned week' : 'Not last planned week') : `${hits.hit} of last ${n} weeks`,
    spoken: `Plan reached in ${hits.hit} of the last ${n} ${n === 1 ? 'week' : 'weeks'} that had a plan`,
  };
}

/** The records' heading. Twelve weeks can't say "personal best", so it doesn't. */
export const RECORDS_TITLE = 'Best of the last 12 weeks';
export const recordWhen = (r: RecordRow): string => r.when ?? shortDate(r.date);

/** The x-axis labels a volume chart writes: the first week, then every fourth, and this week ("14 Sep", "12 Oct", …). */
export function volumeTicks(weeks: VolumeWeek[]): number[] {
  const out: number[] = [];
  for (let i = 0; i < weeks.length; i += 4) out.push(i);
  const last = weeks.length - 1;
  if (last > 0 && !out.includes(last)) { if (last - out[out.length - 1] < 2) out.pop(); out.push(last); }
  return out;
}

export const weekStartLabel = (iso: string): string => shortDate(iso);
export const addWeeks = (iso: string, n: number): string => addDays(iso, 7 * n);
