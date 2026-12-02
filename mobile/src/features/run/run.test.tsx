// Run Detail, rendered from the server's run analysis on iOS and Android (this suite runs once per
// platform), dark and light, Coach off and on. The five fixtures are synthetic runs the server's
// analysis wrote (runDetail.fixture.json, written by scripts/run_detail_fixtures.py from the
// analysis's own answers): a Tue 1 Dec Sharpener 4 × 1 km, a 25 Nov threshold 3 × 3 km, an easy
// run, a session that stopped after three reps, and a run with no heart rate.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { Platform, processColor, StyleSheet } from 'react-native';

import { a11yElements, all, accentButtons, plainNumbers, redMarks, sharedNames, smallTargets, unnamed, type Node } from '../../testing/a11y';
import { usePersonaWeek } from '../../testing/persona/mocks';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/tokens';
import { analysedRuns, sampleRunDetail } from '../sample/runs';
import { numbersOf, type Row, type RunDetail, type RunResponse } from './model';
import { rowWords } from './StepTable';
import { RunView } from './RunView';
import { fixtureRun } from './source';

// The persona's day, the one the engines' fixtures (runs, connections) are dated from.
usePersonaWeek();

const os = Platform.OS;
const CASES = analysedRuns();
const NAMES = ['sharpener_4x1km', 'threshold_3x3km', 'easy_run', 'missed_session', 'no_hr_run'] as const;
type Name = (typeof NAMES)[number];

const COACH = (d: RunDetail) => ({ text: `How did my run on ${(d.when ?? '').split(' · ')[0]} (${d.name}) go against the plan?`, context: { activity_id: d.activity_id, date: d.date } });
/** A fixture as the app gets it; with the Coach on the server adds the run's question. */
const res = (name: Name, coach = false): RunResponse => ({ id: `fixture-${name}`, detail: coach ? { ...CASES[name], coach: COACH(CASES[name]) } : CASES[name] });
const of = (d: RunDetail, coach = false): RunResponse => ({ id: 'x', detail: coach ? { ...d, coach: COACH(d) } : d });

async function draw(r: RunResponse, { coach = false, scheme = 'dark' as 'dark' | 'light' } = {}) {
  const onShare = jest.fn(), onAsk = jest.fn();
  const utils = await render(<ThemeProvider initial={scheme}><RunView res={r} coach={coach && !!r.detail?.coach} onShare={onShare} onAsk={onAsk} /></ThemeProvider>);
  return { ...utils, onShare, onAsk };
}

const ids = (tree: unknown) => all(tree).map((n) => n.props?.testID).filter(Boolean) as string[];
const style = (n: Node) => StyleSheet.flatten(n.props.style) ?? {};
// Words only: Android's symbols draw as glyph text, which isn't something a runner reads.
const texts = (tree: unknown) => all(tree).filter((n) => n.type === 'Text')
  .flatMap((n) => (n.children ?? []).filter((c): c is string => typeof c === 'string' && /[A-Za-z0-9—]/.test(c) && !/^[a-z_]+$/.test(c)));
const textNode = (tree: unknown, t: string) => all(tree).find((n) => n.type === 'Text' && (n.children ?? []).includes(t));

/** Rep 3 of the threshold session run 11 s/km slower than its range, and the chart's third bar missed. */
const slowRep = (): RunDetail => {
  const d = CASES.threshold_3x3km;
  let work = 0;
  return {
    ...d,
    planned_and_run: d.planned_and_run!.map((r) => (r.label === 'Rep 3' ? { ...r, pace: '4:09', soft: true as const, miss: 'slow' as const, miss_text: '11 s/km slower than range' } : r)),
    chart: { ...d.chart!, parts: d.chart!.parts!.map((p) => (p.k === 'work' && ++work === 3 ? { ...p, on: false, pace: '4:09' } : p)) },
  };
};
/** Rep 2's heart rate ran over its range: the heart-rate cell is the amber one, the pace is not. */
const highRep = (): RunDetail => {
  const d = CASES.threshold_3x3km;
  return { ...d, planned_and_run: d.planned_and_run!.map((r) => (r.label === 'Rep 2' ? { ...r, soft: true as const, miss: 'high' as const, miss_text: 'HR 6 over range' } : r)) };
};

