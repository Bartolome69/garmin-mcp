/// <reference types="node" />
/**
 * @jest-environment node
 */
// A Coach line on a screen goes through the same guard as a Coach reply: the server's
// labelled corpus (garmin_mcp/domain/fixtures/coach_replies.json) decides what draws.
import { describe, expect, it } from '@jest/globals';
import { readFileSync } from 'fs';
import { join } from 'path';

import { PERSONA_PLAN_COACH } from '../plan/fixture';
import { PERSONA_TODAY_COACH } from '../today/fixture';
import { coachText } from './lines';

type Corpus = { replies: { text: string; kinds: string[] }[] };
const corpus = JSON.parse(readFileSync(join(__dirname, '..', '..', '..', '..', 'garmin_mcp', 'domain', 'fixtures', 'coach_replies.json'), 'utf8')).cases as Corpus;

describe('a Coach line on a screen (coachText)', () => {
  it('draws a line that passes the guard, trimmed', () => {
    expect(coachText(' Sleep was 2h under your usual and HRV is below your range. ')).toBe('Sleep was 2h under your usual and HRV is below your range.');
    expect(coachText('Base is long because your weeks have been steady. Threshold work comes in with Build.'))
      .toBe('Base is long because your weeks have been steady. Threshold work comes in with Build.');
  });
  it('null, absent, empty or not text draws nothing', () => {
    for (const v of [null, undefined, '', '   ', 3, { debrief: 'x' }]) expect(coachText(v)).toBeNull();
  });
  it('every reply the server guard flags draws nothing on a screen either; every other one draws as sent', () => {
    const flagged = corpus.replies.filter((r) => r.kinds.length);
    expect(flagged.length).toBeGreaterThan(0);
    for (const r of flagged) expect(coachText(r.text)).toBeNull();
    for (const r of corpus.replies.filter((x) => !x.kinds.length)) expect(coachText(r.text)).toBe(r.text.trim());
  });
  it('the development build\'s sample lines all pass, so sample mode draws them', () => {
    expect(coachText(PERSONA_TODAY_COACH.readiness!.coachLine)).toBe(PERSONA_TODAY_COACH.readiness!.coachLine);
    const notes = PERSONA_PLAN_COACH.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions.map((s) => s.detail?.coachNote))).filter((n) => n);
    expect(notes.length).toBeGreaterThan(0);
    for (const n of notes) expect(coachText(n)).toBe(n);
  });
});
