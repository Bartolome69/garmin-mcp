// How a run counted (matching version 2), changed from the native Plan week: the web app's own routes, which take the
// app's bearer token like every other (POST /app/api/match and /app/api/partial, app.api_match and app.api_partial).
// Every change is kept server-side with what it replaced, so "Undo how it was counted" walks it back. After one goes
// through, Plan and Today fetch again (planChanged), and the next read of the plan updates the watch where it must.
import { postJson } from '../../api/client';
import { planChanged } from '../../data/planChanged';

export type MatchAction =
  | { kind: 'session'; aid: string; scheduleId: number }
  | { kind: 'extra'; aid: string }
  | { kind: 'undo'; aid: string }
  | { kind: 'partial'; choice: 'leave' | 'add' | 'skip' | 'reopen'; scheduleId: number };

export type MatchResult = { message?: string; watch_said?: string };

export async function applyMatch(a: MatchAction): Promise<MatchResult> {
  const result = a.kind === 'partial'
    ? await postJson<MatchResult>('/app/api/partial', { choice: a.choice, schedule_id: String(a.scheduleId) })
    : await postJson<MatchResult>('/app/api/match', {
      action: a.kind, activity_id: a.aid, ...(a.kind === 'session' ? { schedule_id: String(a.scheduleId) } : {}),
    });
  planChanged();
  return result;
}
