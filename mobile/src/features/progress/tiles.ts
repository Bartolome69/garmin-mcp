// Progress's macro tiles (Dec 22): your average run, easy / hard, long run share. They replace This week and Sessions,
// which Plan already shows. Each is worked out on the phone from the runs list (GET /app/api/v1/runs), whose rows carry
// the run's moving seconds, average heart rate and time in each heart-rate zone when the source has them (additive:
// an older server sends none, and then only what can be read from distance and type is drawn).
//
// The rules were tried on 12 weeks of a real runner's Garmin runs before they were written (Dec 21):
//   - Average run: every run's pace and heart rate over the last 4 finished weeks against the 4 before. Both move with
//     the mix of sessions (a race week reads "faster"), so the arrow that is coloured is pace per heartbeat, which
//     cancels most of the mix; it is called up or down only past 3% (it wandered up to 3% on its own).
//   - Easy / hard: by heart-rate zone only. Splits by session type or average heart rate came out 20 points lower for
//     the same weeks (a whole interval session counted as hard), so without zones the tile counts hard sessions instead.
//   - Long run share: race weeks are left out (a half marathon is most of its week), and the line where it turns amber
//     moves with how many runs a week there are (40% at 5 or more, 45% at 4, 50% at 3 or fewer).
import { mondayOf } from '../../data/today';
import { addDays } from '../../domain/format';
import { hasDate, lastMondays, type DatedRun } from './volume';

/** A run as the tiles read it: the runs list's row with the fields a server may add. */
export type EffortRun = DatedRun & { type?: string | null; duration?: string | null; seconds?: number | null; avgHr?: number | null; zones?: number[] | null };

export type TileTone = 'text' | 'good' | 'warn';

/** The average run: pace (seconds per km), heart rate, and the change on the 4 weeks before. */
export type AvgRunVM = {
  paceKm: number;
  hr: number | null;
  runs: number;
  /** Against the 4 weeks before: seconds per km (negative = quicker) and beats per minute. Null without enough runs. */
  diff: { paceS: number; hr: number | null } | null;
  /** Pace per heartbeat, rolling 4 weeks, one point a finished week (oldest first). Empty without heart rate. */
  trend: number[];
  /** Pace per heartbeat against the 4 weeks before, as a fraction (0.04 = 4% more). */
  change: number | null;
  tone: TileTone;
  note: string | null;
};

export type SplitVM =
  | { kind: 'zones'; easy: number; mid: number; hard: number; tone: TileTone; note: string }
  | { kind: 'sessions'; perWeek: number; weeks: number[]; /** Their Mondays. */ starts: string[]; note: string };

/** start: its Monday. longKm of km: the longest run and the whole week. */
export type ShareWeek = { start: string; share: number | null; race: boolean; longKm: number; km: number };
export type ShareVM = { pct: number; perWeek: number; limit: number; weeks: ShareWeek[]; tone: TileTone; note: string };

export const WEEKS = 4;
export const MIN_RUNS = 3;
/** Pace per heartbeat has to move this much before the tile calls it up or down. */
export const EFFICIENCY_STEP = 0.03;
/** Heart rate has to cover this share of the running time for the average to stand. */
const HR_COVER = 0.7;
/** Zones have to cover this share of the running time for the split to stand. */
const ZONE_COVER = 0.8;
export const EASY_FLOOR = 70;
const HARD_TYPES = new Set(['tempo', 'intervals', 'race']);
/** Runs shorter than this don't count towards runs a week (a warm-up jog saved on its own). */
const SHORT_KM = 3;

const finished = (today: string, n: number): string[] => lastMondays(addDays(mondayOf(today), -7), n);
const inWeeks = (runs: readonly EffortRun[], mondays: readonly string[]): EffortRun[] => {
  const set = new Set(mondays);
  return runs.filter((r) => hasDate(r) && set.has(mondayOf(r.date)));
};
const timed = (r: EffortRun): r is EffortRun & { seconds: number } => typeof r.seconds === 'number' && r.seconds > 0 && r.totalKm > 0;

type Agg = { km: number; sec: number; hr: number | null; n: number };
function aggregate(runs: readonly EffortRun[]): Agg {
  const rs = runs.filter(timed);
  const km = rs.reduce((a, r) => a + r.totalKm, 0);
  const sec = rs.reduce((a, r) => a + r.seconds, 0);
  const withHr = rs.filter((r) => typeof r.avgHr === 'number' && r.avgHr > 0);
  const hrSec = withHr.reduce((a, r) => a + r.seconds, 0);
  const hr = sec > 0 && hrSec >= HR_COVER * sec ? withHr.reduce((a, r) => a + r.avgHr! * r.seconds, 0) / hrSec : null;
  return { km, sec, hr, n: rs.length };
}
/** Metres a minute per beat: pace per heartbeat. */
const perBeat = (a: Agg): number | null => (a.hr && a.sec ? (a.km * 1000) / (a.sec / 60) / a.hr : null);