describe.each(['dark', 'light'] as const)(`Run Detail on ${os}, %s`, (scheme) => {
  it('the 1 Dec Sharpener, top to bottom: header, verdict, stat row, planned and run, insights, compare, splits, counts as done, buttons', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km', true), { scheme, coach: true });
    const order = ids(toJSON()).filter((t) => ['run-header', 'verdict', 'stats', 'planned-and-run', 'planned-chart', 'steps', 'insights', 'compare', 'splits', 'effect', 'button-Share this run', 'coach-ask'].includes(t));
    expect(order).toEqual(['run-header', 'verdict', 'stats', 'planned-and-run', 'planned-chart', 'steps', 'insights', 'compare', 'splits', 'effect', 'button-Share this run', 'coach-ask']);
    expect(screen.getAllByRole('header')[0]).toHaveTextContent('Sharpener 4 × 1 km');
    expect(screen.getByText('Quality')).toBeTruthy();
    expect(screen.getByText('Tue 1 Dec · 07:10 · Garmin Forerunner 265')).toBeTruthy();
    expect(screen.getByTestId('verdict')).toHaveTextContent('Hit all four reps on target. The last one drifted 7 bpm higher.');
    expect(screen.getByTestId('compare')).toHaveTextContent(/^Compared with last time3:50 at 160 bpm vs 3:52 at 166 on 25 Nov: quicker for a lower heart rate/);
    expect(screen.getByText('Counts as done')).toBeTruthy();
    expect(screen.getByText('The rest of the week stays as planned. Next: Thursday, Easy run 8 km.')).toBeTruthy();
  });

  it('the stat row: distance, time, rep pace with its planned range below, average rep heart rate', async () => {
    await draw(res('sharpener_4x1km'), { scheme });
    const tiles = within(screen.getByTestId('stats'));
    expect(tiles.getByLabelText('8.8 km')).toBeTruthy();
    expect(tiles.getByLabelText('42:49 time')).toBeTruthy();
    expect(tiles.getByLabelText('3:50 /km reps, 3:45–3:55 planned')).toBeTruthy();
    expect(tiles.getByLabelText('160 bpm reps')).toBeTruthy();
  });

  it('the step table: every step, recoveries as small rows, the four reps in their colour', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km'), { scheme });
    const rows = CASES.sharpener_4x1km.planned_and_run!;
    expect(rows).toHaveLength(10);
    for (const r of rows) expect(screen.getAllByLabelText(rowWords(r, '/km', true)).length).toBeGreaterThan(0);
    expect(screen.getAllByTestId('step-recovery')).toHaveLength(4);
    expect(screen.getByLabelText('Rep 1, 1 km, target 3:45–3:55, pace 3:52 per km, 156 bpm')).toBeTruthy();
    expect(screen.getAllByLabelText('Recovery, 90 s, 1:30, 7:54 per km, 148 bpm')).toHaveLength(1);
    // Never red: the table has nothing in the brand colours.
    expect(redMarks(toJSON(), scheme)).toEqual([]);
  });

  it('on target: no amber and no off-target words anywhere', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km'), { scheme });
    expect(all(toJSON()).filter((n) => style(n).color === colors[scheme].warning)).toHaveLength(0);
    expect(texts(toJSON()).join(' ')).not.toMatch(/off target|slower than range/);
  });

  it('an off-target rep is amber, in words and an icon as well as the colour, and never red', async () => {
    const { toJSON } = await draw(of(slowRep()), { scheme });
    const pace = all(toJSON()).filter((n) => n.type === 'Text' && (n.children ?? []).includes('4:09'));
    expect(pace.length).toBeGreaterThan(0);
    for (const n of pace) expect(style(n).color).toBe(colors[scheme].warning);
    const miss = textNode(toJSON(), '11 s/km slower than range')!;
    expect(style(miss).color).toBe(colors[scheme].warning);
    expect(screen.getByLabelText('Rep 3, 3 km, target 3:48–3:58, pace 4:09 per km, 168 bpm, off target: 11 s/km slower than range')).toBeTruthy();
    // The other reps keep the ordinary text colour.
    expect(style(textNode(toJSON(), '3:52')!).color).not.toBe(colors[scheme].warning);
    expect(redMarks(toJSON(), scheme)).toEqual([]);
    expect(accentButtons(toJSON(), scheme)).toBe(1);
  });

  it('a heart rate over its range is the amber cell, the pace is not', async () => {
    const { toJSON } = await draw(of(highRep()), { scheme });
    const row = within(screen.getByLabelText(/^Rep 2, .*off target: HR 6 over range$/));
    expect(row.getByText('HR 6 over range')).toBeTruthy();
    const cells = all(toJSON()).filter((n) => n.type === 'Text' && style(n).color === colors[scheme].warning).flatMap((n) => n.children ?? []);
    expect(cells).toContain('HR 6 over range');
    expect(cells).toContain(String(CASES.threshold_3x3km.planned_and_run!.find((r) => r.label === 'Rep 2')!.hr));
    expect(cells).not.toContain(CASES.threshold_3x3km.planned_and_run!.find((r) => r.label === 'Rep 2')!.pace);
  });

  it('Share this run is the screen\'s only accent fill, and nothing is red', async () => {
    for (const name of NAMES) {
      const { toJSON, unmount } = await draw(res(name, true), { scheme, coach: true });
      expect([name, accentButtons(toJSON(), scheme)]).toEqual([name, 1]);
      expect([name, redMarks(toJSON(), scheme)]).toEqual([name, []]);
      await unmount();
    }
  });
});

