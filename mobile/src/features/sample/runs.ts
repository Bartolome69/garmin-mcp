// The sample runner's recorded runs, in two parts.
//
// The week's runs (what Today's strip and Plan's done rows list, and Activities): the post-run
// engine's output for the persona (runs.fixture.json, written by scripts/domain_fixtures.py),
// moved into the device's own week so "Wed 25 Nov" is this week's Wednesday and a run's id carries
// its real date.
//
// Run Detail's analysis for them: the five synthetic runs the server's run analysis wrote
// (runDetail.fixture.json, scripts/run_detail_fixtures.py: a Sharpener 4 × 1 km, a threshold
// 3 × 3 km, an easy run, a run that stopped short, a run with no heart rate). A sample week's
// intervals run opens as the Sharpener and its easy runs as the easy run, on the day and at the
// time the list says; `fixture-<name>` opens one of the five exactly as the server wrote it.
//
// Known gap, sample data only: the persona's week (Plan, Today, the list rows, the sample Coach's
// scripted reply about a run) is built on a 6 × 800 m session, which the engine fixture owns and
// the app must not edit. So a sample intervals run lists as 6 × 800 m, opens as the 4 × 1 km
// Sharpener, and the sample Coach's reply to "Ask the coach" there still reads the persona's six
// reps. A live server has one analysis for all of them.
import type { RunDetail } from '../run/model';
import DETAILS from '../run/runDetail.fixture.json';
import FIXTURE from '../run/runs.fixture.json';
import type { SessionType } from '../today/model';
import { dayDate } from '../../domain/format';
import { rebase } from './rebase';

/** A run as the post-run engine's fixture lists it: what the week strip, Plan, Activities and the sample Coach read. */
export type RawRun = {
  id: string;
  sessionId: string | null;
  date: string;
  when: string;
  type: SessionType;
  typeLabel: string;
  title: string;
  totalKm: number;
  duration: string;
  series: { km: number[]; hr: (number | null)[] };
  laps: { kind: string; label: string; fromKm: number; toKm: number }[];
};

const RAW = FIXTURE as unknown as { _anchor: string; cases: Record<string, RawRun> };
const ANALYSES = DETAILS as unknown as { _anchor: string; cases: Record<string, RunDetail>; takes: Record<string, string | null> };

const memo = new Map<string, Record<string, RawRun>>();

/** The sample's runs by id, dated for the week of `today`. */
export function sampleRuns(today: string): Record<string, RawRun> {
  let cases = memo.get(today);
  if (!cases) {
    cases = rebase(RAW.cases, RAW._anchor, today);
    memo.set(today, cases);
  }
  return cases;
}

/** The runs with their dates as the engine wrote them (anchored), for the charts and series, which hold none. */
export const rawRuns = (): Record<string, RawRun> => RAW.cases;

/** The sample run of a type in `today`'s week (the one Wednesday's intervals, say), or null. */
export function sampleRunOf(today: string, type: RawRun['type']): RawRun | null {
  return Object.values(sampleRuns(today)).find((r) => r.type === type) ?? null;
}

/** The five runs the server's analysis wrote, as it wrote them (their own dates), by name. */
export const analysedRuns = (): Record<string, RunDetail> => ANALYSES.cases;

// Which analysed run each of the week's run types opens as.
const OPENS_AS: Partial<Record<SessionType, string>> = { intervals: 'sharpener_4x1km', easy: 'easy_run' };

const swap = (v: unknown, from: string, to: string): unknown => {
  if (typeof v === 'string') return v.split(from).join(to);
  if (Array.isArray(v)) return v.map((x) => swap(x, from, to));
  if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v as Record<string, unknown>).map(([k, x]) => [k, swap(x, from, to)]));
  return v;
};

/** "Tue 1 Dec" from "Tue 1 Dec · 07:10". */
const dayOf = (when?: string): string => (when ?? '').split(' · ')[0];

// This morning's run, on an easy day of the sample plan (Today's Done today card): the easy run's analysis,
// moved to today at this time. Sample data only; the week strip and the Plan tab mark today done with it.
// Known gap: Activities doesn't list it (it reads the week's runs above).
const MORNING_TIME = '06:40';
export const morningId = (today: string): string => `${today}-morning`;

