// Daash Pro as the server says it (GET /app/api/pro, garmin_mcp/pro.py app_view): what the runner has, their trial in
// words, and whether their watch has stopped connecting. Null when there is nothing of Pro to show. The app sells nothing:
// the answer carries no price and no link, and no screen here says where Pro is bought.
import { Platform } from 'react-native';

import { webSearch } from '../../ui/simInsets';
import { sampleConfidence, type ConfidenceAnswer } from '../progress/confidence';

/** `place`: where on Today, either side of today's session. */
export type TrialCard = { kind: 'started' | 'ending' | 'ended'; place: 'above' | 'below'; title: string; body: string | null; has: string[]; used: string | null };
export type ProTrial = { days_left: number; chip?: string; ends?: string | null; card: TrialCard | null };
export type Pro = {
  status: 'free' | 'trial' | 'pro';
  state?: string | null;
  /** The day it renews or ends, in words. */
  until?: string | null;
  /** Coach messages left today on Free, and how many Free has. */
  left?: number | null;
  free: number;
  /** What is locked while they are on Free. */
  gates: string[];
  /** Today's small card about Pro is due: not for a week after they close it. */
  teaser?: boolean;
  /** The sign-in's word, for which features that account can have. */
  source?: string | null;
  trial?: ProTrial | null;
  broken?: boolean;
};

const KINDS = ['started', 'ending', 'ended'];
const text = (v: unknown): string | null => (typeof v === 'string' && v ? v : null);

/** The server's answer, {pro: …}, or null for nothing of Pro: also for anything this version doesn't know how to read. */
export function parsePro(raw: unknown): Pro | null {
  const p = (raw as { pro?: Partial<Pro> | null } | null)?.pro;
  if (!p || typeof p !== 'object' || !['free', 'trial', 'pro'].includes(String(p.status))) return null;
  const t = p.trial, c = t?.card;
  return {
    status: p.status as Pro['status'], state: text(p.state), until: text(p.until), left: typeof p.left === 'number' ? p.left : null,
    free: typeof p.free === 'number' ? p.free : 3, gates: Array.isArray(p.gates) ? p.gates.map(String) : [], source: text(p.source),
    broken: !!p.broken, teaser: !!p.teaser,
    trial: t && typeof t === 'object' ? {
      days_left: Number(t.days_left) || 0, chip: text(t.chip) ?? undefined, ends: text(t.ends),
      card: c && KINDS.includes(c.kind) && text(c.title) ? { kind: c.kind, place: c.place ?? (c.kind === 'started' ? 'above' : 'below'), title: c.title, body: text(c.body), used: text(c.used),
        has: Array.isArray(c.has) ? c.has.map(String) : [] } : null,
    } : null,
  };
}

/** Everything in Pro is open to them: paid, or in their trial. */
export const hasPro = (p: Pro | null): boolean => p?.status === 'pro' || p?.status === 'trial';

/** Goal confidence in full isn't part of Pro for these, because their watch doesn't send what it is worked out from. */
export const hasFullConfidence = (p: Pro): boolean => p.source !== 'suunto' && p.source !== 'polar';

/** What Pro adds for this account, in the web app's words (app.js proBenefits). */
export const proAdds = (p: Pro): string[] => ['Coach, up to 30 messages a day', ...(hasFullConfidence(p) ? ['Goal confidence in full: why, and what to change'] : []),
  'Progress in full: long-range trends, records, recaps and training balance'];

// The screenshot harness only, like ui/simInsets.ts: a web export showing sample data, opened with `?pro=free`, draws that
// state. Inert on a phone, and without sample data.
const SAMPLE: Record<string, Partial<Pro>> = {
  free: { status: 'free', left: 2, gates: ['confidence', 'coach', 'progress'], teaser: true },
  ended: { status: 'free', left: 3, gates: ['confidence', 'coach', 'progress'], trial: { days_left: 0, card: { kind: 'ended', place: 'below', title: "Your Pro trial has ended. Here's what you had", body: null,
    has: ['Goal confidence in full', 'Coach, up to 30 messages a day', 'Progress: long-range trends, records and recaps'], used: 'You asked Coach 14 times and checked goal confidence 5 times.' } } },
  started: { status: 'trial', trial: { days_left: 14, chip: 'Pro trial · 14 days left', ends: '5 February', card: { kind: 'started', place: 'above', title: 'Your 14-day Pro trial has started',
    body: 'Goal confidence in full, up to 30 Coach messages a day and the deeper view of Progress are open to you until 5 February. Nothing to pay, and it ends by itself.',
    has: ['Goal confidence in full', 'Coach, up to 30 messages a day', 'Progress: long-range trends, records and recaps'], used: null } } },
  trial: { status: 'trial', trial: { days_left: 9, chip: 'Pro trial · 9 days left', ends: '31 January', card: null } },
  ending: { status: 'trial', trial: { days_left: 2, chip: 'Pro trial · 2 days left', ends: '24 January', card: { kind: 'ending', place: 'below', title: 'Your Pro trial ends in 2 days',
    body: "After that you're on Free, and nothing is charged.", has: [], used: "So far you've asked Coach 14 times and checked goal confidence 5 times." } } },
  pro: { status: 'pro', state: 'active', until: '22 January 2028' },
  broken: { status: 'pro', state: 'active', until: '22 January 2028', broken: true },
};
export function samplePro(os: string = Platform.OS, search: string = os === 'web' ? webSearch() : ''): Pro | null {
  const asked = os === 'web' ? new URLSearchParams(search).get('pro') : null;
  return asked && SAMPLE[asked] ? { free: 3, gates: [], ...SAMPLE[asked] } as Pro : null;
}

/** The sample runner's goal confidence as the server answers it to Free: their own gap and first change, and the rest's headings. */
export function lockedSample(full: ConfidenceAnswer): ConfidenceAnswer {
  const { gap: _gap, actions, trend: _trend, change: _change, ...rest } = full;
  const { from: _from, ...estimate } = full.estimate!;
  return { ...rest, estimate, factors: [], locked: true, next_step: null, teaser: {
    gap_line: "You're 1 min off 3:15.", first_title: 'What would help most', first: actions?.[0] ? { text: actions[0].text, why: actions[0].why ?? '' } : null,
    hook: '1 more change would help close your gap.', locked: [
      { key: 'actions', title: 'What else would help', hook: 'The other changes worth making, in order.' },
      { key: 'pace', title: 'Race pace', hook: 'Your recent tempos are 6 s/km slower than goal pace, warm-ups included.' },
      { key: 'endurance', title: 'Long runs', hook: 'Your longest run in 4 weeks is 26 km. 3:15 runners typically peak at 27 to 32 km.' }] } };
}

/** The sample runner's goal confidence in the state the harness asked for. */
export const shownSample = (): ConfidenceAnswer => (samplePro()?.status === 'free' ? lockedSample(sampleConfidence()) : sampleConfidence());
