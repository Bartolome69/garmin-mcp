// Progress's data: GET /app/api/v1/progress (the web app reads the same answer), which is the plan payload with the
// `progress` extras the runner's data supports, and the last 12 weeks of runs. A server from before Dec 29 has no such
// route (404): then the plan and the runs list are read as they were, and Progress shows the sections it did.
// With sample data: the sample plan, the sample's synthetic extras (progress.fixture.json) and a
// synthetic 12-week run history, all dated from the device's day. Nothing here reaches a real
// server's numbers: with a token, what the server sends is what is shown.
import { getJson } from '../../api/client';
import { ApiError } from '../../api/errors';
import { sampleData } from '../../data/sample';
import { localToday, mondayOf } from '../../data/today';
import { addDays, shortDate } from '../../domain/format';
import { harnessAnswer } from '../../ui/simInsets';
import type { RunListItem } from '../run/source';
import { samplePlanVM } from '../sample/planVM';
import { sampleRuns } from '../sample/runs';
import { planModel } from '../plan/planModel';
import FIXTURE from './progress.fixture.json';
import type { DriftRow, LongWeek, PlanWithProgress, ProgressExtras } from './model';
import { monthOf } from './model';
import type { EffortRun } from './tiles';
import type { DatedRun } from './volume';

/** missing: "plan" or "runs" when the server couldn't read that one this time. Absent from an answer kept by an older app. */
export type ProgressData = { plan: PlanWithProgress | null; runs: DatedRun[]; missing?: string[]; deeper?: unknown };

/** The answer as the model reads it, whatever sent or kept it: an older app's `{ plan, runs }` on the phone, or a reply short of a part. */
export function progressData(raw: Partial<ProgressData> | null | undefined): ProgressData {
  const missing = Array.isArray(raw?.missing) ? raw.missing.filter((m) => typeof m === 'string') : [];
  return { plan: raw?.plan ?? null, runs: Array.isArray(raw?.runs) ? raw.runs : [], ...(missing.length ? { missing } : {}), ...(raw?.deeper ? { deeper: raw.deeper } : {}) };
}

export function progressSource(coach: boolean): () => Promise<ProgressData> {
  return async () => {
    if (sampleData()) return harnessAnswer<ProgressData>('progress', true) ?? sampleProgress(localToday(), coach);
    try {
      return progressData(await getJson<ProgressData>(`/app/api/v1/progress${coach ? '?coach=1' : ''}`));
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) throw err;
    }
    const [plan, runs] = await Promise.allSettled([
      getJson<PlanWithProgress>(`/app/api/v1/plan${coach ? '?coach=1' : ''}`),
      getJson<(RunListItem & { date?: string | null })[]>('/app/api/v1/runs'),
    ]);
    if (plan.status === 'rejected') throw plan.reason;
    // The runs list is extra: without it the plan's sections still show (the volume and longest run are left out).
    return progressData({ plan: plan.value, runs: runs.status === 'fulfilled' ? runs.value : [] });
  };
}

// -- sample data ----------------------------------------------------------------------------------------------------

type Offset = { w: number; d: number };
type RawSet = {
  backfill?: ProgressExtras['backfill'];
  raceEstimate: NonNullable<ProgressExtras['raceEstimate']>;
  bestSession: { paceSeconds: number; title: string } & Offset;
  recap: { text: string };
  fitness: {
    easy?: { hr: number; easyShare: number; paces: number[] };
    quality?: { kinds: { key: string; label: string; reps: [number, number][] }[] };
    long?: { drift: number[] };
  };
  records: ({ title: string; value: string; week?: boolean } & Offset)[];
};
const RAW = FIXTURE as unknown as { historyKm: number[]; during: RawSet; first: RawSet };

/** A run's share of its week in the synthetic history: Tuesday, Wednesday, Thursday and the Sunday long run. */
const SPLIT: [number, number][] = [[1, 0.22], [2, 0.2], [3, 0.22], [6, 0.36]];

/** The synthetic runs' effort, made up for the sample (Progress's tiles): type, pace (s/km), heart rate, zone shares. */
const EFFORT: Record<number, { type: string; pace: number; hr: number; zones: number[] }> = {
  1: { type: 'easy', pace: 345, hr: 140, zones: [0.4, 0.55, 0.05, 0, 0] },
  2: { type: 'intervals', pace: 300, hr: 156, zones: [0.3, 0.25, 0.2, 0.22, 0.03] },
  3: { type: 'easy', pace: 342, hr: 141, zones: [0.38, 0.57, 0.05, 0, 0] },
  6: { type: 'long', pace: 350, hr: 143, zones: [0.3, 0.65, 0.05, 0, 0] },
};

