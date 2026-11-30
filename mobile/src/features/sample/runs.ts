// The sample runner's recorded runs: the post-run engine's output for the persona
// (runs.fixture.json, written by scripts/domain_fixtures.py), moved into the device's own
// week so "Wed 25 Nov" is this week's Wednesday and a run's id carries its real date.
import type { RunVM } from '../run/model';
import FIXTURE from '../run/runs.fixture.json';
import { rebase } from './rebase';

const RAW = FIXTURE as unknown as { _anchor: string; cases: Record<string, RunVM> };

const memo = new Map<string, Record<string, RunVM>>();

/** The sample's runs by id, dated for the week of `today`. */
export function sampleRuns(today: string): Record<string, RunVM> {
  let cases = memo.get(today);
  if (!cases) {
    cases = rebase(RAW.cases, RAW._anchor, today);
    memo.set(today, cases);
  }
  return cases;
}

/** The runs with their dates as the engine wrote them (anchored), for the charts and series, which hold none. */
export const rawRuns = (): Record<string, RunVM> => RAW.cases;

/** The sample run of a type in `today`'s week (the one Wednesday's intervals, say), or null. */
export function sampleRunOf(today: string, type: RunVM['type']): RunVM | null {
  return Object.values(sampleRuns(today)).find((r) => r.type === type) ?? null;
}

/** The post-run view model for a run id, or null when the sample has none. */
export function sampleRun(today: string, id: string): RunVM | null {
  return sampleRuns(today)[id] ?? null;
}
