// Today for the sample runner, built from the device's own day and the one sample plan
// (plan.ts): the same card the server sends, with the same rules for its words. Before
// week 1 it says when the plan starts and offers this week's sessions; during the plan it
// counts down to the race's own date; the week strip holds the runs the sample has done.
import { addDays, dayDate, DAYS, parseDate } from '../../domain/format';
import { daysBetween, mondayOf } from '../../data/today';
import { planModel, weekOf } from '../plan/planModel';
import type { SessionType, TodayOption, TodayVM, WatchState, WeekDay } from '../today/model';
import { rowAt, samplePlan, sampleFill, weekAt, type SamplePlan } from './plan';
import { SAMPLE_COACH_LINE, SAMPLE_READINESS } from './readiness';
import { sampleRuns } from './runs';
import { todaySession } from './sessions';

const SHORT: Record<SessionType, string> = {
  easy: 'Easy', recovery: 'Rec', tempo: 'Tempo', intervals: 'Int', long: 'Long', race: 'Race', strength: 'Str', rest: 'Rest', other: 'Other',
};
const HARD: SessionType[] = ['tempo', 'intervals', 'race'];

/** Whether a session on `date` is on the watch: once the plan has started, this week's and next week's are. */
export function watchFor(plan: SamplePlan, date: string): { state: WatchState; at: string | null } {
  const started = plan.summary.currentWeek > 0;
  return started && date <= addDays(mondayOf(plan.today), 13) ? { state: 'on_watch', at: '07:02' } : { state: 'not_sent', at: null };
}

/** The sample's week strip for the week `today` is in. */
export function sampleWeek(plan: SamplePlan, today: string): TodayVM['week'] {
  // Keyed as the run screen finds them (the key, not the run's own id): a done day opens its run.
  const runs = Object.entries(sampleRuns(today)).map(([key, r]) => ({ ...r, key }));
  const monday = mondayOf(today);
  let doneKm = 0;
  const days: WeekDay[] = Array.from({ length: 7 }, (_, i) => {
    const date = addDays(monday, i);
    const base = { date, letter: DAYS[i][0], day: parseDate(date).d, today: date === today };
    const row = rowAt(plan, date);
    if (date < today) {
      const run = runs.find((r) => r.date === date);
      if (run) { doneKm += run.totalKm; return { ...base, type: run.type, label: SHORT[run.type], status: 'done' as const, runId: run.key }; }
      if (row) { doneKm += row.km; return { ...base, type: row.type, label: SHORT[row.type], status: 'done' as const }; }
      return { ...base, type: 'rest' as const, label: 'Rest', status: 'rest_done' as const };
    }
    return row ? { ...base, type: row.type, label: SHORT[row.type], status: 'planned' as const }
      : { ...base, type: 'rest' as const, label: 'Rest', status: 'rest' as const };
  });
  // The week's own total, the one Block and the Week tab show too; before week 1 there is no plan, so what's run is all there is.
  const week = weekAt(plan, today);
  const done = Math.round(doneKm);
  return { doneKm: done, plannedKm: Math.max(done, week ? Math.round(week.km) : 0), activeWeeks: 11, days };
}

function titleFor(plan: SamplePlan, today: string): string {
  const s = plan.summary;
  if (s.currentWeek === 0) return `Week 1 starts ${s.startLabel}`;
  const days = daysBetween(today, plan.race.date);
  return days > 1 ? `${plan.race.name} in ${days} days` : days === 1 ? `${plan.race.name} tomorrow` : `${plan.race.name} today`;
}

export function sampleToday(today: string, coach: boolean): TodayVM {
  const plan = samplePlan(today);
  const s = plan.summary;
  const row = rowAt(plan, today);
  const session = row ? todaySession(row, watchFor(plan, today)) : null;
  const hard = !!row && HARD.includes(row.type);
  const options: TodayOption[] = row ? [
    { kind: 'as_planned', title: 'Go as planned', sub: `${row.title}, as it is` },
    { kind: 'swap', title: 'Swap a day', sub: `Move the ${row.typeLabel.toLowerCase()}, see the new week first` },
    { kind: 'rest', title: 'Rest and recover', sub: 'Counts toward your active week' },
  ] : [{ kind: 'rest', title: 'Rest and recover', sub: 'Counts toward your active week' }];
  // The server's phrases: the day and "Week n of M" (Today draws the week from the plan model, kickerFor).
  const kicker = [dayDate(today), ...[weekOf(planModel(s, today))].filter((w): w is string => !!w)];
  const vm: TodayVM = {
    date: today,
    kicker,
    title: titleFor(plan, today),
    readiness: {
      ...SAMPLE_READINESS,
      recommended: hard ? SAMPLE_READINESS.recommended : { kind: 'as_planned', label: 'Go as planned' },
      ...(coach ? { coachLine: SAMPLE_COACH_LINE } : {}),
    },
    session,
    week: sampleWeek(plan, today),
    options,
    plan: s,
  };
  if (plan.start > mondayOf(today)) vm.planStart = { date: plan.start, label: s.startLabel, fill: sampleFill(plan) };
  return vm;
}

