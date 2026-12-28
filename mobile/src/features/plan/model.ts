// Plan's view model (build prompt, sections 5.3, 5.5 and 5.6): what the server
// sends, already worked out by the engines (garmin_mcp/domain/), with the words to
// show. The app draws it and never recomputes a plan number. Two things run on the
// device, from the shared engines held to the server's answers by fixtures: the
// back-to-back check while dragging (domain/backToBack.ts) and Easier / Harder pace
// steps on a session (domain/paces.ts).

import type { Zone } from '../../domain/paces';
import type { WorkoutV1 } from '../../domain/workout';
import type { SessionType, StructurePart, WatchState } from '../today/model';
import type { PlanSummary } from './summary';

export type Watch = { state: WatchState; at: string | null };

/** A step's target. Pace ranges are seconds per km, fast to slow; zone lets Easier / Harder re-step it. */
export type Target =
  | { kind: 'pace'; zone: Zone | null; range: [number, number] }
  | { kind: 'hr'; range: [number, number] }
  | { kind: 'power'; range: [number, number] }
  | { kind: 'easy' }
  | { kind: 'none' };

export type StepRow = {
  kind: 'warmup' | 'work' | 'recovery' | 'cooldown' | 'rest';
  name: string;                  // "400 m", "Warm-up"
  detail: string;                // "Hard, controlled", "15 min easy"
  target: Target;
};
export type StepItem = StepRow | { kind: 'repeat'; times: number; steps: StepRow[] };

export type SessionDetail = {
  meta: string;                  // "Wed 2 Dec · 9.5 km · about 48 min"
  structure: StructurePart[];
  legend: string[];
  steps: StepItem[];
  /** What the run is for (server purpose.py). Absent for strength and from an older server. */
  purpose?: { kind: string; head: string; text: string } | null;
  /** What a run is counted as when it's opened (run_purpose_seen): purpose.kind, or 'none' for a run shown no purpose. Absent for anything else. */
  purposeLabel?: string | null;
  adjustable: boolean;           // pace targets from the basis race, so Easier / Harder apply
  coachNote?: string | null;     // only sent with coach_enabled: why this session, never a cause
  /** The steps as Garmin receives them (daash.workout.v1, received form), for Edit, the confirm sheet and the editor's guardrail. Absent from an older server. */
  workout?: WorkoutV1 | null;
};

export type PlanSession = {
  id: string;
  date: string;
  type: SessionType;
  typeLabel: string;             // "Tempo"
  title: string;                 // "3 × 2 km at threshold"
  sub: string;                   // "Tempo · 10 km · 4:23–4:28 /km"
  distanceKm: number | null;     // for the back-to-back check (a long run over 25 km is hard)
  done: boolean;                 // recorded: opens the run, can't be moved
  /** The Garmin activity recorded for it (the server's match), which Run detail opens by. Absent from an older server (open.ts). */
  runId?: string | null;
  watch: Watch | null;           // planned sessions only
  detail: SessionDetail | null;  // planned sessions with steps
  /** Typed optional targets for the Week row (design N05); absent from today's server, then `sub` is shown. */
  minutes?: number | null;       // about how long, whole minutes
  paceText?: string | null;      // "4:43/km", as the server writes it
  hrText?: string | null;        // "115–140 bpm"
  doneKm?: number | null;        // km recorded so far, for "7.9 of 8 km"
  /** The Garmin calendar's id for it, which Not feeling 100%'s routes take. Absent from an older server. */
  scheduleId?: number | null;
  /**
   * Not feeling 100%, when the server offers it for this session (today's or a later one, on Garmin, not run, not a race): the
   * session screen's button and its sheet (today/not100.ts). Absent: no button. Never offered for a past or recorded session.
   */
  not100?: { prominent: boolean } | null;
  /**
   * How a run or missed session went against its plan, by the web week's own rule (server app._outcome): within 10% is "on".
   * Absent while it is still to come, and from an older server.
   */
  outcome?: SessionOutcome | null;
  /** The km it planned, beside distanceKm (for a run session, what was run): "12.4 of 10 km". Sent with `outcome`. */
  plannedKm?: number | null;
  /** What a done session's row says beside its distance: "5:15/km", or with no distance its time ("44m 42s") against the minutes planned. Absent from an older server. */
  donePace?: string | null;
  doneTime?: string | null;
  plannedMinutes?: number | null;
  /** Optional: skipping it is not missing it. */
  optional?: boolean;
  /** A hard session whose workout is on another day of this week too ("Wed 16"): likely a move that went wrong. */
  alsoOn?: string | null;
  /**
   * Matching (the web week's line, server app._match_view): one muted line when it adds something ("Moved from Wed 9",
   * "Rest left as is", "Best fit of 2 sessions"), ending in Change. Absent when there is nothing to say, and from an older server.
   */
  matchLine?: string | null;
  /** The run counted for it, which Change acts on (POST /app/api/match). */
  matchAid?: string | null;
  /** A session saved as several recordings, added up: the ones Change can take out of it. Absent for one, and from an older server. */
  matchParts?: { aid: string; label: string }[] | null;
  /** What was decided about the rest of a partial run: Change offers to choose again. */
  decided?: 'leave' | 'add' | 'skip' | null;
  /** "+2.7 km from Tue": the rest of a partial added to this run. */
  fromNote?: string | null;
  /** A partial run with nothing decided yet: what to do with the rest (POST /app/api/partial). */
  followup?: { text: string; add: string; scheduleId: number | null } | null;
  /** A strength workout logged on this phone for it (strength/logged.ts, never the server's): its id, and "36 min · 14 sets". */
  loggedId?: string | null;
  loggedLine?: string | null;
};

