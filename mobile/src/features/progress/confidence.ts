// Goal confidence: the server's answer (GET /app/api/v1/confidence), the same words the web app draws.
// The score is a readiness score from recent training, not a chance of hitting the time.
import { daysBetween, localToday } from '../../data/today';
import { addDays, shortDate } from '../../domain/format';
import { sampleRace } from '../sample/race';

export type ConfidenceLevel = 'on_track' | 'building' | 'behind';

export type ConfidenceFactor = {
  key: string;
  title: string;
  level?: ConfidenceLevel;
  label?: string;
  tone: 'good' | 'warn' | 'muted';
  line: string;
  score: number;
};

export type ConfidenceTrend = { line: string; weeks: { week: string; seconds: number; low: number; high: number; said: string }[] };

/** This week against seven days ago, worked out by the server from the same runs. `way` is which way it moved readiness. */
export type ConfidenceChange = {
  line: string;
  score_line: string | null;
  week: string;
  reasons: { key: string; title: string; way: 'up' | 'down' | 'same'; label: string; text: string }[];
};

/** Whether the estimate feels right to them, asked under it. The words are the server's; `said` is their answer, if any. */
export type ConfidenceFeel = {
  question: string;
  options: { key: string; label: string }[];
  said: string | null;
  why: string | null;
  why_label: string;
  why_max: number;
  note: string;
};

/** What Free sees of the rest: their gap and the first thing that would help, whole, then the other parts' headings and what is there. */
export type ConfidenceTeaser = {
  gap_line: string | null;
  first_title: string;
  first: { text: string; why: string } | null;
  hook: string;
  locked: { key: string; title: string; hook: string }[];
};

/** An answer without a version is the old one: from before an update, or for an account the new one isn't on for. It is drawn as it was. */
export type ConfidenceAnswer = {
  state: 'ok' | 'insufficient' | 'no_goal' | 'no_distance' | 'finished' | 'ultra';
  version?: number;
  race: {
    name: string; date: string; date_said: string; km: number | null; distance: string | null; target: string | null;
    target_seconds?: number | null; days_left?: number; weeks_said?: string;
  } | null;
  goal?: { status: 'ok' | 'missing' | 'unreadable' | 'finish_only'; said: string | null; note: string | null } | null;
  score: number | null;
  score_said: string | null;
  band: string;
  band_said: string;
  headline: string;
  honest: string;
  estimate: { seconds: number; low: number; high: number; said: string; range_said: string; from?: string } | null;
  gap?: { seconds: number; said: string; kind: string; line: string } | null;
  garmin: { seconds: number; said: string; line: string } | null;
  factors: ConfidenceFactor[];
  actions?: { key: string; text: string; why: string | null }[];
  next_step: string | null;
  typical?: { line: string } | null;
  past_line?: string | null;
  data_note?: string | null;
  change?: ConfidenceChange | null;
  feel?: ConfidenceFeel | null;
  trend?: ConfidenceTrend | null;
  /** No trend yet: when there will be one. */
  trend_wait?: string | null;
  /** Free, where Daash Pro has the rest: only the teaser is sent, never what it stands for. */
  locked?: boolean;
  teaser?: ConfidenceTeaser | null;
  result?: { line: string } | null;
  how: string;
  targets_from?: string | null;
  sources?: { title: string; url: string }[];
  import_history?: string | null;
  can_target?: boolean;
  finish_only: boolean;
  set_target: string | null;
  /** No race ahead, and the plan builder is on for this account: the screen offers it. */
  build?: boolean;
};

/** Sample words for the sample account. Synthetic, like the rest of Progress's sample. The race date follows the device's day. */
export function sampleConfidence(today = localToday()): ConfidenceAnswer {
  const race = sampleRace(today);
  const days = Math.max(0, daysBetween(today, race.date));
  const weeks = days >= 14 ? `${Math.floor(days / 7)} weeks` : `${days} day${days === 1 ? '' : 's'}`;
  const said = days ? `with ${weeks} to go` : 'today';
  const week = (back: number, seconds: number, words: string) => ({ week: addDays(today, -7 * back), seconds, low: seconds - 380, high: seconds + 400, said: words });
  return {
    state: 'ok',
    version: 3,
    race: { name: race.name, date: race.date, date_said: shortDate(race.date), km: race.km, distance: 'Marathon', target: race.target, target_seconds: 11700, days_left: days, weeks_said: said },
    goal: { status: 'ok', said: race.target, note: null },
    score: 82,
    score_said: '82',
    band: 'on_track',
    band_said: 'On track',
    headline: `Your training supports your ${race.target} goal for ${race.name}.`,
    honest: 'This is a readiness score from your recent training, not a chance of hitting the time.',
    estimate: { seconds: 11760, low: 11380, high: 12160, said: '3:16', range_said: '3:10–3:23', from: 'From your recent races and race-pace efforts' },
    gap: { seconds: 60, said: '1 minute', kind: 'close', line: `1 minute to find, ${said}.` },
    garmin: null,
    factors: [
      { key: 'pace', title: 'Race pace', level: 'on_track', label: 'On track', tone: 'good', line: `Your training points to about 3:16 today, close to your ${race.target} goal.`, score: 86 },
      { key: 'endurance', title: 'Long runs', level: 'on_track', label: 'On track', tone: 'good', line: 'Longest run 26 km in the last 8 weeks, with 4 runs of at least 20 km. The longest is typically 27 to 32 km for 3:15.', score: 80 },
      { key: 'volume', title: 'Weekly distance', level: 'building', label: 'Building', tone: 'muted', line: 'About 48 km a week lately. Typical for 3:15 is 50 to 78 km in the main weeks.', score: 66 },
    ],
    actions: [
      { key: 'long', text: 'Take the long run to 28 km, then add about 2 km most weeks.', why: 'Your longest in the last four weeks is 26 km.' },
      { key: 'volume', text: 'Run about 53 km a week, up from 48 km, on easy runs.', why: 'Add about a tenth at a time, with an easier week every fourth.' },
    ],
    next_step: 'Take the long run to 28 km, then add about 2 km most weeks.',
    change: {
      line: 'Your estimate is 1 minute quicker than a week ago: 3:17 then, 3:16 now.',
      score_line: 'Readiness has held at about 82.',
      week: '5 runs in the last seven days, 48 km in all. The longest was 26 km.',
      reasons: [{ key: 'endurance', title: 'Long runs', way: 'up', label: 'Up', text: 'Sunday’s 26 km is your longest run in the last 8 weeks.' }],
    },
    trend: { line: 'Your estimate has gone from 3:24 to 3:16 in 5 weeks, 8 minutes quicker.', weeks: [week(5, 12240, '3:24'), week(4, 12180, '3:23'), week(3, 12000, '3:20'), week(2, 11940, '3:19'), week(1, 11820, '3:17'), week(0, 11760, '3:16')] },
    how: "Daash turns your recent races and hard efforts into a time for your race distance, newer ones and ones nearer the distance counting for more. If the weekly distance or long runs behind it are light, the time gets a little slower and the range wider. Your training is then compared with where you'd be by now: your own plan's distance when it has one, and what usually goes with your goal time. The gap to your goal and the weeks left limit how high the score can go. Three weeks of readings are averaged, so one run doesn't flip it. Rest days, sessions still ahead, sessions you moved and a planned taper aren't misses, and missing heart rate is left out, not marked down.",
    can_target: false,
    finish_only: false,
    set_target: null,
  };
}
