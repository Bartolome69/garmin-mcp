// The sink the app installs (Dec 4): a few events go to Daash's own server, POST /app/api/event, which
// sends them to PostHog with the person's id, platform and language (the same server-side capture the
// connector's events use). Everything else the app tracks stays on the phone, as before.
//
// What goes: a name from a short list and known words. Never a message, a name, a run or a health value:
// each value is checked against its own set of words here, whatever a caller passes. Fire and forget:
// signed out, offline or refused, it is dropped without a word and nothing waits on it.
//
// Dec 15 (BAR-75): the launch funnel's native_* events go the same way. The four that happen before
// a new runner has a token (first open, sign-in started and its answer, the onboarding steps) go,
// when there is no token, to /app/api/sign-in/native-event under this install's random id (install.ts);
// every other event is still dropped when signed out. Each post carries the install id, so the
// sign-in that works joins the earlier ones to the person.
import { API_BASE } from '../api/base';
import { NotSignedIn, postJson } from '../api/client';
import { identityHeaders } from '../api/identity';
import type { EventName, EventProps } from './analytics';
import { installId } from './install';

// A rule is a short list of known words, 'boolean' for a yes/no answer, or 'small' for a whole number up to 30.
type Rule = readonly string[] | 'boolean' | 'small';
/** You's rows, a part of the server's own list (YOU_ROWS in garmin_mcp/app.py). */
export const YOU_ROWS = ['refresh', 'connections', 'priority', 'goal_race', 'goal_confidence', 'activities', 'widgets', 'notifications', 'feedback',
  'coach_switch', 'coach', 'training', 'settings', 'data_use', 'help', 'sign_out', 'delete'] as const;
export type YouRow = (typeof YOU_ROWS)[number];

// What a planned run can be counted as: LABELS in the server's purpose.py, in its order (tests/purpose_test.py holds them equal).
export const RUN_PURPOSES = [
  'easy', 'recovery', 'shakeout', 'run_walk', 'strides', 'hill_sprints', 'medium_long',
  'long', 'long_fast', 'sub_threshold', 'threshold', 'steady', 'progression', 'marathon_pace',
  'race_pace', 'vo2_max', 'speed', 'hills', 'fartlek', 'race', 'none',
] as const;
const YES_NO = ['yes', 'no'] as const;
const BUILD_STEPS = ['1', '2', '2c', '3', '4', '5', '6', '7', 'hurt'] as const;
/** Where the builder is opened from: a part of the server's BUILD_FROM (garmin_mcp/app.py). */
const BUILD_FROM = ['today', 'plan', 'change', 'coach', 'race', 'you', 'confidence', 'direct'] as const;
const DISTANCES = ['5k', '10k', 'half', 'marathon', 'ultra', 'other'] as const;
// What an event may say besides: sent when it is a known word, left out when it isn't.
const EXTRA: Partial<Record<EventName, Record<string, Rule>>> = {
  progress_seen: {
    tab: ['easy', 'quality', 'long'], has_confidence: 'boolean', has_estimate: 'boolean', has_plan: 'boolean', has_tiles: 'boolean', has_recap: 'boolean',
    has_volume: 'boolean', has_fitness: 'boolean', has_strength: 'boolean', has_training: 'boolean', has_records: 'boolean', has_coming: 'boolean',
  },
  build_step: {
    days: 'small', races: 'small', style: ['steady', 'balanced', 'faster', 'pick'], amount: ['keep', 'build', 'more'], gentle: YES_NO, open: YES_NO, typed: YES_NO,
    level: ['new', 'regular', 'exp'], dist: DISTANCES, goal: ['time', 'no time', 'faster', 'base', 'fit'], verdict: ['realistic', 'stretch', 'ambitious'],
  },
  build_action: {
    reason: ['no plan', 'out of range', 'too close'], to: [...BUILD_STEPS, 'today', 'week', 'plan'], weeks: 'small', dist: DISTANCES,
    typed: YES_NO, replace: YES_NO, existing: ['replace', 'keep'], choice: ['replace', 'keep'],
  },
};
const ALLOWED: Partial<Record<EventName, Record<string, Rule>>> = {
  app_opened: { source: ['native'] },
  coach_opened: { entry: ['today', 'plan', 'run', 'tab'] },
  race_result_viewed: { beat_goal: 'boolean', has_goal: 'boolean' },
  you_row_tapped: { row: YOU_ROWS },
  run_purpose_seen: { kind: RUN_PURPOSES },
  progress_seen: { action: ['shown', 'fitness_tab'] },
  progress_section_viewed: { section: ['trends', 'estimate', 'records', 'recaps', 'balance'], locked: 'boolean' },
  progress_range_changed: { range: ['6m', '12m', 'all'] },
  native_first_open: { platform: ['ios', 'android'] },
  native_signin_started: {},
  native_signin_result: { result: ['ok', 'cancel', 'error'] },
  native_onboarding_step: { step: ['welcome', 'goal', 'questions', 'paces', 'result', 'landed'] },
  native_screen_viewed: { screen: ['today', 'plan', 'progress', 'coach', 'you', 'session', 'run', 'confidence'] },
  native_watch_send: { result: ['ok', 'failed'], where: ['session', 'plan', 'today'] },
  native_coach_message_sent: {},
  build_opened: { from: BUILD_FROM, step: BUILD_STEPS, resumed: YES_NO, replace: YES_NO, typed: YES_NO },
  build_step: { step: BUILD_STEPS, from: BUILD_FROM, replace: YES_NO },
  build_action: { action: ['numbers', 'add race', 'start', 'why', 'chart', 'existing', 'blocked', 'jump', 'send', 'retry', 'landing'], step: BUILD_STEPS },
};

