// Send feedback (Dec 4): what is sent, and nothing more. The note, its kind, "OK to contact me", the screen
// and the app version. No Garmin data, no plan, no run, no account.
import { describe, expect, it, jest } from '@jest/globals';

import { FEEDBACK_MAX, feedbackBody, sendFeedback } from './feedback';

describe('the body', () => {
  it('has exactly the five fields the server reads', () => {
    const body = feedbackBody({ type: 'bug', text: '  The plan wouldn’t load  ', contactOk: true, screen: 'you' })!;
    expect(Object.keys(body).sort()).toEqual(['app_version', 'contact_ok', 'screen', 'text', 'type']);
    expect(body).toMatchObject({ type: 'bug', text: 'The plan wouldn’t load', contact_ok: true, screen: 'you' });
  });
  it('nothing typed means nothing to send', () => {
    expect(feedbackBody({ type: 'app', text: '   ', contactOk: false })).toBeNull();
  });
  it('is cut at 2000 characters, Hangul and all, never in the middle of one', () => {
    const body = feedbackBody({ type: 'idea', text: '가'.repeat(2500), contactOk: false })!;
    expect(body.text).toBe('가'.repeat(FEEDBACK_MAX));
  });
  it('the screen is a short plain word, whatever it is given', () => {
    expect(feedbackBody({ type: 'app', text: 'x', contactOk: false, screen: 'You / Settings?' })!.screen).toBe('yousettings');
    expect(feedbackBody({ type: 'app', text: 'x', contactOk: false, screen: '' })!.screen).toBe('you');
    expect(feedbackBody({ type: 'app', text: 'x', contactOk: false, screen: 'a'.repeat(80) })!.screen).toHaveLength(40);
  });
  it('contact is off unless it was turned on', () => {
    expect(feedbackBody({ type: 'app', text: 'x', contactOk: false })!.contact_ok).toBe(false);
  });
});

describe('sending', () => {
  it('posts to /app/api/feedback and says nothing else', async () => {
    const post = jest.fn(async (_path: string, _body: unknown) => ({ ok: true }));
    const body = feedbackBody({ type: 'coach', text: 'It was slow', contactOk: false })!;
    await sendFeedback(body, post);
    expect(post).toHaveBeenCalledWith('/app/api/feedback', body);
  });
  it('a refusal reaches the form as an error, so the note can stay', async () => {
    const post = jest.fn(async (_path: string, _body: unknown): Promise<unknown> => { throw new Error('That’s five notes today. Try again tomorrow.'); });
    await expect(sendFeedback(feedbackBody({ type: 'app', text: 'x', contactOk: false })!, post)).rejects.toThrow('five notes');
  });
});
