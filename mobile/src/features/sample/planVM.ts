// Plan for the sample runner (the Week, Block and Trends tabs), dated from the device's own
// day and built from the one sample plan (plan.ts), so its weeks, phases, peak and predicted
// time are the ones Today and the onboarding reveal show. The shapes and words follow what
// the server sends (garmin_mcp/native.py plan_payload). The sample has not edited its plan,
// so no week is ever over its band and Trends carries no warning.
import { addDays, DAYS, finishTime, parseDate } from '../../domain/format';
import { mondayOf } from '../../data/today';
import type { BlockVM, LoadWeek, Phase, PlanDay, PlanSession, PlanVM, PlanWeek } from '../plan/model';
import type { WeekReply } from '../plan/weekStore';
import { peakText, planModel, weekNumberOf, weekRangeWords, weekTitle } from '../plan/planModel';
import type { SessionType } from '../today/model';
import { rowAt, samplePlan, weekAt, type SamplePlan, type SampleWeek } from './plan';
import { sampleMorningRun, sampleRuns } from './runs';
import { planSession, sampleScheduleId } from './sessions';
import { watchFor } from './today';

const COACH_NOTES: Partial<Record<SessionType, string>> = {
  intervals: 'Short reps keep your speed ticking over while the volume builds. Easy days sit either side.',
  tempo: 'Threshold reps at the pace you can hold for about an hour, with short jogs between.',
};

const rest = (date: string, done: boolean): PlanSession => ({
  id: `${date}-rest`, date, type: 'rest', typeLabel: 'Rest', title: 'Rest day', sub: 'Rest · Recovery', distanceKm: null, done, watch: null, detail: null,
});

function weekView(plan: SamplePlan, monday: string, today: string, coach: boolean): PlanWeek {
  const runs = Object.values(sampleRuns(today));
  const week = weekAt(plan, monday);
  let doneKm = 0, doneN = 0, plannedN = 0;
  const days: PlanDay[] = Array.from({ length: 7 }, (_, i) => {
    const date = addDays(monday, i);
    const row = rowAt(plan, date);
    const past = date < today;
    const run = past ? runs.find((r) => r.date === date) : undefined;
    // This morning's run on an easy day of the plan (Today's Done today): done here too, opening the same run.
    const morning = date === today && row && row.type === 'easy' && plan.summary.currentWeek > 0 ? sampleMorningRun(today) : null;
    let sessions: PlanSession[];
    if (morning && row) {
      sessions = [{ id: morning.runId, date, type: row.type, typeLabel: row.typeLabel, title: morning.title, sub: `${row.typeLabel} · ${morning.km} km`,
        distanceKm: morning.km, done: true, runId: morning.runId, watch: null, detail: null }];
      doneKm += morning.km; doneN += 1; plannedN += 1;
    } else if (run) {
      sessions = [{ id: run.id, date, type: run.type, typeLabel: run.typeLabel, title: run.title, sub: `${run.typeLabel} · ${run.totalKm} km`,
        distanceKm: run.totalKm, done: true, runId: run.id, watch: null, detail: null }];
      doneKm += run.totalKm; doneN += 1; plannedN += 1;
    } else if (row) {
      const planned = planSession(row, plan.basis, watchFor(plan, date), past);
      // Not feeling 100%, as the server offers it (the same rule as Today's card): a session on the watch's calendar, today or
      // later, not a race. Only Today's own session stands out, on a back-off day; a session's screen never does.
      const s = !past && row.type !== 'race' && planned.watch?.state === 'on_watch'
        ? { ...planned, scheduleId: sampleScheduleId(date), not100: { prominent: false } } : planned;
      sessions = [coach && s.detail && COACH_NOTES[row.type] ? { ...s, detail: { ...s.detail, coachNote: COACH_NOTES[row.type] } } : s];
      plannedN += 1;
      if (past) { doneKm += row.km; doneN += 1; }
    } else {
      sessions = [rest(date, past)];
    }
    return { date, dow: DAYS[i].toUpperCase(), day: parseDate(date).d, today: date === today, sessions };
  });
  const n = week?.n ?? 0;
  // The title is the plan model's, as the server's is its plan frame's: "Week 7 of 20 · Build", "Before your plan".
  const title = weekTitle(planModel(plan.summary, today), monday);
  const plannedKm = Math.max(Math.round(doneKm), week ? Math.round(week.km) : 0);
  return { start: monday, number: n, title, summary: `${weekRangeWords(monday)} · ${Math.round(doneKm)} of ${plannedKm} km · ${doneN} of ${plannedN} done`, days };
}

