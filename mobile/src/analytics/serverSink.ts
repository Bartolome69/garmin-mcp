// The sink the app installs (Dec 4): three events go to Daash's own server, POST /app/api/event, which
// sends them to PostHog with the person's id, platform and language (the same server-side capture the
// connector's events use). Everything else the app tracks stays on the phone, as before.
//
// What goes: a name from a short list and known words. Never a message, a name, a run or a health value:
// each value is checked against its own set of words here, whatever a caller passes. Fire and forget:
// signed out, offline or refused, it is dropped without a word and nothing waits on it.
import { postJson } from '../api/client';
import type { EventName, EventProps } from './analytics';

// A rule is a short list of known words, or 'boolean' for a yes/no answer.
type Rule = readonly string[] | 'boolean';
const ALLOWED: Partial<Record<EventName, Record<string, Rule>>> = {
  app_opened: { source: ['native'] },
  coach_opened: { entry: ['today', 'plan', 'run', 'tab'] },
  race_result_viewed: { beat_goal: 'boolean', has_goal: 'boolean' },
};

/** The payload for the server, or null when the event isn't one that goes or says something it shouldn't. */
export function serverPayload(event: EventName, props: EventProps): { name: string; properties: Record<string, string | boolean> } | null {
  const rules = ALLOWED[event];
  if (!rules) return null;
  const properties: Record<string, string | boolean> = {};
  for (const [key, rule] of Object.entries(rules)) {
    const value = props[key];
    if (rule === 'boolean' ? typeof value === 'boolean' : typeof value === 'string' && rule.includes(value)) properties[key] = value as string | boolean;
  }
  // An event whose own word isn't one of the known ones isn't sent: better a gap than a wrong count.
  if (Object.keys(properties).length !== Object.keys(rules).length) return null;
  return { name: event, properties };
}

export function serverSink(post: (path: string, body: unknown) => Promise<unknown> = postJson) {
  return (event: EventName, props: EventProps): void => {
    const payload = serverPayload(event, props);
    if (!payload) return;
    post('/app/api/event', payload).catch(() => {});
  };
}