describe(`Run Detail on ${os}: the five runs`, () => {
  it.each(NAMES)('%s: no NaN, undefined or 0:00, every control named and at least a touch target', async (name) => {
    const { toJSON } = await draw(res(name, true), { coach: true });
    const said = [JSON.stringify(texts(toJSON())), JSON.stringify(a11yElements(toJSON()))].join(' ');
    expect(said).not.toMatch(/NaN|undefined|null|0:00/);
    const els = a11yElements(toJSON());
    expect(unnamed(els)).toEqual([]);
    expect(sharedNames(els)).toEqual([]);
    expect(smallTargets(toJSON())).toEqual([]);
  });

  it('the verdict is the server\'s sentence, word for word', async () => {
    const verdicts: Record<Name, string> = {
      sharpener_4x1km: 'Hit all four reps on target. The last one drifted 7 bpm higher.',
      threshold_3x3km: 'Hit all three reps on target. Heart rate held steady across them.',
      easy_run: 'Easy effort held all the way. HR 130⁠–⁠142, inside your easy range.',
      missed_session: 'Ran three of four reps, all on target. The last one drifted 5 bpm higher.',
      no_hr_run: 'Hit all four reps on target.',
    };
    for (const name of NAMES) {
      const { unmount } = await draw(res(name));
      expect([name, screen.getByTestId('verdict').props.children]).toEqual([name, verdicts[name]]);
      await unmount();
    }
  });

  it('the 25 Nov threshold: three reps, even pacing, no drift, nothing to compare with', async () => {
    await draw(res('threshold_3x3km'));
    expect(screen.getByTestId('insight-evenness')).toBeTruthy();
    expect(screen.queryByTestId('insight-drift')).toBeNull();
    expect(screen.queryByTestId('compare')).toBeNull();
    expect(screen.getByLabelText('Rep 1, 3 km, target 3:48–3:58, pace 3:53 per km, 164 bpm')).toBeTruthy();
  });

  it('an easy run: verdict, stats, pace at heart rate against recent easy runs, splits. No chart, no step table', async () => {
    const { toJSON } = await draw(res('easy_run'));
    const order = ids(toJSON()).filter((t) => ['verdict', 'stats', 'easy-trend', 'splits', 'effect'].includes(t));
    expect(order).toEqual(['verdict', 'stats', 'easy-trend', 'splits', 'effect']);
    for (const gone of ['planned-and-run', 'planned-chart', 'steps', 'insights', 'compare']) expect(screen.queryByTestId(gone)).toBeNull();
    expect(screen.getByText('Against your recent easy runs')).toBeTruthy();
    expect(screen.getByText('Easy running is getting quicker.')).toBeTruthy();
    expect(screen.getByText(/^Today's 8 km: 5:20 at 137 bpm\. Your 4 easy runs 3 to 7 weeks ago averaged 5:25 at 142 bpm/)).toBeTruthy();
    expect(screen.getByLabelText('137 bpm avg, 120–145 easy range')).toBeTruthy();
  });

  it('a session that stopped after three reps: what was done of what was planned, Not run rows, part of the session, amber and no red', async () => {
    const { toJSON } = await draw(res('missed_session'));
    expect(screen.getByTestId('verdict').props.children).toMatch(/^Ran three of four reps, all on target\./);
    expect(screen.getByLabelText('Rep 4, Not run, target 3:45–3:55')).toBeTruthy();
    expect(screen.getByLabelText('Cool down, Not run, target 120–145 bpm')).toBeTruthy();
    expect(screen.getByText('Part of the session')).toBeTruthy();
    expect(screen.getByText('Covered 5.4 of 9.2 km of Sharpener 4 × 1 km. The plan still shows it as not done.')).toBeTruthy();
    expect(screen.queryByTestId('compare')).toBeNull();
    expect(screen.queryByTestId('easy-trend')).toBeNull();
    expect(redMarks(toJSON(), 'dark')).toEqual([]);
  });

  it('a run with no heart rate: no HR tile, no HR column, no HR in any row, and the compare line without it', async () => {
    const { toJSON } = await draw(res('no_hr_run'));
    expect(within(screen.getByTestId('stats')).queryByText('bpm reps')).toBeNull();
    expect(CASES.no_hr_run.stats).toHaveLength(3);
    expect(texts(toJSON())).not.toContain('HR');
    // Only the plan's own heart-rate targets (the warm-up's 120–145 bpm) are left; no measured one.
    expect(a11yElements(toJSON()).map((e) => e.label).join(' | ')).not.toMatch(/per km, \d+ bpm/);
    expect(screen.getByLabelText('Rep 1, 1 km, target 3:45–3:55, pace 3:52 per km')).toBeTruthy();
    expect(screen.getByTestId('compare')).toHaveTextContent(/3:50 vs 3:52 on 25 Nov: quicker/);
    await fireEvent.press(screen.getByTestId('splits-toggle'));
    expect(within(screen.getByTestId('splits-table')).queryByText('HR')).toBeNull();
  });
});

describe(`Run Detail on ${os}: splits`, () => {
  it('collapsed until opened, then the table, and shut again', async () => {
    await draw(res('sharpener_4x1km'));
    const toggle = screen.getByTestId('splits-toggle');
    expect(toggle.props.accessibilityState).toEqual({ expanded: false });
    expect(toggle.props.accessibilityLabel).toBe('Splits, 8.8 km');
    expect(screen.queryByTestId('splits-table')).toBeNull();
    await fireEvent.press(toggle);
    expect(screen.getByTestId('splits-toggle').props.accessibilityState).toEqual({ expanded: true });
    const table = within(screen.getByTestId('splits-table'));
    expect(table.getByLabelText('Km 1, 5:21, 125 bpm')).toBeTruthy();
    expect(table.getByLabelText('Jogs, 6:00 for 0.8 km, 150 bpm')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('splits-toggle'));
    expect(screen.queryByTestId('splits-table')).toBeNull();
  });

  it('is collapsed by default on every run that has splits', async () => {
    for (const name of NAMES) {
      const { unmount } = await draw(res(name));
      expect([name, screen.queryByTestId('splits-table')]).toEqual([name, null]);
      await unmount();
    }
  });

  it('a split with no heart rate says "—"', async () => {
    const d = CASES.sharpener_4x1km;
    await draw(of({ ...d, splits: d.splits!.map((s, i) => (i === 2 ? { ...s, hr: undefined } : s)) }));
    await fireEvent.press(screen.getByTestId('splits-toggle'));
    expect(within(screen.getByTestId('splits-table')).getByLabelText('Km 3, 3:51')).toBeTruthy();
    expect(within(screen.getByTestId('splits-table')).getAllByText('—')).toHaveLength(1);
  });
});

describe(`Run Detail on ${os}: what was removed is gone`, () => {
  it.each(NAMES)('%s: no map, no chart tabs or scrub, no zones, no cadence or elevation, no "Planned vs actual", no debrief', async (name) => {
    const { toJSON } = await draw(res(name, true), { coach: true });
    const gone = ['route-map', 'charts', 'scrub-area', 'zones', 'planned', 'debrief', 'debrief-text', 'debrief-toggle', 'thumb-up', 'thumb-down', 'ask-run', 'share',
      'metric-paceHr', 'metric-cadence', 'metric-elevation', 'chart-pace', 'chart-hr', 'chart-cadence', 'chart-elevation', 'takeaway-pace', 'takeaway-hr', 'takeaway-cadence'];
    expect(ids(toJSON()).filter((t) => gone.includes(t) || /^(planned-|takeaway-|scrub-|metric-)/.test(t) && t !== 'planned-and-run' && t !== 'planned-chart')).toEqual([]);
    expect(texts(toJSON()).join(' | ')).not.toMatch(/Route map|Cadence|Elev|Zone|Planned vs actual|Pace \+ HR|Coach debrief|Ask about this run/i);
  });
});

describe(`Run Detail on ${os}: the Coach`, () => {
  it('off: no Ask the coach, nothing of the Coach\'s, even when the server sent the question', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km', true), { coach: false });
    expect(screen.queryByTestId('coach-ask')).toBeNull();
    expect(screen.queryByText('Ask the coach')).toBeNull();
    expect(texts(toJSON()).join(' ')).not.toMatch(/coach/i);
  });

  it('on: Ask the coach is the second, tonal button; Share this run is first', async () => {
    const { toJSON, onAsk, onShare } = await draw(res('sharpener_4x1km', true), { coach: true });
    const ask = within(screen.getByTestId('coach-ask')).getByTestId('button-Ask the coach');
    expect(style(ask as unknown as Node).backgroundColor).toBe(colors.dark.button);
    expect(accentButtons(toJSON(), 'dark')).toBe(1);
    await fireEvent.press(ask);
    expect(onAsk).toHaveBeenCalledTimes(1);
    await fireEvent.press(screen.getByTestId('button-Share this run'));
    expect(onShare).toHaveBeenCalledTimes(1);
  });

  it('on but the server sent no question (its Coach is off): no button', async () => {
    await draw(res('sharpener_4x1km'), { coach: true });
    expect(screen.queryByTestId('coach-ask')).toBeNull();
    expect(screen.getByTestId('button-Share this run')).toBeTruthy();
  });

  it('on and off: every number is the same, and on adds only the button', async () => {
    for (const name of NAMES) {
      expect([name, numbersOf(res(name, true))]).toEqual([name, numbersOf(res(name))]);
      const off = await draw(res(name), { coach: false });
      const offNumbers = plainNumbers(off.toJSON()), offTexts = texts(off.toJSON());
      await off.unmount();
      const on = await draw(res(name, true), { coach: true });
      expect([name, plainNumbers(on.toJSON())]).toEqual([name, offNumbers]);
      expect([name, texts(on.toJSON()).filter((t) => t !== 'Ask the coach')]).toEqual([name, offTexts]);
      await on.unmount();
    }
  });
});

describe(`Run Detail on ${os}: the chart`, () => {
  it('one bar per step: a dashed planned box and a shaded band for every rep, the caption listing the rep paces', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km'));
    const chart = screen.getByTestId('planned-chart');
    expect(chart.props.accessibilityLabel).toBe('All four reps inside the target: 3:52, 3:50, 3:49 and 3:48.');
    expect(within(chart).getByText('All four reps inside the target: 3:52, 3:50, 3:49 and 3:48.')).toBeTruthy();
    const parts = CASES.sharpener_4x1km.chart!.parts!;
    expect(parts).toHaveLength(10);
    const nodes = all(toJSON()).filter((n) => /^RNSVGRect$/.test(n.type));
    const dashed = nodes.filter((n) => n.props.strokeDasharray);
    expect(dashed).toHaveLength(4);
    // Rects: per rep a planned box, a band and the bar; every other step one bar.
    expect(nodes).toHaveLength(4 * 3 + 6);
    // The key names each mark, so colour is never the only signal.
    for (const w of ['Planned', 'Target 3:45–3:55', 'Your rep']) expect(within(chart).getByText(w)).toBeTruthy();
  });

  it('a rep that missed its target is drawn in amber, not the session colour', async () => {
    const { toJSON } = await draw(of(slowRep()), { scheme: 'dark' });
    const fills = all(toJSON()).filter((n) => /^RNSVGRect$/.test(n.type)).map((n) => n.props.fill?.payload);
    expect(fills.filter((f) => f === processColor(colors.dark.warning))).toHaveLength(1);
    await draw(res('threshold_3x3km'), { scheme: 'dark' });
    expect(all(screen.toJSON()).filter((n) => /^RNSVGRect$/.test(n.type)).filter((n) => n.props.fill?.payload === processColor(colors.dark.warning))).toHaveLength(0);
  });

  it('drawn only for a structured session: not on an easy run, and not when the server sent no bars', async () => {
    const easy = await draw(res('easy_run'));
    expect(screen.queryByTestId('planned-chart')).toBeNull();
    await easy.unmount();
    await draw(of({ ...CASES.sharpener_4x1km, chart: undefined }));
    expect(screen.queryByTestId('planned-chart')).toBeNull();
    expect(screen.getByTestId('steps')).toBeTruthy();
  });
});