/** Twelve weeks of synthetic runs ending today: eleven past weeks from historyKm, then this week's sample runs so far. */
export function sampleHistory(today: string): EffortRun[] {
  const monday = mondayOf(today);
  const out: EffortRun[] = [];
  RAW.historyKm.forEach((km, i) => {
    const start = addDays(monday, -7 * (RAW.historyKm.length - i));
    for (const [d, share] of SPLIT) {
      const date = addDays(start, d);
      const totalKm = Math.round(km * share * 10) / 10;
      const e = EFFORT[d];
      // Pace a touch quicker each week at the same heart rate: the sample's fitness building.
      const seconds = Math.round(totalKm * (e.pace + (RAW.historyKm.length - i) * 3));
      out.push({ id: `history-${date}`, date, totalKm, title: d === 6 ? 'Long run' : 'Run', type: e.type, seconds, avgHr: e.hr,
        zones: e.zones.map((z) => Math.round(z * seconds)) });
    }
  });
  for (const r of Object.values(sampleRuns(today))) {
    if (r.date >= monday && r.date <= today) out.push({ id: r.id, date: r.date, totalKm: r.totalKm, when: r.when, title: r.title });
  }
  return out.sort((a, b) => (a.date! < b.date! ? 1 : -1));
}

/**
 * The sample's Progress. `withModel`: also send the race estimate of Daash's own model (its shape is typed for the model the owner
 * will define; no server has it), for the tests of that card only. The sample shows what the app shows today: Garmin's estimate.
 */
export function sampleProgress(today: string, coach: boolean, { withModel = false }: { withModel?: boolean } = {}): ProgressData {
  const plan = samplePlanVM(today, coach);
  const runs = sampleHistory(today);
  const model = plan.plan ? planModel(plan.plan, today) : null;
  const raw = model?.state === 'before' ? RAW.first : RAW.during;
  const monday = mondayOf(today);
  const at = (o: Offset) => addDays(monday, 7 * o.w + o.d);
  const weeksBack = (n: number, i: number) => addDays(monday, -7 * (n - 1 - i));
  const f = raw.fitness;

  let long: { weeks: LongWeek[]; peak: { low: number; high: number; from: number; to: number } | null; drift: DriftRow[] } | null = null;
  if (f.long && model && model.weekList.length) {
    // Planned long run: a third of the week's planned kilometres; the run long run: that week's Sunday in the history.
    const sundays = new Map(runs.filter((r) => r.title === 'Long run').map((r) => [mondayOf(r.date!), r.totalKm]));
    const weeks: LongWeek[] = model.weekList.map((w) => ({
      n: w.n, plannedKm: w.km != null ? Math.round(w.km / 3) : null, km: w.start < monday ? sundays.get(w.start) ?? null : null,
    }));
    // The peak: the plan's peak week and the weeks either side of it (the plan model's peak, never another).
    const pw = model.peakWeek;
    const near = pw ? weeks.filter((w) => Math.abs(w.n - pw) <= 1 && w.plannedKm != null) : [];
    const most = Math.max(0, ...near.map((w) => w.plannedKm!));
    const peakWeeks = near.filter((w) => w.plannedKm! >= most - 3).map((w) => w.n);
    const peakKm = weeks.filter((w) => peakWeeks.includes(w.n)).map((w) => w.plannedKm!);
    const done = runs.filter((r) => r.title === 'Long run').slice(0, f.long.drift.length);
    long = {
      weeks,
      peak: peakWeeks.length ? { low: Math.min(...peakKm), high: Math.max(...peakKm), from: peakWeeks[0], to: peakWeeks[peakWeeks.length - 1] } : null,
      // Newest first, as the fixture lists the drift.
      drift: done.map((r, i) => ({ date: r.date!, km: r.totalKm, bpm: f.long!.drift[i] })),
    };
  }

  const extras: ProgressExtras = {
    backfill: raw.backfill ?? null,
    raceEstimate: withModel ? raw.raceEstimate : null,
    bestSession: { paceSeconds: raw.bestSession.paceSeconds, title: raw.bestSession.title, date: at(raw.bestSession) },
    recap: { month: monthOf(addDays(monday, -28)), text: raw.recap.text },
    fitness: {
      easy: f.easy ? { hr: f.easy.hr, easyShare: f.easy.easyShare, points: f.easy.paces.map((p, i) => ({ date: weeksBack(f.easy!.paces.length, i), paceSeconds: p })) } : null,
      quality: f.quality ? { kinds: f.quality.kinds.map((k) => ({ key: k.key, label: k.label,
        points: k.reps.map(([pace, hr], i) => ({ date: addDays(weeksBack(k.reps.length, i), 2), paceSeconds: pace, hr })) })) } : null,
      long,
    },
    records: raw.records.map((r) => ({ title: r.title, value: r.value, date: at(r), when: r.week ? `Week of ${shortDate(at(r))}` : null })),
  };
  // The plan's longest long run (the server's longRun): made up for the sample, at the sample plan's peak week.
  const longRun = plan.plan ? { km: 32, week: plan.plan.peakWeek ?? plan.plan.weeks, date: today } : null;
  return { plan: { ...plan, progress: extras, longRun }, runs };
}
