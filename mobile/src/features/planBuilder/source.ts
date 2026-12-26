// The plan builder's four calls, the web app's own (docs/native-app/API_INVENTORY.md, "Plan and plan builder"):
//
//   GET  /app/api/build[?replace=1]   the runner's numbers and races
//   POST /app/api/build/plan          a step's answer, or the whole preview; writes nothing
//   POST /app/api/build/send          puts the plan on the calendar, in the background
//   GET  /app/api/build/send          how that is going
//
// Sample data answers from builder.fixture.json, made by the same engine (scripts/domain_fixtures.py), and sends nothing.
import { getJson, mayRetry, postJson } from '../../api/client';
import { sampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { addDays, shortDate } from '../../domain/format';
import { rebase } from '../sample/rebase';
import FIXTURE from './builder.fixture.json';
import type { Answers, Inputs, PlanAnswer, Preview, SendJob, sendable } from './model';

export type AskBody = { answers: ReturnType<typeof sendable>; preview: boolean; replace: boolean };
export type SendBody = { answers: ReturnType<typeof sendable>; retry: boolean; replace: boolean; from: string; existing: 'replace' | 'keep' | null };
export type BuilderSource = {
  inputs: (replace: boolean) => Promise<Inputs>;
  plan: (body: AskBody) => Promise<PlanAnswer>;
  send: (body: SendBody) => Promise<SendJob>;
  status: () => Promise<SendJob>;
};

const PATH = '/app/api/build';

export const serverSource: BuilderSource = {
  inputs: (replace) => getJson<Inputs>(replace ? `${PATH}?replace=1` : PATH, { timeoutMs: 30000 }),
  // A POST that only reads: asked once more when Daash was slow or busy.
  plan: async (body) => {
    const ask = () => postJson<PlanAnswer>(`${PATH}/plan`, body, { timeoutMs: 30000 });
    return ask().catch((err) => { if (mayRetry(err)) return ask(); throw err; });
  },
  // A write: never retried here. A slow answer may still have started it, so the caller asks how it's going.
  send: (body) => postJson<SendJob>(`${PATH}/send`, body, { timeoutMs: 60000 }),
  status: () => getJson<SendJob>(`${PATH}/send`, { tries: 1 }),
};

// -- the sample runner ------------------------------------------------------------------------

type Cases = {
  inputs: Inputs; chips: string[]; verdicts: Record<string, PlanAnswer['verdict']>; picked: string;
  options: { date: string; said: string; note: string }[];
  plans: Record<string, { amounts: PlanAnswer['amounts']; preview: Preview }>;
};
const mark = (iso: string) => shortDate(iso).toUpperCase();

function sampleCases(today: string): Cases {
  const c = rebase(FIXTURE.cases as unknown as Cases, FIXTURE._anchor, today);
  // Labels printed without a whole date in them: written again from the moved dates.
  const bars = (c.inputs.bars ?? []).map((b, k, all) => ({ ...b, l: mark(addDays(c.inputs.starts, -7 * (all.length + 1 - k))) }));
  const plans = Object.fromEntries(Object.entries(c.plans).map(([start, p]) => [start, { ...p, preview: { ...p.preview,
    weeks: p.preview.weeks.map((w) => ({ ...w, month: mark(w.starts).split(' ')[1] })) } }]));
  return { ...c, inputs: { ...c.inputs, today, bars }, plans };
}

let sent: SendJob | null = null;

export const sampleSource: BuilderSource = {
  inputs: async (replace) => {
    const { inputs, options } = sampleCases(localToday());
    return { ...inputs, replacing: replace ? { count: 24, from: options[0].said } : null };
  },
  plan: async ({ answers, preview, replace }) => {
    const c = sampleCases(localToday());
    const at = Math.max(0, c.options.findIndex((o) => o.date === answers.start));
    const o = c.options[at];
    return {
      faster_ok: true, chips: c.chips, verdict: answers.goal_time ? c.verdicts[answers.goal_time] : null,
      start: { ...o, picked: at > 0, options: c.options }, replacing: replace ? { count: 24 - 3 * at, from: o.said } : null,
      picked: answers.style === 'pick' ? c.picked : null,
      amounts: c.plans[o.date].amounts, preview: preview ? c.plans[o.date].preview : null,
    };
  },
  send: async ({ answers, replace }) => {
    const c = sampleCases(localToday());
    const p = c.plans[answers.start ?? c.options[0].date] ?? c.plans[c.options[0].date];
    sent = { state: 'sending', sent: 0, total: p.preview.count, weeks: p.preview.weeks.length, first: (p.preview as Preview & { first?: string }).first,
      first_date: addDays(p.preview.weeks[0].starts, 1), replaced: replace || undefined };
    return sent;
  },
  status: async () => {
    if (!sent) return { state: 'none' };
    const on = Math.min(sent.total ?? 0, (sent.sent ?? 0) + Math.ceil((sent.total ?? 0) / 4));
    sent = { ...sent, sent: on, state: on === sent.total ? 'done' : 'sending' };
    return sent;
  },
};

/** Swapped by tests. */
export const builderSource: { current: () => BuilderSource } = { current: () => (sampleData() ? sampleSource : serverSource) };

export type { Answers };