describe(`Run Detail on ${os}: missing data`, () => {
  it('no plan match: header, verdict, stats and splits, "Not on the plan"; no chart, no table, no insights', async () => {
    const d: RunDetail = { ...CASES.easy_run, view: 'plain', planned_and_run: undefined, chart: undefined, easy_trend: undefined, alignment: undefined,
      type: 'run', type_label: 'Run', colour: 'easy', effect: { head: 'Not on the plan', sub: 'This run was not part of your plan.' } };
    const { toJSON } = await draw(of(d));
    expect(screen.getByText('Not on the plan')).toBeTruthy();
    for (const gone of ['planned-and-run', 'steps', 'insights', 'compare', 'easy-trend']) expect(screen.queryByTestId(gone)).toBeNull();
    expect(screen.getByTestId('splits-toggle')).toBeTruthy();
    expect(screen.getByTestId('stats')).toBeTruthy();
    expect(texts(toJSON()).join(' ')).not.toMatch(/NaN|undefined/);
  });

  it('an unplanned run Garmin reads as easy: the easy sections, and "Not on the plan" is a plain note with no completion tick', async () => {
    const d: RunDetail = { ...CASES.easy_run, effect: { head: 'Not on the plan', sub: 'It counts toward this week’s distance. Nothing on the plan changes.' } };
    await draw(of(d));
    expect(d.view).toBe('easy');
    expect(screen.getByTestId('easy-trend')).toBeTruthy();
    expect(screen.getByText('Not on the plan')).toBeTruthy();
    expect(screen.queryByTestId('effect-tick')).toBeNull();
  });

  it('the tick is only for a run that counts as done: the easy fixture has it, the part of a session and the no-plan notes do not', async () => {
    const first = await draw(res('easy_run'));
    expect(screen.getByText('Counts as done')).toBeTruthy();
    expect(screen.getByTestId('effect-tick')).toBeTruthy();
    await first.unmount();
    await draw(res('missed_session'));
    expect(screen.getByText('Part of the session')).toBeTruthy();
    expect(screen.queryByTestId('effect-tick')).toBeNull();
  });

  it('compared with last time: when the earlier session was built differently the server says so, under the sentence', async () => {
    const first = await draw(res('sharpener_4x1km'));
    expect(screen.getByTestId('compare-note')).toHaveTextContent('Threshold 3 × 3 km had longer reps, so the two are not like for like.');
    await first.unmount();
    const same: RunDetail = { ...CASES.sharpener_4x1km, compare: { ...CASES.sharpener_4x1km.compare!, note: undefined } };
    await draw(of(same));
    expect(screen.queryByTestId('compare-note')).toBeNull();
    expect(screen.getByTestId('compare')).toBeTruthy();
  });

  it('laps that did not line up: the run is shown as recorded, with the server\'s note and no table', async () => {
    const d: RunDetail = { ...CASES.sharpener_4x1km, view: 'plain', planned_and_run: undefined, chart: undefined, insights: undefined, compare: undefined,
      alignment: { status: 'none', extra_laps: 0, joined: 0, note: 'The laps didn’t line up with the planned steps, so this run is shown as it was recorded.' } };
    await draw(of(d));
    expect(screen.getByTestId('alignment-note')).toHaveTextContent('The laps didn’t line up with the planned steps, so this run is shown as it was recorded.');
    expect(screen.queryByTestId('steps')).toBeNull();
  });

  it('a hand-pressed lap: the extra lap is a small row where it was run, and the note says so', async () => {
    const rows: Row[] = [...CASES.sharpener_4x1km.planned_and_run!];
    rows.splice(3, 0, { label: 'Extra lap', kind: 'extra', compact: true, note: 'Not part of the plan', duration: '0:20', pace: '5:00', hr: 150, colour: 'easy' });
    await draw(of({ ...CASES.sharpener_4x1km, planned_and_run: rows, alignment: { status: 'loose', extra_laps: 1, joined: 0, note: '1 extra lap isn’t part of the plan.' } }));
    expect(screen.getByLabelText('Extra lap, Not part of the plan, 0:20, 5:00 per km, 150 bpm')).toBeTruthy();
    expect(screen.getByTestId('alignment-note')).toHaveTextContent('1 extra lap isn’t part of the plan.');
  });

  it('a row with no pace or heart rate reads "—", not a number', async () => {
    const rows = CASES.sharpener_4x1km.planned_and_run!.map((r) => (r.label === 'Rep 2' ? { ...r, pace: undefined, hr: undefined, target: undefined } : r));
    const { toJSON } = await draw(of({ ...CASES.sharpener_4x1km, planned_and_run: rows }));
    const row = within(screen.getByLabelText('Rep 2, 1 km'));
    expect(row.getAllByText('—')).toHaveLength(3);
    expect(texts(toJSON()).join(' ')).not.toMatch(/NaN|undefined|0:00/);
  });

  it('a stat with no value reads "—"', async () => {
    await draw(of({ ...CASES.sharpener_4x1km, stats: [{ v: '', l: 'km' }, { v: '42:49', l: 'time' }] }));
    expect(within(screen.getByTestId('stats')).getByLabelText('— km')).toBeTruthy();
  });

  it('an older server (no analysis): the title, the type, distance and time, and a plain line. No numbers of our own', async () => {
    const older: RunResponse = { id: '1', title: '6 × 800 m', when: 'Wed 25 Nov · 06:30', typeLabel: 'Intervals', type: 'intervals', totalKm: 11.2, duration: '57:04' };
    const { toJSON } = await draw(older);
    expect(screen.getByText('6 × 800 m')).toBeTruthy();
    expect(screen.getByLabelText('11.2 km')).toBeTruthy();
    expect(screen.getByLabelText('57:04 time')).toBeTruthy();
    expect(screen.getByText('The full run analysis isn’t available yet.')).toBeTruthy();
    for (const gone of ['planned-and-run', 'insights', 'compare', 'splits', 'effect', 'verdict', 'button-Share this run']) expect(screen.queryByTestId(gone)).toBeNull();
    expect(accentButtons(toJSON(), 'dark')).toBe(0);
  });

  it('an older server with nothing at all: dashes, never "undefined"', async () => {
    const { toJSON } = await draw({ id: '1' });
    expect(texts(toJSON()).join(' ')).not.toMatch(/NaN|undefined/);
    expect(screen.getAllByText('—').length).toBeGreaterThan(0);
  });
});

