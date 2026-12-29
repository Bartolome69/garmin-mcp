// Today's view model (build prompt, section 5.1): what the server sends, already
// worked out by the engines (garmin_mcp/domain/), with the words to show. The app
// draws it and never recomputes a number, so Coach on and off read the same numbers.
import { addDays, DAYS, weekday } from '../../domain/format';
import type { RevealSession } from '../onboarding/model';
import { planModel, weekLabel } from '../plan/planModel';
import type { RecentRuns } from '../plan/model';
import type { PlanSummary } from '../plan/summary';

export type Decision = 'push' | 'hold' | 'back_off';
export type SignalKey = 'sleep' | 'hrv' | 'load' | 'rhr';
export type SessionType = 'easy' | 'recovery' | 'tempo' | 'intervals' | 'long' | 'race' | 'strength' | 'rest' | 'other';
export type WatchState = 'not_sent' | 'confirming' | 'sending' | 'on_watch' | 'changed_pending_sync' | 'failed';

export type Signal = {
  key: SignalKey;
  label: string;                 // "Sleep"
  value: string | null;          // "4:45", "49 ms", "1.12"; null when missing
  note: string;                  // "2h under", "below range", "in range", "missing"
  status: 'low' | 'usual' | 'missing';
  /** Typed placeholder: Garmin's own score for the signal (sleep score), shown as "Score 61" in place of the note. Absent from today's server. */
  score?: number | null;
  sheet: {
    headline: string;            // "HRV · 49 ms"
    badge: string;               // "Below your range"
    series: (number | null)[];   // last 14 nights (or days), oldest first
    band: [number, number] | null;  // the person's own range, to shade
    line: number | null;         // or their usual (sleep's median), as a line
    rangeLabel: string;          // "Your range 54–66 ms"
    lastLabel: string;           // "Last night 49 · below"
    explanation: string;         // how the signal is read
  };
};

export type Readiness = {
  decision: Decision | null;
  word: string | null;           // "Back off"
  garminScore: number | null;    // shown labelled as Garmin's
  summary: string;               // "2 of 3 below usual"
  signals: Signal[];
  recommended: { kind: 'easier' | 'as_planned'; label: string };
  coachLine?: string | null;     // only sent with coach_enabled: an observation, never a cause
};

export type StructurePart = { part: 'wu' | 'work' | 'rec' | 'cd' | 'easy'; weight: number };

export type TodaySession = {
  id: string;
  date: string;
  type: SessionType;
  typeLabel: string;             // "Tempo"
  title: string;                 // "3 × 2 km at threshold"
  meta: string;                  // "Today · 10 km · about 52 min · 4:23–4:28 /km"
  structure: StructurePart[];
  legend: string[];              // ["Warm-up 15 min", "3 × 2 km · 2 min jog", "Cool 10"]
  watch: { state: WatchState; at: string | null };
  /** Typed placeholders: the session's distance and time, for the card's two numbers (hidden when absent; meta is never parsed). */
  km?: number | null;
  minutes?: number | null;
  /** The Garmin calendar's id for it, which Not feeling 100%'s routes take (sent with not100). */
  scheduleId?: number | null;
  /**
   * Not feeling 100%, when the server offers it (today's or a later session, on Garmin, not run, not a race): the card's
   * button and its sheet (not100.ts). prominent: it stands out, on a back-off day. Absent: no button.
   */
  not100?: { prominent: boolean } | null;
};

/**
 * Typed placeholder: a run recorded today, for the Done today card (hidden when absent; today's server
 * doesn't send it). The words are the server's; the status picks the mark (check, or an up arrow) and its word.
 */
export type DoneToday = {
  runId: string;
  time: string;                  // "06:40"
  title: string;                 // "Easy run 8 km"
  summary: string;               // "8.0 km at 5:20 /km"
  status: 'on_target' | 'slightly_off';
  /** A strength session the watch recorded: it opens as a workout and the coach's take on a run isn't for it. */
  strength?: boolean;
  /** With slightly_off: what was off ("quicker than easy, HR above 140"). */
  note?: string | null;
};

/** Something done today that isn't a run, with the server's own words. Only strength has a page here to open. */
export type DoneOther = { activityId: string; sport?: string; title: string; time?: string; summary?: string };

