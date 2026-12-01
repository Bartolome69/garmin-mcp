// TESTS ONLY. The tests of the send flows, the Coach, the post-run screens and onboarding's
// mechanics read exact words off a frozen week of the design's persona (testing/persona/):
// "3 × 2 km at threshold becomes Easy 6 km", Wednesday's 6 × 800 m. They run on that week
// by swapping the three sample builders that depend on the plan for it, and by setting the
// clock to the day it was made (Fri 27 Nov 2026, the anchor of the engines' fixtures, so the
// runs, connections and onboarding the engines wrote need no moving). Everything else is the
// sample as the app has it. Use at the top of a test file:
//
//   jest.mock('./features/sample/today', () => require('./testing/persona/mocks').todayModule());
//   jest.mock('./features/sample/planVM', () => require('./testing/persona/mocks').planModule());
//   jest.mock('./features/sample/proposals', () => require('./testing/persona/mocks').proposalsModule());
//   usePersonaWeek();
//
// The sample's own builders are tested on their own (features/sample/*.test.ts, src/planTruth.test.tsx).
import { jest } from '@jest/globals';

import { setTodayForTests } from '../../data/today';

export const PERSONA_DAY = '2026-11-27';

/** Run the file on the persona's day. */
export function usePersonaWeek(): void {
  setTodayForTests(PERSONA_DAY);
}

/* eslint-disable @typescript-eslint/no-require-imports */
export function todayModule() {
  const { PERSONA_TODAY, PERSONA_TODAY_COACH } = require('./today');
  return { ...(jest.requireActual('../../features/sample/today') as object), sampleToday: (_today: string, coach: boolean) => (coach ? PERSONA_TODAY_COACH : PERSONA_TODAY) };
}

export function planModule() {
  const { PERSONA_PLAN, PERSONA_PLAN_COACH, PERSONA_PLAN_PLUS } = require('./plan');
  return {
    ...(jest.requireActual('../../features/sample/planVM') as object),
    samplePlanVM: (_today: string, coach: boolean, plus: boolean) => {
      const base = coach ? PERSONA_PLAN_COACH : PERSONA_PLAN;
      return plus ? { ...base, trends: PERSONA_PLAN_PLUS.trends } : base;
    },
  };
}

/** The engine's own proposals for the persona's week (proposals.fixture.json), as the server would answer them. */
export function proposalsModule() {
  return {
    ...(jest.requireActual('../../features/sample/proposals') as object),
    sampleProposal: (req: unknown, coach: boolean) => {
      // Read when asked: the module that asks is the one this one is loaded by.
      const { fixtureProposal } = require('../../features/watch/proposals');
      const p = fixtureProposal(req, coach);
      if (!p) throw new Error('No such change for the persona.');
      return p;
    },
  };
}