export function avgRun(runs: readonly EffortRun[], today: string): AvgRunVM | null {
  const weeks = finished(today, WEEKS * 3); // 12 finished weeks: enough for 8 rolling points and the 4 before
  const now = aggregate(inWeeks(runs, weeks.slice(-WEEKS)));
  if (now.n < MIN_RUNS) return null;
  const before = aggregate(inWeeks(runs, weeks.slice(-2 * WEEKS, -WEEKS)));
  const paceKm = now.sec / now.km;
  const compare = before.n >= MIN_RUNS;
  const diff = compare ? { paceS: Math.round(paceKm - before.sec / before.km), hr: now.hr != null && before.hr != null ? Math.round(now.hr - before.hr) : null } : null;
  const trend: number[] = [];
  if (now.hr != null) {
    for (let end = WEEKS; end <= weeks.length; end++) {
      const e = perBeat(aggregate(inWeeks(runs, weeks.slice(end - WEEKS, end))));
      if (e != null) trend.push(Math.round(e * 1000) / 1000);
    }
  }
  const a = perBeat(now);
  const b = compare ? perBeat(before) : null;
  const change = a != null && b != null ? a / b - 1 : null;
  const tone: TileTone = change == null ? 'text' : change >= EFFICIENCY_STEP ? 'good' : change <= -EFFICIENCY_STEP ? 'warn' : 'text';
  const pct = change == null ? 0 : Math.round(Math.abs(change) * 100);
  const note = change == null ? (now.hr == null ? 'Pace only: no heart rate on most runs.' : null)
    : tone === 'good' ? `${pct}% more pace per heartbeat`
      : tone === 'warn' ? `${pct}% less pace per heartbeat. Tired, ill or hot weather?`
        : 'Steady pace per heartbeat';
  return { paceKm, hr: now.hr != null ? Math.round(now.hr) : null, runs: now.n, diff, trend: trend.length > 1 ? trend : [], change, tone, note };
}

export function easyHard(runs: readonly EffortRun[], today: string): SplitVM | null {
  const weeks = finished(today, WEEKS);
  const rs = inWeeks(runs, weeks);
  if (rs.length < MIN_RUNS) return null;
  const runSec = rs.filter(timed).reduce((a, r) => a + r.seconds, 0);
  const zoned = rs.filter((r) => Array.isArray(r.zones) && r.zones.length === 5);
  const z = [0, 1, 2, 3, 4].map((i) => zoned.reduce((a, r) => a + (r.zones![i] || 0), 0));
  const total = z.reduce((a, b) => a + b, 0);
  if (total > 0 && runSec > 0 && total >= ZONE_COVER * runSec) {
    const easy = Math.round((100 * (z[0] + z[1])) / total);
    const hard = Math.round((100 * (z[3] + z[4])) / total);
    const low = easy < EASY_FLOOR;
    return { kind: 'zones', easy, mid: Math.max(0, 100 - easy - hard), hard, tone: low ? 'warn' : 'text',
      note: low ? `Under ${EASY_FLOOR}% easy. Most runs should feel easy.` : 'By heart rate zone. Aim: about 80 / 20' };
  }
  if (!rs.some((r) => r.type)) return null;
  const per = weeks.map((m) => inWeeks(rs, [m]).filter((r) => HARD_TYPES.has(String(r.type))).length);
  return { kind: 'sessions', perWeek: Math.round((per.reduce((a, b) => a + b, 0) / WEEKS) * 2) / 2, weeks: per, starts: weeks,
    note: total > 0 ? 'Zones on too few runs for an 80 / 20 split' : 'No heart rate zones, so no 80 / 20 split' };
}

export const shareLimit = (perWeek: number): number => (perWeek >= 5 ? 40 : perWeek === 4 ? 45 : 50);

export function longShare(runs: readonly EffortRun[], today: string): ShareVM | null {
  const weeks = finished(today, WEEKS);
  const rows = weeks.map((m) => {
    const rs = inWeeks(runs, [m]);
    const km = rs.reduce((a, r) => a + r.totalKm, 0);
    if (!rs.length || km <= 0) return { start: m, share: null, race: false, runs: 0, longKm: 0, km: 0 };
    const longest = rs.reduce((a, r) => (r.totalKm > a.totalKm ? r : a));
    return { start: m, longKm: longest.totalKm, km, share: longest.totalKm / km, race: longest.type === 'race', runs: rs.filter((r) => r.totalKm >= SHORT_KM).length };
  });
  const kept = rows.filter((w) => w.share != null && !w.race);
  if (kept.length < 2) return null;
  const share = kept.reduce((a, w) => a + w.share!, 0) / kept.length;
  const perWeek = Math.round(kept.reduce((a, w) => a + w.runs, 0) / kept.length);
  const limit = shareLimit(perWeek);
  const pct = Math.round(share * 100);
  const high = pct > limit;
  const runsWord = `${perWeek} ${perWeek === 1 ? 'run' : 'runs'} a week`;
  const raced = rows.some((w) => w.race);
  const note = [high ? `High for ${runsWord}. Above ${limit}% one run carries too much of the week.` : `In range for ${runsWord}`,
    raced ? 'Race week left out.' : null].filter(Boolean).join('. ').replace('..', '.');
  return { pct, perWeek, limit, weeks: rows.map(({ start, share: s, race, longKm, km }) => ({ start, share: s, race, longKm, km })), tone: high ? 'warn' : 'text', note };
}

/** "vs the 4 weeks before: 2 s/km quicker, 1 bpm lower", in the runner's unit (perUnit: seconds per km -> per mile). */
export function diffWords(diff: NonNullable<AvgRunVM['diff']>, miles: boolean): string {
  const s = Math.round(Math.abs(diff.paceS) * (miles ? 1.609344 : 1));
  const unit = miles ? 's/mi' : 's/km';
  const pace = s === 0 ? 'same pace' : `${s} ${unit} ${diff.paceS < 0 ? 'quicker' : 'slower'}`;
  const hr = diff.hr == null ? null : diff.hr === 0 ? 'same heart rate' : `${Math.abs(diff.hr)} bpm ${diff.hr < 0 ? 'lower' : 'higher'}`;
  return `vs the 4 weeks before: ${[pace, hr].filter(Boolean).join(', ')}`;
}