/**
 * The morning run's analysis: the easy run's, run on for a last part-kilometre (synthetic, sample data
 * only), so the splits drawer shows a part-km the way the server writes one (analysis.py: "0.7", its time,
 * its pace, partial). Its totals say the same: 8.7 km in 46:16, 5:19 /km on average.
 */
export function morningAnalysis(): RunDetail {
  const easy = ANALYSES.cases.easy_run;
  const extra = { km: '0.7', time: '3:36', seconds: 216, pace: '5:08', hr: 143, partial: true as const };
  const seconds = ((easy as RunDetail & { seconds?: number }).seconds ?? 2560) + extra.seconds;
  const km = 8.7;
  const pace = Math.round(seconds / km);
  const stat = (l: string, v: string) => easy.stats.map((x) => (x.l === l ? { ...x, v } : x));
  let stats = stat('km', km.toFixed(1));
  stats = stats.map((x) => (x.l === 'time' ? { ...x, v: `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}` } : x));
  stats = stats.map((x) => (x.l === '/km avg' ? { ...x, v: `${Math.floor(pace / 60)}:${String(pace % 60).padStart(2, '0')}` } : x));
  const paceText = `${Math.floor(pace / 60)}:${String(pace % 60).padStart(2, '0')}`;
  // The comparison card says this run's own figures (the fixture's were for the whole-km run).
  const trend = easy.easy_trend && {
    ...easy.easy_trend,
    text: `Today's ${km.toFixed(1)} km: ${paceText} at 137 bpm. Your 4 easy runs 3 to 7 weeks ago averaged 5:25 at 142 bpm: ${325 - pace} s/km quicker, for a lower heart rate.`,
  };
  return { ...easy, km, stats, easy_trend: trend, splits: [...(easy.splits ?? []), extra], ...({ seconds } as object) } as RunDetail;
}

/** Today's Done today card for the sample's morning run: the analysis's own name and numbers. */
export function sampleMorningRun(today: string): { runId: string; time: string; title: string; summary: string; km: number } {
  const easy = morningAnalysis();
  const pace = easy.stats.find((s) => s.l === '/km avg')?.v;
  const km = easy.km ?? 0;
  return {
    runId: morningId(today), time: MORNING_TIME, title: easy.name, km,
    summary: pace ? `${km.toFixed(1)} km at ${pace}\u00a0/km` : `${km.toFixed(1)} km`,
  };
}

const details = new Map<string, RunDetail | null>();

/**
 * Run Detail's analysis for a sample run id, or null when the sample has none. The sample server
 * has the Coach on, so the run carries the question Ask the coach starts; the screen still shows
 * that button only with the Coach switch on.
 */
export function sampleRunDetail(today: string, id: string): RunDetail | null {
  const memoKey = `${today}|${id}`;
  if (details.has(memoKey)) return details.get(memoKey)!;
  const named = /^fixture-(.+)$/.exec(id)?.[1];
  let detail: RunDetail | null = null;
  let take: string | null | undefined;
  if (named && ANALYSES.cases[named]) {
    detail = ANALYSES.cases[named];
    take = ANALYSES.takes[named];
  } else if (id === morningId(today)) {
    // This morning's easy run (Today's Done today card): the easy run's analysis, on today.
    const moved = rebase(morningAnalysis(), ANALYSES._anchor, today);
    const when = `${dayDate(today)} · ${MORNING_TIME}`;
    detail = { ...(swap(moved, dayOf(moved.when), dayDate(today)) as RunDetail), when, date: today };
    take = ANALYSES.takes.easy_run;
  } else {
    const row = sampleRuns(today)[id];
    const key = row ? OPENS_AS[row.type] : undefined;
    if (row && key) {
      const moved = rebase(ANALYSES.cases[key], ANALYSES._anchor, today);
      // The day and time the list says, wherever the analysed run was.
      detail = { ...(swap(moved, dayOf(moved.when), dayOf(row.when)) as RunDetail), when: row.when, date: row.date };
      take = ANALYSES.takes[key];
    }
  }
  if (detail) {
    detail = { ...detail, take: take ?? undefined, coach: { text: `How did my run on ${dayOf(detail.when)} (${detail.name}) go against the plan?`, context: { activity_id: detail.activity_id, date: detail.date } } };
  }
  details.set(memoKey, detail);
  return detail;
}