function blockView(plan: SamplePlan, today: string): BlockVM {
  const s = plan.summary;
  const week = weekAt(plan, today);
  const model = planModel(s, today);
  // The block as the server writes it: a phase's `focus` is its one line of purpose (never its name again).
  const phases: Phase[] = model.phases.map((p) => ({ name: p.name, from: p.from, to: p.to, starts: p.starts, ends: p.ends, kmLow: p.kmLow, kmHigh: p.kmHigh, focus: p.purpose ?? '', purpose: p.purpose }));
  return {
    title: `${s.weeks} weeks to ${plan.race.name}`,
    raceDate: s.raceDay ?? '',
    totalWeeks: s.weeks,
    currentWeek: s.currentWeek,
    phases,
    now: s.currentWeek ? `Week ${s.currentWeek} of ${s.weeks} · ${Math.round(week!.km)} km` : `Starts ${s.startLabel}`,
    peak: peakText(model) ?? '',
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

/** The prediction trend: seven points over the last twelve weeks, ending on today's prediction. */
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

export function samplePlanVM(today: string, coach: boolean): PlanVM {
  const plan = samplePlan(today);
  const this_ = mondayOf(today);
  const s = plan.summary;
  return {
    today,
    currentWeek: this_,
    basis: plan.basis,
    weeks: [-1, 0, 1, 2, 3].map((i) => weekView(plan, addDays(this_, 7 * i), today, coach)),
    block: blockView(plan, today),
    trends: {
      load: { weeks: loadWeeks(plan, today), caption: 'Weekly load: what you ran, then what’s planned, against each week’s own band.', warning: null },
      prediction: s.predictedSeconds != null ? {
        race: plan.race.name, today: finishTime(s.predictedSeconds), todaySeconds: s.predictedSeconds,
        target: s.target, targetSeconds: s.targetSeconds, basis: s.basis ?? '',
      } : null,
      trend: trendOf(plan, today),
    },
    plan: s,
  };
}


/**
 * GET /plan/week for the sample runner: `count` consecutive weeks from the Monday of `start`, each worked out by the same
 * function as a week of the window (weekView), so a week fetched on demand is the week the window would have drawn. A
 * week before week 1 or after the race week has no days, as the server answers.
 */
export function sampleWeekReply(today: string, coach: boolean, start: string, count: number): WeekReply {
  const plan = samplePlan(today);
  const model = planModel(plan.summary, today);
  const first = mondayOf(start);
  const requested = Array.from({ length: Math.max(1, Math.min(4, count)) }, (_, i) => addDays(first, 7 * i));
  const weeks = requested.map((monday) => {
    const week = weekView(plan, monday, today, coach);
    return weekNumberOf(model, monday) === 0 ? { ...week, days: [], summary: '', status: 'outside_plan' as const } : { ...week, status: 'ok' as const };
  });
  return { today, currentWeek: mondayOf(today), requested, weeks };
}

/**
 * The week the sample's Plan tab opens on, for the browser checks (fixture mode only): `?week=19` is week 19 of the sample plan,
 * a week outside the window, so the check opens on a week fetched on demand. Null when not asked, or not sample data.
 */
export function sampleShownWeek(vm: PlanVM): string | null {
  const query = (globalThis as { location?: { search?: string } }).location?.search ?? '';
  const n = Number(new URLSearchParams(query).get('week'));
  if (!(n >= 1) || !vm.plan) return null;
  return n <= vm.plan.weeks ? addDays(vm.plan.start, 7 * (n - 1)) : null;
}
