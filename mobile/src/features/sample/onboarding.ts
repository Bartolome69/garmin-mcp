// Onboarding for the sample runner: the import (the last twelve weeks, read from a watch) and
// the plan reveal, dated from the device's own day. The London reveal is the one sample plan
// (plan.ts) laid on the calendar, so after "Try onboarding" the plan on Today, Plan and Block
// is the plan the reveal showed. Nothing here is the runner's own.
import { mondayOf } from '../../data/today';
import { addDays, DAYS, finishTime, mmss, parseDate } from '../../domain/format';
import type { Goal, PaceResult, Reveal, RevealSession } from '../onboarding/model';
import FIXTURE from '../onboarding/onboarding.fixture.json';
import { phaseList, raceDayText, weeksLine } from '../plan/summary';
import { rebase } from './rebase';
import { onboardingPlan } from './plan';

type Cases = { import: PaceResult; reveal: Reveal; reveal_fit: Reveal };
const RAW = FIXTURE as unknown as { _anchor: string; cases: Cases };

// What the server's Coach would say about the shape. Never a number of its own.
const WHY = 'Base is long because your weeks have been steady. Threshold work comes in with Build.';

const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
/** The persona's first run in the 12 weeks read: 11 weeks before the Monday of the week it was made (scripts/domain_fixtures.py). */
const FIRST_RUN_WEEKS_BEFORE = 11;

/**
 * The import as the watch gave it: "Found 56 runs since September", the 10K and the usual week.
 * The title is said the way the server says it (garmin_mcp/domain/onboarding.py import_summary): the month
 * of the first run in the last 12 weeks, which here is the first run of the persona's twelve weeks laid on
 * this device's calendar, so the month moves with the day.
 */
export function sampleImport(today: string): PaceResult {
  const moved = rebase(RAW.cases.import, RAW._anchor, today);
  const first = addDays(mondayOf(today), -7 * FIRST_RUN_WEEKS_BEFORE);
  return { ...moved, title: moved.title.replace(/since \w+$/, `since ${MONTHS_LONG[parseDate(first).m - 1]}`) };
}

/** Week 1 of the sample plan, one session per run day, each with the workout the watch gets. */
export function sampleWeekOne(today: string): RevealSession[] {
  const plan = onboardingPlan(today);
  return plan.weeks[0].rows.map((r) => {
    const pace = r.pace ? `${mmss(r.pace[0])}–${mmss(r.pace[1])}` : null;
    return {
      id: `ob-${r.date}`, date: r.date, dow: DAYS[r.dow].toUpperCase(), day: parseDate(r.date).d, type: r.type, typeLabel: r.typeLabel,
      title: r.title, distanceKm: r.km, sub: [r.typeLabel, `${+r.km.toFixed(1)} km`, pace].filter(Boolean).join(' · '), workout: r.workout,
    };
  });
}

/** The plan as the reveal shows it. A race goal is the London plan; "get fitter" is the engine's twelve-week plan. */
export function sampleReveal(goal: Goal, today: string, coach: boolean): Reveal {
  if (goal.kind !== 'race') {
    const r = rebase(RAW.cases.reveal_fit, RAW._anchor, today);
    return coach ? { ...r, coachNote: WHY } : r;
  }
  const plan = onboardingPlan(today);
  const s = plan.summary;
  const reveal: Reveal = {
    kicker: weeksLine(s),
    title: `${s.name}, ${raceDayText(s)}`,
    phases: phaseList(s),
    predicted: s.predictedSeconds != null ? finishTime(s.predictedSeconds) : null,
    target: s.targetSeconds != null ? finishTime(s.targetSeconds) : null,
    startKm: s.startKm ?? 0,
    peakKm: s.peakKm ?? 0,
    starts: s.start,
    because: RAW.cases.reveal.because.replace(/your \d+ weeks/, `your ${s.weeks} weeks`),
    week1: sampleWeekOne(today),
    plan: s,
  };
  return coach ? { ...reveal, coachNote: WHY } : reveal;
}
