import { describe, expect, it } from '@jest/globals';

import DETAILS from './runDetail.fixture.json';
import type { RunDetail, Split } from './model';
import { splitTable, stepSpans, type SplitRow } from './splitRows';

const RUNS = (DETAILS as unknown as { cases: Record<string, RunDetail> }).cases;
const rowsOf = (t: ReturnType<typeof splitTable>) => t.items.filter((x): x is SplitRow => x.kind === 'split');

describe('the splits table', () => {
  it('lays the steps end to end in km, leaving the recoveries out as the km splits do', () => {
    const spans = stepSpans(RUNS.sharpener_4x1km.planned_and_run!);
    expect(spans.map((s) => [s.phase, Math.round(s.from * 10) / 10, Math.round(s.to * 10) / 10]))
      .toEqual([['warmup', 0, 2], ['reps', 2, 3], ['reps', 3, 4], ['reps', 4, 5], ['reps', 5, 6], ['cooldown', 6, 8]]);
  });
  it('groups a rep session Warm-up, Reps, Cool-down, and marks each rep km in its target', () => {
    const d = RUNS.sharpener_4x1km;
    const t = splitTable(d, d.splits!);
    expect(t.items.filter((x) => x.kind === 'group').map((x) => (x as { label: string }).label)).toEqual(['Warm-up', 'Reps · 4 × 1 km', 'Cool-down']);
    const rows = rowsOf(t);
    expect(rows.map((r) => r.phase)).toEqual(['warmup', 'warmup', 'reps', 'reps', 'reps', 'reps', 'cooldown', 'cooldown']);
    expect(rows.filter((r) => r.phase === 'reps').every((r) => r.onTarget === true)).toBe(true);
    expect(rows[2].spoken).toBe('Km 3, 3:51 per km, 156 bpm, Rep 1, in target');
  });
  it('says a rep off its target in words, not colour alone', () => {
    const d = RUNS.sharpener_4x1km;
    const rows = d.planned_and_run!.map((r) => (r.label === 'Rep 2' ? { ...r, soft: true as const } : r));
    const t = rowsOf(splitTable({ ...d, planned_and_run: rows }, d.splits!));
    expect(t[3]).toMatchObject({ onTarget: false });
    expect(t[3].spoken).toMatch(/Rep 2, off target$/);
  });
  it('moves the recovery jogs out of the columns, to a muted line under the table', () => {
    const d = RUNS.sharpener_4x1km;
    const t = splitTable(d, d.splits!);
    expect(rowsOf(t).some((r) => r.km === 'Recoveries')).toBe(false);
    expect(t.extras).toEqual([{ key: 'x8', text: 'Recovery jogs · 6:00 for 0.8 km · 150 bpm', spoken: 'Recovery jogs, 6:00 for 0.8 km, 150 bpm' }]);
  });
  it('keeps a last part-km’s pace in the Pace column, its distance in the Km cell and its time under it', () => {
    const d = RUNS.easy_run;
    const splits: Split[] = [...d.splits!, { km: '0.7', time: '3:36', pace: '5:08', hr: 143, partial: true }];
    const last = rowsOf(splitTable(d, splits)).pop()!;
    expect(last).toMatchObject({ km: '0.7 km', sub: 'in 3:36', pace: '5:08', hr: 143, phase: null });
    expect(last.spoken).toBe('Last 0.7 km, in 3:36, 5:08 per km, 143 bpm');
  });
  it('an easy run has no groups, and a run with no heart rate drops the column', () => {
    expect(splitTable(RUNS.easy_run, RUNS.easy_run.splits!).items.every((x) => x.kind === 'split')).toBe(true);
    const t = splitTable(RUNS.no_hr_run, RUNS.no_hr_run.splits!);
    expect(t.hasHr).toBe(false);
    expect(rowsOf(t).every((r) => r.hr == null)).toBe(true);
    expect(t.extras[0].text).toBe('Recovery jogs · 6:00 for 0.8 km');
  });
  it('strides are a line under the table too', () => {
    const d = RUNS.easy_run;
    const t = splitTable(d, [...d.splits!, { km: 'Strides', time: '2:00', pace: '4:37 (6 × 20 s)', hr: 150, strides: true }]);
    expect(t.extras.map((e) => e.text)).toEqual(['Strides · 4:37 (6 × 20 s) · 150 bpm']);
  });
});