export type WeekDay = {
  date: string;
  letter: string;                // "M"
  day: number;                   // 23
  type: SessionType;
  label: string;                 // "Easy"
  status: 'done' | 'planned' | 'rest' | 'rest_done';
  today: boolean;
  /** A done day's recorded run, which opens post-run. */
  runId?: string | null;
};

export type TodayVM = {
  /** Where this account's runs come from (Dec 19): Garmin, Intervals.icu, Suunto or Polar. */
  sourceName?: string;
  date: string;
  kicker: string[];              // phrases: ["Fri 27 Nov", "Week 4 of 21"]; wrapped only between them
  title: string;                 // "London in 149 days"
  readiness: Readiness;
  session: TodaySession | null;
  week: { doneKm: number; plannedKm: number; activeWeeks: number; days: WeekDay[];
    /** Typed placeholder: one line about the week's shape, under the strip (hidden when absent). */
    summary?: string | null };
  /** Typed placeholder: a run recorded today (the Done today card). */
  done?: DoneToday | null;
  /** Done today and not a run: a ride, a swim, or strength that wasn't planned. Absent on a day with a run, and from a server before Dec 28. */
  doneOther?: DoneOther | null;
  /** Typed placeholder: the watch's name, under the title (hidden when unknown, never invented). */
  watch?: { name: string } | null;
  /** The plan in one object, the same as on Plan and the reveal. Absent from an older server. */
  plan?: PlanSummary | null;
  /**
   * Only when week 1 is after this week: when the plan starts, and what this week could hold
   * until then (the sessions are an offer; nothing is sent without the confirm sheet).
   */
  planStart?: { date: string; label: string; fill: RevealSession[] } | null;
  /** With no plan: the assistant last used (Claude or ChatGPT) and a link asking it to build one. Absent from an older server. */
  askPlan?: { assistant: string; url: string } | null;
  /** With no plan: the runs done lately. Absent when there are none, and from an older server. */
  recent?: RecentRuns | null;
};

/**
 * The kicker's phrases. When the payload carries the plan in one object, the week phrase is
 * said from the plan model ("Week 7 of 20 \u00b7 Build": the same words as the Week tab and Block
 * use for this week); otherwise the server's phrases stand.
 */
export function kickerFor(vm: TodayVM): string[] {
  if (!vm.plan) return vm.kicker;
  const model = planModel(vm.plan);
  const week = model.currentWeek > 0 ? weekLabel(model, model.currentWeek) : null;
  const rest = vm.kicker.filter((k) => !/^Week\s\d+\sof\s\d+/.test(k.replace(/\u00a0/g, ' ')));
  // "Week 7 of 20" and "Build" are phrases of their own: the line may break between them, never inside one.
  return week ? [...rest, ...week.split(' · ')] : rest;
}

/** Join phrases so a line breaks only between them, never inside one. */
export function kickerText(phrases: string[]): string {
  return phrases.map((p) => p.replace(/ /g, ' ')).join(' · ');
}

/** Numbers a runner reads on Today, for the Coach on/off parity check. */
export function numbersOf(vm: TodayVM): unknown[] {
  const r = vm.readiness;
  return [
    vm.title, vm.kicker, r.decision, r.garminScore, r.summary,
    r.signals.map((s) => [s.key, s.value, s.note, s.status, s.score, s.sheet.series, s.sheet.band, s.sheet.line]),
    vm.session && [vm.session.title, vm.session.meta, vm.session.structure, vm.session.watch, vm.session.km, vm.session.minutes],
    vm.done && [vm.done.time, vm.done.summary, vm.done.status],
    vm.week.doneKm, vm.week.plannedKm, vm.week.activeWeeks, vm.week.days.map((d) => [d.date, d.type, d.status]),
  ];
}

/** The three readiness columns' signals: Sleep, then Resting HR when the server sends it, else HRV, else Load. */
export function columnSignals(r: Readiness): { sleep: Signal | null; third: Signal | null } {
  const by = (k: SignalKey) => r.signals.find((s) => s.key === k) ?? null;
  return { sleep: by('sleep'), third: by('rhr') ?? by('hrv') ?? by('load') };
}

/** The next session's caps label: "Next · Today", "Next · Tomorrow", or its weekday ("Next · Fri"). */
export function nextLabel(session: { date: string }, today: string): string {
  if (session.date === today) return 'Next · Today';
  if (session.date === addDays(today, 1)) return 'Next · Tomorrow';
  return `Next · ${DAYS[weekday(session.date)]}`;
}
