// Goal confidence: the server's answer (GET /app/api/v1/confidence), the same words the web app draws.
// The score is a readiness score from recent training, not a chance of hitting the time.
import { localToday } from '../../data/today';
import { shortDate } from '../../domain/format';
import { sampleRace } from '../sample/race';

export type ConfidenceFactor = {
  key: string;
  title: string;
  tone: 'good' | 'warn' | 'muted';
  line: string;
  score: number;
};

export type ConfidenceAnswer = {
  state: 'ok' | 'insufficient' | 'no_goal';
  race: { name: string; date: string; date_said: string; km: number; distance: string; target: string | null } | null;
  score: number | null;
  score_said: string | null;
  band: string;
  band_said: string;
  headline: string;
  honest: string;
  estimate: { seconds: number; low: number; high: number; said: string; range_said: string } | null;
  garmin: { seconds: number; said: string; line: string } | null;
  factors: ConfidenceFactor[];
  next_step: string;
  how: string;
  finish_only: boolean;
  set_target: string | null;
};

/** Sample words for the sample account. Synthetic, like the rest of Progress's sample. The race date follows the device's day. */
export function sampleConfidence(today = localToday()): ConfidenceAnswer {
  const race = sampleRace(today);
  return {
    state: 'ok',
    race: { name: race.name, date: race.date, date_said: shortDate(race.date), km: race.km, distance: 'Marathon', target: race.target },
    score: 82,
    score_said: '82',
    band: 'on_track',
    band_said: 'On track',
    headline: `Training supports your ${race.target} goal for ${race.name}.`,
    honest: 'This is a readiness score from your recent training, not a chance of hitting the time.',
    estimate: { seconds: 11280, low: 10940, high: 11620, said: '3:08', range_said: '3:02–3:13' },
    garmin: null,
    factors: [
      { key: 'pace', title: 'Race pace', tone: 'good', line: `Recent efforts convert to about 3:08, inside your ${race.target} target.`, score: 86 },
      { key: 'endurance', title: 'Endurance', tone: 'good', line: 'Longest recent run 32 km, enough for this race\'s long-run need of about 30 km.', score: 100 },
      { key: 'volume', title: 'Volume', tone: 'good', line: 'About 62 km a week lately. This race usually wants around 55 km a week.', score: 100 },
    ],
    next_step: 'Keep the next long run and quality session as planned.',
    how: 'Daash reads your recent races and hard efforts, weekly volume, longest runs, whether planned sessions got done, pace at a given heart rate, and how those have moved.',
    finish_only: false,
    set_target: null,
  };
}