/** A session a run can be counted as instead: the week's `pick` ("Wed · 6km easy"). */
export type MatchPick = { scheduleId: number; label: string };

export type SessionOutcome = 'on' | 'over' | 'short' | 'missed';

/** A run or ride that isn't on the plan (the web's "Extra"): on its day, in the week's done km, opening its run. Never moved. */
export type ExtraRun = {
  id: string;
  date: string;
  title: string;                 // "Lunch run"
  typeLabel: string;             // "Extra" or "Ride"
  sport: 'run' | 'ride';
  km: number | null;
  minutes: number | null;
  sub: string;                   // "Not on the plan · 28:40"
  runId: string | null;
  /** Matching: why it counted as extra ("No session fit, counted as extra"), ending in Change. Absent from an older server. */
  matchLine?: string | null;
  matchAid?: string | null;
  /** Two sessions fit it about as well: which was it? Answered in the Change sheet. */
  question?: { text: string; options: MatchPick[] } | null;
};

/** The runs done lately, newest first, shown where there is no plan (the web app's list). */
export type RecentRuns = {
  runs?: { runId?: string; title: string; when?: string; line?: string; type: SessionType }[];
  /** Why some runs can't be shown (Strava's, through Intervals.icu). */
  note?: string;
  source?: string;
};

export type PlanDay = {
  date: string;
  dow: string;                   // "MON"
  day: number;                   // 23
  today: boolean;
  sessions: PlanSession[];       // usually one; a rest day is a session of type rest
  /** Runs and rides not on the plan, under the day's sessions. Absent when there are none, and from an older server. */
  extras?: ExtraRun[];
};

/** How a week stands to the plan, from GET /plan/week (additive; every window week is "ok"). */
export type WeekStatus = 'ok' | 'outside_plan' | 'not_read';

export type PlanWeek = {
  start: string;                 // the Monday
  /** "ok", "outside_plan" (before week 1 or after the race week: no days) or "not_read" (a Garmin week that was not read: no days). Absent from an older server. */
  status?: WeekStatus;
  number: number;
  title: string;                 // "Week 4 of 25 · Base" ("Week 4 · Base" from an older server)
  summary: string;               // "23 to 29 Nov · 28 of 54 km · 3 of 6 done"
  days: PlanDay[];
  /** Typed optional totals for the progress bar (design N05). Absent: done km is the done sessions' distances, planned km the plan model's. */
  doneKm?: number | null;
  plannedKm?: number | null;
  /** Where this week is heading, done plus what is still to come: this week only, and only when it differs from the plan (server app._week_heading). */
  headingKm?: number | null;
  /** The hard sessions as the web week counts them; null when it has none. Absent from an older server: the app counts its own. */
  hard?: { done: number; planned: number } | null;
  /** The sessions a run can be counted as instead, in a week where something was matched. Absent otherwise. */
  pick?: MatchPick[] | null;
};

