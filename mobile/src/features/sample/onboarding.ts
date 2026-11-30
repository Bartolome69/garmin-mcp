// Onboarding for the sample runner: the import (the last twelve weeks, read from a watch) and
// the plan reveal, dated from the device's own day. The London reveal is the one sample plan
// (plan.ts) laid on the calendar, so after "Try onboarding" the plan on Today, Plan and Block
// is the plan the reveal showed. Nothing here is the runner's own.
import { DAYS, finishTime, mmss, parseDate } from '../../domain/format';
import type { Goal, PaceResult, Reveal, RevealSession } from '../onboarding/model';
import FIXTURE from '../onboarding/onboarding.fixture.json';
import { phaseList, raceDayText, weeksLine } from '../plan/summary';
import { rebase } from './rebase';
import { samplePlan } from './plan';

type Cases = { import: PaceResult; reveal: Reveal; reveal_fit: Reveal };
const RAW = FIXTURE as unknown as { _anchor: string; cases: Cases };

// What the server's Coach would say about the shape. Never a number of its own.
const WHY = 'Base is long because your weeks have been steady. Threshold work comes in with Build.';

/** The import as the watch gave it: "Found 56 runs since September", the 10K and the usual week. */
export function sampleImport(today: string): PaceResult {
  return rebase(RAW.cases.import, RAW._anchor, today);
}

/** Week 1 of the sample plan, one session per run day, each with the workout the watch gets. */
export function sampleWeekOne(today: string): RevealSession[] {
  const plan = samplePlan(today);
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
  const plan = samplePlan(today);
  const s = plan.summary;
  const reveal: Reveal = {
    kicker: weeksLine(s),
    title: `${s.name}, ${raceDayText(s)}`,
    phases: phaseList(s),
    predicted: s.predictedSeconds != null ? finishTime(s.predictedSeconds) : null,
    target: s.targetSeconds != null ? finishTime(s.targetSeconds) : null,
    startKm: s.startKm,
    peakKm: s.peakKm,
    starts: s.start,
    because: RAW.cases.reveal.because,
    week1: sampleWeekOne(today),
    plan: s,
  };
  return coach ? { ...reveal, coachNote: WHY } : reveal;
}