/** The events that may go before sign-in, under the install id. */
export const BEFORE_SIGN_IN: readonly EventName[] = ['native_first_open', 'native_signin_started', 'native_signin_result', 'native_onboarding_step'];

type Post = (path: string, body: unknown, init?: { headers?: Record<string, string> }) => Promise<unknown>;

/** No token yet: the signed-out door, with only the platform, version and install id. Throws on any refusal. */
export const postSignedOut: Post = async (path, body, init) => {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Daash-Layout': 'native', ...identityHeaders(), ...init?.headers },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(String(res.status));
  return null;
};

type Known = Record<string, string | number | boolean>;
const fits = (rule: Rule, value: unknown): boolean => (rule === 'boolean' ? typeof value === 'boolean'
  : rule === 'small' ? Number.isInteger(value) && (value as number) >= 0 && (value as number) <= 30
    : typeof value === 'string' && rule.includes(value));
const known = (rules: Record<string, Rule>, props: EventProps): Known =>
  Object.fromEntries(Object.entries(rules).filter(([key, rule]) => fits(rule, props[key])).map(([key]) => [key, props[key]]));

/** The payload for the server, or null when the event isn't one that goes or says something it shouldn't. */
export function serverPayload(event: EventName, props: EventProps): { name: string; properties: Known } | null {
  const rules = ALLOWED[event];
  if (!rules) return null;
  const properties = known(rules, props);
  // An event whose own word isn't one of the known ones isn't sent: better a gap than a wrong count.
  if (Object.keys(properties).length !== Object.keys(rules).length) return null;
  return { name: event, properties: { ...properties, ...known(EXTRA[event] ?? {}, props) } };
}

export function serverSink(post: Post = postJson, signedOut: Post = postSignedOut, install: () => string | null = installId) {
  return (event: EventName, props: EventProps): void => {
    const payload = serverPayload(event, props);
    if (!payload) return;
    const id = install();
    const sent = id ? post('/app/api/event', payload, { headers: { 'X-Daash-Install': id } }) : post('/app/api/event', payload);
    sent.catch((err: unknown) => {
      // Signed out: only the sign-in funnel goes, and only with an install id. Anything else is dropped.
      if (!(err instanceof NotSignedIn) || !id || !BEFORE_SIGN_IN.includes(event)) return;
      signedOut('/app/api/sign-in/native-event', payload, { headers: { 'X-Daash-Install': id } }).catch(() => {});
    });
  };
}
