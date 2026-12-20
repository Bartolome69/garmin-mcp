// Not feeling 100% (the web app's, Nov 21; ported to the native Today card on 4 Dec 2026). The server does the work, by
// the rules in garmin_mcp/feeling.py, and says every line; the app only draws its answer and sends the choice back:
//   GET  /app/api/not100/{day}?from=today|session&schedule_id=&prominent=1   the choices for that session, worded for its own day
//   POST /app/api/not100/{day} {choice, schedule_id, days?, retry?}  the change, written to Garmin: what changed, the
//        watch's words, and the steps that put it back; 502 {watch_failed} when Garmin refused it (nothing changed)
//   POST /app/api/not100-undo {undo}                                 those steps, run: the week as it was
// With sample data (data/sample.ts) the same answers come from the sample plan (features/sample/not100.ts): synthetic.
import { ApiError, getJson, postJson } from '../../api/client';
import { sampleData } from '../../data/sample';
import { sampleNot100, sampleNot100Apply, sampleNot100Undo } from '../sample/not100';
import { onWhat } from '../source';

export type Not100Choice = 'original' | 'easy' | 'lighter' | 'swap' | 'skip' | 'days_off';

/** One span of days off: what comes off, each touched week's new total, the first run back, races that stay. */
export type Not100Span = {
  days: number;
  label: string;                                   // "3 days"
  off?: { day: string; name: string; km?: number | null }[] | null;
  totals?: { label: string; from: number; to: number }[] | null;
  back?: string | null;                            // "Monday's Easy run 8 km becomes a lighter run."
  stays?: string[] | null;
  note?: string | null;                            // the taper note, pointing to Coach
  said: string;                                    // "2 sessions come off."
};

/** One line of the sheet, as the server words it. */
export type Not100Option = {
  choice: Not100Choice | 'ask';
  label: string;
  /** What it will do, before anything changes ("Sunday's 12 km becomes 9.6 km, at the same pace."). */
  said?: string | null;
  /** Why it can't be picked now. */
  unavailable?: string | null;
  spans?: Not100Span[] | null;
  /** The ask, for the Coach (only for its people): put in the composer, never sent by itself. */
  coach?: { text: string; context?: Record<string, unknown> } | null;
};

export type Not100Sheet = {
  date: string;
  name: string;
  schedule_id?: number | null;
  day: string;                                     // "today", "Sunday"
  title: string;                                   // "Not feeling 100%?"
  sub: string;
  options: Not100Option[];
};

/** Puts one session back: takes a schedule off, puts a workout back on a day, deletes a copy Daash made. */
export type Not100Step = { remove?: number; put?: { workout_id: number; date: string }; delete?: number };

export type Not100Result = {
  message: string;
  watch: { date: string; name: string; status: 'updated' | 'removed' }[];
  /** "Updated on your watch. Arrives at next sync." or "Removed from your watch." */
  watch_said: string;
  undo: Not100Step[];
  sessions: number;
};

export type Not100Body = { choice: Not100Choice; schedule_id: number | null; days?: number; retry?: boolean };

/** Garmin refused the change: nothing changed, and Retry sends it again. */
export class WatchFailed extends Error {
  constructor(message = `Couldn’t update ${onWhat()}.`, public detail = 'Nothing changed. Try again in a moment.') { super(message); }
}

export function loadNot100(day: string, scheduleId: number | null, opts: { prominent?: boolean; coach?: boolean; from?: 'today' | 'session' } = {}): Promise<Not100Sheet> {
  if (sampleData()) return Promise.resolve(sampleNot100(day, !!opts.coach));
  const q = new URLSearchParams({ from: opts.from ?? 'today' });
  if (scheduleId) q.set('schedule_id', String(scheduleId));
  if (opts.prominent) q.set('prominent', '1');
  return getJson<Not100Sheet>(`/app/api/not100/${day}?${q.toString()}`, { tries: 1 });
}

export async function applyNot100(day: string, body: Not100Body): Promise<Not100Result> {
  try {
    // The sample answers as the server does, a refusal included (a 502 with watch_failed).
    if (sampleData()) return sampleNot100Apply(day, body);
    return await postJson<Not100Result>(`/app/api/not100/${day}`, body, { timeoutMs: 45000 });
  } catch (err) {
    if (err instanceof ApiError && err.body.watch_failed) {
      throw new WatchFailed(typeof err.body.error === 'string' ? err.body.error : undefined,
        typeof err.body.detail === 'string' ? err.body.detail : undefined);
    }
    throw err;
  }
}

export function undoNot100(steps: Not100Step[]): Promise<{ message: string; watch_said?: string }> {
  if (sampleData()) return Promise.resolve(sampleNot100Undo());
  return postJson(`/app/api/not100-undo`, { undo: steps }, { timeoutMs: 45000 });
}
