// Onboarding's server calls: POST /app/api/v1/onboarding/import (the signed-in runner's
// last 12 weeks, through onboarding.import_summary) and /app/api/v1/onboarding/plan
// ({answers, basis, goal, coach} → onboarding.reveal; the server keeps the plan, and
// nothing reaches Garmin until week 1 is confirmed). With sample data the import and the plan
// are the sample runner's (features/sample/onboarding.ts, built from onboarding.fixture.json
// and the one sample plan, written by scripts/domain_fixtures.py from those engines), dated
// from the device. With a token a failure is the step's own error, never the sample.
import { postJson } from '../../api/client';
import { sampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { sampleImport, sampleReveal } from '../sample/onboarding';
import { setUpSamplePlan } from '../sample/plan';
import FIXTURE from './onboarding.fixture.json';
import type { Goal, PaceResult, Reveal } from './model';

export const CASES = (FIXTURE as unknown as {
  cases: { import: PaceResult; import_empty: PaceResult; questions: PaceResult; questions_race: PaceResult; reveal: Reveal; reveal_fit: Reveal; reveal_empty: Reveal; reveal_questions: Reveal };
}).cases;

export async function importRuns(): Promise<PaceResult> {
  return sampleData() ? sampleImport(localToday()) : postJson<PaceResult>('/app/api/v1/onboarding/import', {});
}

export async function makePlan(result: PaceResult, goal: Goal, coach: boolean): Promise<Reveal> {
  if (sampleData()) {
    // The plan shown is the plan the sample then is on every screen (Today, Plan, Block, Trends).
    if (goal.kind === 'race') setUpSamplePlan(localToday());
    return sampleReveal(goal, localToday(), coach);
  }
  const body = { answers: result.answers, basis: result.basis, goal: goal.kind === 'race' ? goal : null, coach };
  return postJson<Reveal>('/app/api/v1/onboarding/plan', body);
}
