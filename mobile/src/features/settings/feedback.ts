// Send feedback (Dec 4): what the form sends and how. The note, its kind, whether the runner is happy
// to be contacted, and three things the app knows without asking: its version, the screen the form was
// opened from (the platform goes in a header, api/identity.ts). Nothing from Garmin, no plan, no run.
//
//   POST /app/api/feedback {type, text, contact_ok, screen, app_version} -> {ok: true}
//   400 {error} empty or invalid; 429 {error} after 5 a day (the server's limit, said as it is).
import { postJson } from '../../api/client';
import { appVersion } from '../../api/identity';

export const FEEDBACK_TYPES = [
  { key: 'app', label: 'App' },
  { key: 'coach', label: 'Coach' },
  { key: 'bug', label: 'Bug' },
  { key: 'idea', label: 'Idea' },
] as const;
export type FeedbackType = typeof FEEDBACK_TYPES[number]['key'];

export const FEEDBACK_MAX = 2000;
export const THANKS = 'Thanks. Every note is read.';

export type FeedbackBody = { type: FeedbackType; text: string; contact_ok: boolean; screen: string; app_version: string };

/** The body for the server, or null when there is nothing to send. The screen is a short lower-case word. */
export function feedbackBody(input: { type: FeedbackType; text: string; contactOk: boolean; screen?: string }): FeedbackBody | null {
  const text = input.text.trim().slice(0, FEEDBACK_MAX);
  if (!text) return null;
  const screen = (input.screen ?? 'you').toLowerCase().replace(/[^a-z0-9_-]/g, '').slice(0, 40) || 'you';
  return { type: input.type, text, contact_ok: input.contactOk, screen, app_version: appVersion() };
}

export async function sendFeedback(body: FeedbackBody, post: (path: string, body: unknown) => Promise<unknown> = postJson): Promise<void> {
  await post('/app/api/feedback', body);
}