/** A phase of the block as the server writes it. `focus` is its one line of purpose (an older server wrote the phase name there); `purpose` is the same line, additive. */
export type Phase = { name: string; from: number; to: number; starts: string; focus: string; purpose?: string | null; ends?: string; kmLow?: number | null; kmHigh?: number | null };

export type BlockVM = {
  title: string;                 // "21 weeks to London"
  raceDate: string;              // "Sun 25 Apr"; empty with no dated goal race
  totalWeeks: number;
  currentWeek: number;
  phases: Phase[];
  now: string;                   // "Week 4 of 21 · 54 km"
  peak: string;                  // "Peak week 17 · 98 km"
};

/** One week of the load chart, as garmin_mcp/domain/load.py chart() returns it. */
export type LoadWeek = {
  starts: string;
  number: number | null;
  load: number;
  low: number | null;
  high: number | null;
  state: 'done' | 'current' | 'planned';
  over: boolean;
  trim: string | null;           // "Trim week 7"
  /**
   * The runner changed this week (a move, a swap, a skip, an easier day) since the plan
   * was made. "Trim week N" is for those weeks only. Absent from an older server: then
   * the server's own `trim` stands.
   */
  edited?: boolean;
};

export type TrendsVM = {
  load: { weeks: LoadWeek[]; caption: string; warning: string | null };
  prediction: {
    race: string; today: string; target: string | null; basis: string;
    /** The same two times as seconds, from the one plan object. Absent from an older server. */
    todaySeconds?: number | null; targetSeconds?: number | null;
  } | null;
  /** Absent from an older server, or with too few predictions: the card is then left out. */
  trend: { points: { label: string; seconds: number }[]; target: number | null; start: string; projection: string } | null;
};

export type Basis = { raceKm: number; raceSeconds: number; raceDate: string | null };

export type PlanVM = {
  /** Where this account's runs come from (Dec 19): Garmin, Intervals.icu, Suunto or Polar. */
  sourceName?: string;
  today: string;
  currentWeek: string;           // the Monday of this week
  weeks: PlanWeek[];             // a window around this week, oldest first
  block: BlockVM | null;
  trends: TrendsVM;
  basis: Basis | null;           // the race the pace targets come from
  /** The plan in one object (weeks, phases, peak, start, race day, predicted time). Absent from an older server. */
  plan?: PlanSummary | null;
  /** With no plan: the assistant last used (Claude or ChatGPT) and a link asking it to build one. Absent from an older server. */
  askPlan?: { assistant: string; url: string } | null;
  /** With no plan: the runs done lately. Absent when there are none, and from an older server. */
  recent?: RecentRuns | null;
};

/**
 * No plan and nothing planned from today on: the Plan tab's empty state, not five blank weeks.
 * `plan` is null only from a server that sends it (an older one leaves it out), so that one's weeks stand.
 */
export function noPlanAhead(vm: PlanVM): boolean {
  if (!vm.weeks.length) return true;
  return vm.plan === null && !allSessions(vm).some((s) => !s.done && s.type !== 'rest' && s.date >= vm.today);
}

/**
 * The week "Trim week N" is offered for: over its band AND changed by the runner. A week the
 * generator made is never trimmed; `edited` is absent from an older server, whose own
 * `trim` then stands.
 */
export const trimWeek = (weeks: LoadWeek[]): LoadWeek | null => weeks.find((w) => w.trim && w.edited !== false) ?? null;

/** A week drawn as over the band (the warning colour): only one the runner changed. */
export const flagged = (w: LoadWeek): boolean => w.over && w.edited !== false;

export function allSessions(vm: PlanVM): PlanSession[] {
  return vm.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions));
}

export function findSession(vm: PlanVM, id: string): PlanSession | null {
  return allSessions(vm).find((s) => s.id === id) ?? null;
}

export function weekIndexOf(vm: PlanVM, start: string): number {
  const i = vm.weeks.findIndex((w) => w.start === start);
  return i < 0 ? 0 : i;
}

/** Numbers a runner reads on Plan, for the Coach on/off parity check. */
export function numbersOf(vm: PlanVM): unknown[] {
  return [
    vm.weeks.map((w) => [w.title, w.summary, w.days.map((d) => d.sessions.map((s) => [s.sub, s.distanceKm, s.detail?.meta,
      s.detail?.steps]))]),
    vm.block, vm.trends, vm.basis,
  ];
}