describe(`Run Detail on ${os}: the sample`, () => {
  it('a sample week\'s intervals run opens as the Sharpener, on the day and at the time the list says', () => {
    const r = fixtureRun('2026-11-25-intervals')!.detail!;
    expect(r.name).toBe('Sharpener 4 × 1 km');
    expect(r.when).toBe('Wed 25 Nov · 06:30');
    expect(r.share_text).toMatch(/^Sharpener 4 × 1 km, Wed 25 Nov: Hit all four reps on target/);
    expect(r.coach?.text).toBe('How did my run on Wed 25 Nov (Sharpener 4 × 1 km) go against the plan?');
    expect(r.verdict).toBe(CASES.sharpener_4x1km.verdict);
  });
  it('an easy sample run opens as the easy run; an unknown id is not in the sample', () => {
    expect(fixtureRun('2026-11-24-easy')!.detail!.view).toBe('easy');
    expect(fixtureRun('2026-11-24-easy')!.detail!.when).toBe('Tue 24 Nov · 07:10');
    expect(fixtureRun('nope')).toBeNull();
    expect(sampleRunDetail('2026-11-27', 'fixture-nope')).toBeNull();
  });
  it('fixture-<name> opens a fixture with its own dates', () => {
    expect(fixtureRun('fixture-sharpener_4x1km')!.detail!.when).toBe('Tue 1 Dec · 07:10');
    expect(fixtureRun('fixture-sharpener_4x1km')!.detail!.compare!.day_text).toBe('25 Nov');
  });
});

describe.each(NAMES)(`snapshot: Run Detail %s on ${os}`, (name) => {
  it('dark', async () => {
    const { toJSON } = await draw(res(name, true), { coach: true });
    expect(toJSON()).toMatchSnapshot(`run-${name}-dark-${os}`);
  });
  it('light, Coach off', async () => {
    const { toJSON } = await draw(res(name), { scheme: 'light' });
    expect(toJSON()).toMatchSnapshot(`run-${name}-light-${os}`);
  });
});
