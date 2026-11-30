// Plan for the sample runner (the Week, Block and Trends tabs), dated from the device's own
// day and built from the one sample plan (plan.ts), so its weeks, phases, peak and predicted
// time are the ones Today and the onboarding reveal show. The shapes and words follow what
// the server sends (garmin_mcp/native.py plan_payload). The sample has not edited its plan,
// so no week is ever over its band and Trends carries no warning.
import { addDays, DAYS, finishTime, parseDate, shortDate } from '../../domain/format';
import { mondayOf } from '../../data/today';
import type { BlockVM, LoadWeek, Phase, PlanDay, PlanSession, PlanVM, PlanWeek } from '../plan/model';
import { peakLine } from '../plan/summary';
import type { SessionType } from '../today/model';
import { rowAt, samplePlan, weekAt, type SamplePlan, type SampleWeek } from './plan';
import { sampleRuns } from './runs';
import { planSession } from './sessions';
import { watchFor } from './today';

const FOCUS: Record<string, string> = {
  Base: 'Easy volume, one quality session a week',
  Build: 'Threshold and longer long runs',
  Peak: 'The two longest runs, race-pace work',
  Taper: 'Volume down, sharpness kept',
};

const COACH_NOTES: Partial<Record<SessionType, string>> = {
  intervals: 'Short reps keep your speed ticking over while the volume builds. Easy days sit either side.',
  tempo: 'Threshold reps at the pace you can hold for about an hour, with short jogs between.',
};

/** "23 to 29 Nov", "30 Nov to 6 Dec": a week's days in words. */
export function rangeWords(monday: string): string {
  const end = addDays(monday, 6);
  const a = parseDate(monday), b = parseDate(end);
  return a.m === b.m ? `${a.d} to ${shortDate(end)}` : `${shortDate(monday)} to ${shortDate(end)}`;
}

const rest = (date: string, done: boolean): PlanSession => ({
  id: `${date}-rest`, date, type: 'rest', typeLabel: 'Rest', title: 'Rest day', sub: 'Rest · Recovery', distanceKm: null, done, watch: null, detail: null,
});

function weekView(plan: SamplePlan, monday: string, today: string, coach: boolean, relative: number): PlanWeek {
  const runs = Object.values(sampleRuns(today));
  const week = weekAt(plan, monday);
  let doneKm = 0, doneN = 0, plannedN = 0;
  const days: PlanDay[] = Array.from({ length: 7 }, (_, i) => {
    const date = addDays(monday, i);
    const row = rowAt(plan, date);
    const past = date < today;
    const run = past ? runs.find((r) => r.date === date) : undefined;
    let sessions: PlanSession[];
    if (run) {
      sessions = [{ id: run.id, date, type: run.type, typeLabel: run.typeLabel, title: run.title, sub: `${run.typeLabel} · ${run.totalKm} km`,
        distanceKm: run.totalKm, done: true, watch: null, detail: null }];
      doneKm += run.totalKm; doneN += 1; plannedN += 1;
    } else if (row) {
      const s = planSession(row, plan.basis, watchFor(plan, date), past);
      sessions = [coach && s.detail && COACH_NOTES[row.type] ? { ...s, detail: { ...s.detail, coachNote: COACH_NOTES[row.type] } } : s];
      plannedN += 1;
      if (past) { doneKm += row.km; doneN += 1; }
    } else {
      sessions = [rest(date, past)];
    }
    return { date, dow: DAYS[i].toUpperCase(), day: parseDate(date).d, today: date === today, sessions };
  });
  const n = week?.n ?? 0;
  const title = n ? `Week ${n} · ${week!.phase}` : relative === 0 ? 'This week' : relative === -1 ? 'Last week' : `Week of ${rangeWords(monday)}`;
  const plannedKm = Math.max(Math.round(doneKm), week ? Math.round(week.km) : 0);
  return { start: monday, number: n, title, summary: `${rangeWords(monday)} · ${Math.round(doneKm)} of ${plannedKm} km · ${doneN} of ${plannedN} done`, days };
}

function blockView(plan: SamplePlan, today: string): BlockVM {
  const s = plan.summary;
  const week = weekAt(plan, today);
  const phases: Phase[] = s.phases.map((p) => ({ ...p, focus: FOCUS[p.name] ?? p.name }));
  return {
    title: `${s.weeks} weeks to ${plan.race.name}`,
    raceDate: s.raceDay ?? '',
    totalWeeks: s.weeks,
    currentWeek: s.currentWeek,
    phases,
    now: s.currentWeek ? `Week ${s.currentWeek} of ${s.weeks} · ${Math.round(week!.km)} km` : `Starts ${s.startLabel}`,
    peak: peakLine(s),
  };
}

/** The 10 weeks Trends charts: four done, this one, five to come. A week outside the plan has no band. */
function loadWeeks(plan: SamplePlan, today: string): LoadWeek[] {
  const this_ = mondayOf(today);
  const first = plan.weeks[0];
  return Array.from({ length: 10 }, (_, i) => {
    const monday = addDays(this_, 7 * (i - 4));
    const w: SampleWeek | null = weekAt(plan, monday);
    const state: LoadWeek['state'] = i < 4 ? 'done' : i === 4 ? 'current' : 'planned';
    // Before week 1 the sample runner has been running her usual week: week 1's own load.
    const load = w ? w.load : Math.round(first.load * 0.95 * 10) / 10;
    return { starts: monday, number: w?.n ?? null, load, low: w?.low ?? null, high: w?.high ?? null, state, over: false, trim: null, edited: false };
  });
}

/** The prediction trend (Plus): seven points over the last twelve weeks, ending on today's prediction. */
function trendOf(plan: SamplePlan, today: string): NonNullable<PlanVM['trends']['trend']> {
  const s = plan.summary;
  const now = s.predictedSeconds ?? 0;
  const secs = [now + 420, now + 360, now + 300, now + 240, now + 170, now + 80, now];
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  let last = '';
  const points = secs.map((seconds, i) => {
    const month = MON[parseDate(addDays(today, -14 * (secs.length - 1 - i))).m - 1];
    const label = month === last ? '' : month;
    last = month;
    return { label, seconds };
  });
  return { points, target: s.targetSeconds, start: `${points[0].label} · ${finishTime(secs[0])}`, projection: `Race day · ${s.target ?? finishTime(now)} if on plan` };
}

export function samplePlanVM(today: string, coach: boolean, plus: boolean): PlanVM {
  const plan = samplePlan(today);
  const this_ = mondayOf(today);
  const s = plan.summary;
  return {
    today,
    currentWeek: this_,
    basis: plan.basis,
    weeks: [-1, 0, 1, 2, 3].map((i) => weekView(plan, addDays(this_, 7 * i), today, coach, i)),
    block: blockView(plan, today),
    trends: {
      load: { weeks: loadWeeks(plan, today), caption: 'Weekly load: what you ran, then what’s planned, against each week’s own band.', warning: null },
      prediction: s.predictedSeconds != null ? {
        race: plan.race.name, today: finishTime(s.predictedSeconds), todaySeconds: s.predictedSeconds,
        target: s.target, targetSeconds: s.targetSeconds, basis: s.basis ?? '',
      } : null,
      trend: plus ? trendOf(plan, today) : null,
    },
    plan: s,
  };
}

