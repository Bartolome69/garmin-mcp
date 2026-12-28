// Today's run, once it's recorded (owner's list, item 6). The server's existing match says which run
// is today's: Today's week strip marks today "done" with the run it matched (garmin_mcp/native.py
// today_payload: the plan session's own activity, else the day's run). Today reads that run back
// through the run screen's analysis (GET runs/{id}?detail=1) and shows it with its real numbers.
// Pure: the screen fetches, these only pick the id and lay out what came back.
import { strengthOf } from '../strength/watch';
import { runStatus, type RunDetail } from '../run/model';
import type { DoneToday, SessionType, TodayVM } from './model';

/** The run recorded today, by the server's match: the Done today card's if it sent one, else today's done day in the week strip. */
export function todayRunId(vm: Pick<TodayVM, 'done' | 'week'>): string | null {
  if (vm.done?.runId) return vm.done.runId;
  const day = vm.week.days.find((d) => d.today);
  return day && day.status === 'done' && day.runId ? String(day.runId) : null;
}

/** Today's session type, from the week strip (today's session isn't Today's `session` once it's done: that's the next one). */
export function todayType(vm: Pick<TodayVM, 'week' | 'session' | 'date'>): SessionType | null {
  if (vm.session && vm.session.date === vm.date) return vm.session.type;
  const day = vm.week.days.find((d) => d.today);
  return day && day.type !== 'rest' ? day.type : null;
}

/**
 * The Done today card from the run's analysis: the time from its "when" line, its name, and its own
 * figures (distance and average pace as the server wrote them). Slightly off only when the server's
 * step table has a rep off its target, with that rep's own words; otherwise on target.
 */
export function doneFromRun(d: RunDetail, runId: string): DoneToday {
  const time = /(\d{1,2}:\d\d)\s*$/.exec(d.when ?? '')?.[1] ?? '';
  const lifted = strengthOf(d);
  if (lifted) return { runId, time, title: d.name, summary: `${Math.max(1, Math.round((lifted.strength.seconds ?? 0) / 60))} min`, status: 'on_target', strength: true };
  const dist = d.unit ?? 'km';  // the server has this run in the runner's unit; saying it keeps the Text edge from turning it twice
  const km = d.stats.find((s) => s.l === dist)?.v ?? (d.km != null ? String(d.km) : null);
  const pace = d.stats.find((s) => s.l.startsWith('/') && /avg|reps/.test(s.l));
  const unit = d.pace_unit ?? '/km';
  const summary = [km ? `${km} ${dist}` : null, pace ? `${pace.v} ${unit}${/reps/.test(pace.l) ? ' reps' : ''}` : null].filter(Boolean).join(' at ');
  const status = runStatus(d);
  const miss = (d.planned_and_run ?? []).find((r) => r.soft && r.miss_text);
  return {
    runId, time, title: d.name, summary: summary || d.verdict,
    status: status?.tone === 'warn' ? 'slightly_off' : 'on_target',
    note: status?.tone === 'warn' && miss ? `${miss.label.toLowerCase()} ${miss.miss_text}` : null,
  };
}
