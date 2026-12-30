// Run Detail, rendered from the server's run analysis on iOS and Android (this suite runs once per
// platform), dark and light, Coach off and on. The five fixtures are synthetic runs the server's
// analysis wrote (runDetail.fixture.json, written by scripts/run_detail_fixtures.py from the
// analysis's own answers): a Tue 1 Dec Sharpener 4 × 1 km, a 25 Nov threshold 3 × 3 km, an easy
// run, a session that stopped after three reps, and a run with no heart rate.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { useState } from 'react';
import { Platform, processColor, StyleSheet } from 'react-native';

import { a11yElements, all, accentButtons, plainNumbers, redMarks, sharedNames, smallTargets, unnamed, type Node } from '../../testing/a11y';
import DETAILS from './runDetail.fixture.json';
import { usePersonaWeek } from '../../testing/persona/mocks';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors, sessionType, tones } from '../../theme/calm';
import { analysedRuns, sampleRunDetail } from '../sample/runs';
import { compareSentence, numbersOf, paceOf, runQuestion, runStatus, type Row, type RunDetail, type RunResponse } from './model';
import { CHART_HEIGHT, chartWords, paceScale } from './PlannedChart';
import { ShareRunButton, shareContent } from './RunScreen';
import { KmChart, kmWords } from './KmChart';
import { legendMarks, rowMark, rowWords } from './StepTable';
import { RunView } from './RunView';
import type { FeelLevel, RunFeel } from '../coach/model';
import { afterText } from '../today/coachNote';
import { fixtureRun } from './source';

// The persona's day, the one the engines' fixtures (runs, connections) are dated from.
usePersonaWeek();

const os = Platform.OS;
const CASES = analysedRuns();
const NAMES = ['sharpener_4x1km', 'threshold_3x3km', 'easy_run', 'missed_session', 'no_hr_run'] as const;
type Name = (typeof NAMES)[number];
const TAKES = (DETAILS as unknown as { takes: Record<Name, string> }).takes;

const COACH = (d: RunDetail) => ({ text: `How did my run on ${(d.when ?? '').split(' · ')[0]} (${d.name}) go against the plan?`, context: { activity_id: d.activity_id, date: d.date } });
/** A fixture as the app gets it; with the Coach on the server adds its take and the run's question. */
const res = (name: Name, coach = false): RunResponse => ({ id: `fixture-${name}`, detail: coach ? { ...CASES[name], take: TAKES[name], coach: COACH(CASES[name]) } : CASES[name] });
const of = (d: RunDetail, coach = false): RunResponse => ({ id: 'x', detail: coach ? { ...d, coach: COACH(d) } : d });

async function draw(r: RunResponse, { coach = false, } = {}) {
  const onAsk = jest.fn();
  const utils = await render(<ThemeProvider><RunView res={r} coach={coach && !!r.detail} onAsk={onAsk} /></ThemeProvider>);
  return { ...utils, onAsk };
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

describe.each(['dark'] as const)(`Run Detail on ${os}, %s`, (scheme) => {
  it('the 1 Dec Sharpener, top to bottom: caps line and name, status line with counts as done, verdict, the take as its second line, Ask the coach, then numbers only: stats card, planned and run, last time, splits', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km', true), { coach: true });
    const order = ids(toJSON()).filter((t) => ['run-header', 'run-status', 'verdict', 'coach-line', 'run-coach', 'coach-ask', 'stats-card', 'planned-and-run', 'planned-chart', 'steps', 'compare', 'splits'].includes(t));
    expect(order).toEqual(['run-header', 'run-status', 'verdict', 'coach-line', 'run-coach', 'coach-ask', 'stats-card', 'planned-and-run', 'planned-chart', 'steps', 'compare', 'splits']);
    // What the run meant is said once, at the top: no second commentary card under the numbers.
    for (const gone of ['what-it-shows', 'insights']) expect(screen.queryByTestId(gone)).toBeNull();
    expect(screen.getAllByRole('header')[0]).toHaveTextContent('Sharpener 4 × 1 km');
    expect(screen.getByText('Quality')).toBeTruthy();
    expect(screen.getByText('Tue 1 Dec · 07:10 · ')).toBeTruthy();
    // Garmin's attribution stays on the screen, under the stats.
    expect(screen.getByTestId('credit')).toHaveTextContent('Garmin Forerunner 265');
    expect(screen.getByTestId('run-status')).toHaveTextContent(/^On target/);
    expect(screen.getByTestId('verdict')).toHaveTextContent('Hit all four reps on target. The last one drifted 7 bpm higher.');
    // Last time is a table, with the server's caveat (not like for like) under it.
    expect(screen.getByTestId('compare')).toHaveTextContent(/^Last time/);
    expect(screen.getByTestId('run-status')).toHaveTextContent('On target · Counts as done');
  });

  it('the stats card: distance, time, rep pace and rep heart rate, then "Rep plan" from the target band', async () => {
    await draw(res('sharpener_4x1km'), {});
    const tiles = within(screen.getByTestId('stats'));
    expect(tiles.getByLabelText('8.8 km')).toBeTruthy();
    expect(tiles.getByLabelText('42:49 time')).toBeTruthy();
    expect(tiles.getByLabelText('3:50 /km reps, 3:45–3:55 planned')).toBeTruthy();
    expect(tiles.getByLabelText('160 bpm reps')).toBeTruthy();
    // The card's plan line replaces the tile's own, so it is said once.
    expect(tiles.queryByText('3:45–3:55 planned')).toBeNull();
    expect(screen.getByTestId('rep-plan')).toHaveTextContent('Rep plan 3:45–3:55 /km');
    expect(screen.getByText('target 3:45–3:55 /km')).toBeTruthy();
  });

  it('an easy run has no target band: its tile keeps the easy range, and no Rep plan line', async () => {
    await draw(res('easy_run'), {});
    expect(within(screen.getByTestId('stats')).getByText('120–145 easy range')).toBeTruthy();
    expect(screen.queryByTestId('rep-plan')).toBeNull();
  });

  it('the step table: every step, recoveries as small rows, a check on each rep in its target and none on the warm-up', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km'), {});
    const rows = CASES.sharpener_4x1km.planned_and_run!;
    expect(rows).toHaveLength(10);
    for (const r of rows) expect(screen.getAllByLabelText(rowWords(r, '/km', true)).length).toBeGreaterThan(0);
    expect(screen.getAllByTestId('step-recovery')).toHaveLength(4);
    expect(screen.getByLabelText('Rep 1, 1 km, target 3:45–3:55, pace 3:52 per km, 156 bpm')).toBeTruthy();
    expect(screen.getAllByLabelText('Recovery, 90 s, 1:30, 7:54 per km, 148 bpm')).toHaveLength(1);
    for (const n of [1, 2, 3, 4]) expect(screen.getByTestId(`mark-Rep ${n}`)).toBeTruthy();
    expect(screen.queryByTestId('mark-Warm up')).toBeNull();
    expect(screen.queryByTestId('mark-Cool down')).toBeNull();
    // The key names the marks, so colour is never the only signal.
    expect(within(screen.getByTestId('steps-legend')).getByText('in target')).toBeTruthy();
    expect(within(screen.getByTestId('steps-legend')).getByText('short of target')).toBeTruthy();
    // Never red: the table has nothing in the brand colours.
    expect(redMarks(toJSON(), scheme)).toEqual([]);
  });

  it('on target: no amber words or figures, and the status says On target', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km'), {});
    expect(all(toJSON()).filter((n) => style(n).color === colors.warn)).toHaveLength(0);
    expect(texts(toJSON()).join(' ')).not.toMatch(/slower than range|Slightly off/);
    expect(screen.getByTestId('run-status')).toHaveTextContent(/^On target/);
  });

  it('an off-target rep: amber pace, a "!" mark named short of target, "Slightly off" over the verdict, the miss in its spoken words, never red', async () => {
    const { toJSON } = await draw(of(slowRep()), {});
    const pace = all(toJSON()).filter((n) => n.type === 'Text' && (n.children ?? []).includes('4:09'));
    expect(pace.length).toBeGreaterThan(0);
    for (const n of pace) expect(style(n).color).toBe(colors.warn);
    expect(screen.getByTestId('mark-Rep 3')).toBeTruthy();
    expect(screen.getByLabelText('Rep 3, short of target')).toBeTruthy();
    expect(screen.getByTestId('rep-mark-2', { includeHiddenElements: true }).props.accessibilityLabel).toBe('Rep 3, short of target');
    expect(screen.getByTestId('run-status')).toHaveTextContent(/^Slightly off/);
    expect(screen.getByLabelText('Rep 3, 3 km, target 3:48–3:58, pace 4:09 per km, 168 bpm, short of target: 11 s/km slower than range')).toBeTruthy();
    // The other reps keep the ordinary text colour.
    expect(style(textNode(toJSON(), '3:52')!).color).not.toBe(colors.warn);
    expect(redMarks(toJSON(), scheme)).toEqual([]);
    // No accent with the Coach off: the one primary is Ask the coach.
    expect(accentButtons(toJSON(), scheme)).toBe(0);
  });

  it('a heart rate over its range is the amber cell, the pace is not, with the "!" mark and the two-mark key', async () => {
    const { toJSON } = await draw(of(highRep()), {});
    expect(screen.getByLabelText(/^Rep 2, .*short of target: HR 6 over range$/)).toBeTruthy();
    const cells = all(toJSON()).filter((n) => n.type === 'Text' && style(n).color === colors.warn).flatMap((n) => n.children ?? []);
    expect(cells).toContain(String(CASES.threshold_3x3km.planned_and_run!.find((r) => r.label === 'Rep 2')!.hr));
    expect(cells).not.toContain(CASES.threshold_3x3km.planned_and_run!.find((r) => r.label === 'Rep 2')!.pace);
    expect(within(screen.getByTestId('steps-legend')).getByText('short of target')).toBeTruthy();
    expect(within(screen.getByTestId('steps-legend')).queryByText('heart rate high')).toBeNull();
  });

  it('Ask the coach is the screen\'s only accent fill with the Coach on, there is none with it off, and nothing is red', async () => {
    for (const name of NAMES) {
      const on = await draw(res(name, true), { coach: true });
      expect([name, accentButtons(on.toJSON(), scheme)]).toEqual([name, 1]);
      expect([name, redMarks(on.toJSON(), scheme)]).toEqual([name, []]);
      await on.unmount();
      const off = await draw(res(name), {});
      expect([name, accentButtons(off.toJSON(), scheme)]).toEqual([name, 0]);
      await off.unmount();
    }
  });
});

describe(`Run Detail on ${os}: status and comparison words`, () => {
  it('the status is read from the step table: slow rep -> Slightly off, all in target -> On target, a session that stopped short or a run with no reps -> none', () => {
    expect(runStatus(slowRep())).toEqual({ tone: 'warn', word: 'Slightly off' });
    expect(runStatus(highRep())).toEqual({ tone: 'warn', word: 'Slightly off' });
    expect(runStatus(CASES.sharpener_4x1km)).toEqual({ tone: 'good', word: 'On target' });
    expect(runStatus(CASES.missed_session)).toBeNull();
    expect(runStatus({ ...CASES.sharpener_4x1km, planned_and_run: undefined })).toBeNull();
    expect(runStatus({ ...CASES.sharpener_4x1km, view: 'plain' })).toBeNull();
  });

  it('the comparison sentence is put together from the two differences only when the server added no caveat', () => {
    const c = CASES.sharpener_4x1km.compare!;
    expect(compareSentence(c)).toBeNull();
    expect(compareSentence({ ...c, note: undefined })).toBe('2 s/km quicker than on 25 Nov, at 6 bpm lower heart rate.');
    expect(compareSentence({ ...c, note: undefined, pace_delta_s: 3, hr_delta: 0 })).toBe('3 s/km slower than on 25 Nov, at the same heart rate.');
    expect(compareSentence({ ...c, note: undefined, pace_delta_s: 0, hr_delta: 4 })).toBe('The same pace as on 25 Nov, at 4 bpm higher heart rate.');
    // No heart rate on the run: no sentence of the app's, the server's line stands.
    expect(compareSentence({ ...CASES.no_hr_run.compare!, note: undefined })).toBeNull();
  });

  it('drawn: the table only (the take says what it means), the earlier day against today', async () => {
    await draw(of({ ...CASES.sharpener_4x1km, compare: { ...CASES.sharpener_4x1km.compare!, note: undefined } }));
    expect(screen.queryByText('2 s/km quicker than on 25 Nov, at 6 bpm lower heart rate.')).toBeNull();
    const table = within(screen.getByTestId('compare-table'));
    expect(table.getByLabelText('Rep pace: 25 Nov 3:52 /km, today 3:50 /km')).toBeTruthy();
    expect(table.getByLabelText('Rep HR: 25 Nov 166 bpm, today 160 bpm')).toBeTruthy();
  });

  it('m:ss for a band edge', () => {
    expect(paceOf(225)).toBe('3:45');
    expect(paceOf(605)).toBe('10:05');
  });
});

describe(`Run Detail on ${os}: the header share`, () => {
  it('a small icon button named "Share this run", only when the server sent something to share', async () => {
    const onShare = jest.fn();
    await render(<ThemeProvider><ShareRunButton detail={CASES.sharpener_4x1km} onShare={onShare} /></ThemeProvider>);
    const button = screen.getByTestId('run-share');
    expect(button.props.accessibilityLabel).toBe('Share this run');
    await fireEvent.press(button);
    expect(onShare).toHaveBeenCalledTimes(1);
    await render(<ThemeProvider><ShareRunButton detail={{ ...CASES.sharpener_4x1km, share_text: undefined, share_url: undefined }} onShare={onShare} /></ThemeProvider>);
    expect(screen.queryByTestId('run-share')).toBeNull();
  });

  it('what is shared: the server\'s line, and its link (apart on iOS, in the message elsewhere)', () => {
    const d = { ...CASES.sharpener_4x1km, share_url: 'https://example.invalid/r/1' };
    expect(shareContent(d, 'ios')).toEqual({ message: d.share_text, url: d.share_url });
    expect(shareContent(d, 'android')).toEqual({ message: `${d.share_text} ${d.share_url}` });
    expect(shareContent({ ...d, share_text: undefined, share_url: undefined }, 'android')).toEqual({ message: d.name });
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

  it('the 25 Nov threshold: three reps, nothing to compare with', async () => {
    await draw(res('threshold_3x3km'));
    expect(screen.queryByTestId('compare')).toBeNull();
    expect(screen.getByLabelText('Rep 1, 3 km, target 3:48–3:58, pace 3:53 per km, 164 bpm')).toBeTruthy();
  });

  it('an easy run: verdict, counts as done, stats, planned and run km by km, splits', async () => {
    const { toJSON } = await draw(res('easy_run'));
    const order = ids(toJSON()).filter((t) => ['run-status', 'verdict', 'stats', 'planned-and-run', 'km-chart', 'steps', 'splits'].includes(t));
    expect(order).toEqual(['run-status', 'verdict', 'stats', 'planned-and-run', 'km-chart', 'steps', 'splits']);
    for (const gone of ['planned-chart', 'insights', 'compare']) expect(screen.queryByTestId(gone)).toBeNull();
    // The comparison with earlier easy runs is the coach's take at the top, never a second line under the stats (Dec 25).
    expect(screen.queryByText('Against your recent easy runs')).toBeNull();
    expect(screen.queryByText(/easy runs 3 to 7 weeks ago/)).toBeNull();
    expect(screen.getByTestId('credit')).toHaveTextContent('Garmin Forerunner 265');
    expect(screen.getByLabelText('137 bpm avg, 120–145 easy range')).toBeTruthy();
  });

  it('a session that stopped after three reps: what was done of what was planned, Not run rows, part of the session, amber and no red', async () => {
    const { toJSON } = await draw(res('missed_session'));
    expect(screen.getByTestId('verdict').props.children).toMatch(/^Ran three of four reps, all on target\./);
    expect(screen.getByLabelText('Rep 4, Not run, target 3:45–3:55')).toBeTruthy();
    expect(screen.getByLabelText('Cool down, Not run, target 120–145 bpm')).toBeTruthy();
    expect(screen.getByTestId('run-status')).toHaveTextContent('Part of the session');
    expect(screen.queryByTestId('compare')).toBeNull();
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
    expect(within(screen.getByTestId('compare-table')).getByLabelText('Rep pace: 25 Nov 3:52 /km, today 3:50 /km')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('splits-toggle'));
    expect(within(screen.getByTestId('splits-table')).queryByText('HR')).toBeNull();
  });
});

describe(`Run Detail on ${os}: splits`, () => {
  it('collapsed until opened, then the table, and shut again', async () => {
    await draw(res('sharpener_4x1km'));
    const toggle = screen.getByTestId('splits-toggle');
    expect(toggle.props.accessibilityState).toEqual({ expanded: false });
    // The kilometres only: the recovery jogs are a line under the table, not a row.
    const n = CASES.sharpener_4x1km.splits!.filter((s) => !s.rest).length;
    expect(toggle.props.accessibilityLabel).toBe(`Splits, 8.8 km, ${n} rows`);
    expect(within(toggle).getByText(`Show ${n} rows`)).toBeTruthy();
    expect(screen.queryByTestId('splits-table')).toBeNull();
    await fireEvent.press(toggle);
    expect(screen.getByTestId('splits-toggle').props.accessibilityState).toEqual({ expanded: true });
    const table = within(screen.getByTestId('splits-table'));
    expect(table.getByLabelText('Km 1, 5:21 per km, 125 bpm')).toBeTruthy();
    expect(table.getByLabelText('Km 3, 3:51 per km, 156 bpm, Rep 1, in target')).toBeTruthy();
    expect(table.getByTestId('split-group-Reps · 4 × 1 km')).toBeTruthy();
    expect(table.getByLabelText('Recovery jogs, 6:00 for 0.8 km, 150 bpm')).toBeTruthy();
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
    expect(within(screen.getByTestId('splits-table')).getByLabelText('Km 3, 3:51 per km, Rep 1, in target')).toBeTruthy();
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

  it('on: the coach\'s take at the top (Dec 18), with Ask the coach as the screen\'s one primary, the accent fill; no Share button in the body', async () => {
    const { toJSON, onAsk } = await draw(res('sharpener_4x1km', true), { coach: true });
    const ask = within(screen.getByTestId('coach-ask')).getByTestId('button-Ask the coach');
    expect(style(ask as unknown as Node).backgroundColor).toBe(colors.accent);
    expect(accentButtons(toJSON(), 'dark')).toBe(1);
    const order = ids(toJSON());
    expect(order.indexOf('run-coach')).toBeGreaterThan(order.indexOf('verdict'));
    expect(order.indexOf('coach-ask')).toBeLessThan(order.indexOf('stats-card'));
    // The take is the verdict's second line, with no label of its own (Dec 19).
    expect(within(screen.getByTestId('coach-line')).getByTestId('coach-note-text')).toHaveTextContent(afterText(res('sharpener_4x1km', true).detail!)!);
    expect(screen.queryByTestId('button-Share this run')).toBeNull();
    await fireEvent.press(ask);
    expect(onAsk).toHaveBeenCalledTimes(1);
  });

  it('on but the server sent no question: the button is still there, with the question in the app\'s words', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km'), { coach: true });
    expect(screen.getByTestId('coach-ask')).toBeTruthy();
    expect(accentButtons(toJSON(), 'dark')).toBe(1);
    const d = res('sharpener_4x1km').detail!;
    expect(runQuestion({ ...d, coach: undefined })).toBe(`How did my run on ${d.when!.split(' · ')[0]} (Sharpener 4 × 1 km) go against the plan?`);
    expect(runQuestion(res('sharpener_4x1km', true).detail!)).toBe(res('sharpener_4x1km', true).detail!.coach!.text);
  });

  it('on and off: every number is the same, and on adds only the coach\'s take and the button', async () => {
    for (const name of NAMES) {
      expect([name, numbersOf(res(name, true))]).toEqual([name, numbersOf(res(name))]);
      const off = await draw(res(name), { coach: false });
      const offNumbers = plainNumbers(off.toJSON()), offTexts = texts(off.toJSON());
      await off.unmount();
      const on = await draw(res(name, true), { coach: true });
      expect([name, plainNumbers(on.toJSON())]).toEqual([name, offNumbers]);
      const take = afterText(res(name, true).detail!);
      expect([name, texts(on.toJSON()).filter((t) => t !== 'Ask the coach' && t !== 'How did that feel?' && t !== take && t !== 'Coach’s take' && t !== ` · ${take}`)]).toEqual([name, offTexts]);
      await on.unmount();
    }
  });
});

describe(`Run Detail on ${os}: the chart`, () => {
  it('one bar per rep against the shaded target band with dashed edges; the server\'s caption names it for a screen reader', async () => {
    const { toJSON } = await draw(res('sharpener_4x1km'));
    const chart = screen.getByTestId('planned-chart');
    expect(chart.props.accessibilityRole).toBe('image');
    expect(chart.props.accessibilityLabel).toBe('All four reps inside the target: 3:52, 3:50, 3:49 and 3:48. Rep 1, in target. Rep 2, in target. Rep 3, in target. Rep 4, in target.');
    const parts = CASES.sharpener_4x1km.chart!.parts!;
    expect(parts).toHaveLength(10);
    const rects = all(toJSON()).filter((n) => /^RNSVGRect$/.test(n.type));
    // The band, then the four rep bars: no bars for warm-up, recoveries or cool-down.
    expect(rects).toHaveLength(1 + 4);
    expect(rects.slice(1).every((n) => n.props.fill?.payload === processColor(sessionType.quality))).toBe(true);
    const dashed = all(toJSON()).filter((n) => /^RNSVGLine$/.test(n.type) && n.props.strokeDasharray);
    expect(dashed).toHaveLength(2);
    // The band's edges (from Band lo/hi), each rep's pace over its bar and its name under it.
    const words = all(toJSON()).filter((n) => /^RNSVGTSpan$|^RNSVGText$/.test(n.type)).flatMap((n) => n.props.content ?? n.children ?? []);
    for (const w of ['3:45', '3:55', '3:52', '3:50', '3:49', '3:48', 'Rep 1', 'Rep 4']) expect(JSON.stringify(words)).toContain(w);
  });

  it('quicker is taller: a rep\'s top follows its pace, the band edges sit 44 apart, and nothing leaves the frame', () => {
    const y = paceScale(225, 235);
    expect(y(235) - y(225)).toBe(44);
    expect(y(228)).toBeLessThan(y(232));
    expect(y(150)).toBeGreaterThanOrEqual(20);
    expect(y(400)).toBeLessThan(CHART_HEIGHT);
  });

  it('a chart with no caption is named by the rep paces and the target', () => {
    const c = { ...CASES.sharpener_4x1km.chart!, caption: undefined };
    expect(chartWords(c)).toBe('Rep paces, target 3:45 to 3:55: 3:52, 3:50, 3:49, 3:48.');
  });

  it('every bar is the session colour whatever its status; a missed rep gets an amber "!" mark and an amber pace, never an amber bar', async () => {
    const { toJSON } = await draw(of(slowRep()), {});
    const fills = all(toJSON()).filter((n) => /^RNSVGRect$/.test(n.type)).map((n) => n.props.fill?.payload);
    expect(fills.filter((f) => f === processColor(colors.warn))).toHaveLength(0);
    expect(fills.filter((f) => f === processColor(sessionType.quality))).toHaveLength(3);
    expect(screen.getByTestId('rep-mark-2', { includeHiddenElements: true }).props.accessibilityLabel).toBe('Rep 3, short of target');
    expect(screen.getByTestId('rep-mark-0', { includeHiddenElements: true }).props.accessibilityLabel).toBe('Rep 1, in target');
    await draw(res('threshold_3x3km'), {});
    expect(all(screen.toJSON()).filter((n) => /^RNSVGRect$/.test(n.type)).filter((n) => n.props.fill?.payload === processColor(colors.warn))).toHaveLength(0);
  });

  it('the row marks and the key: check for a rep in target, "!" for any miss (slow, quick or heart rate high)', () => {
    const rep = CASES.sharpener_4x1km.planned_and_run!.find((r) => r.label === 'Rep 1')!;
    const warm = CASES.sharpener_4x1km.planned_and_run!.find((r) => r.label === 'Warm up')!;
    expect(rowMark(rep)).toBe('check');
    expect(rowMark(warm)).toBeNull();
    expect(rowMark({ ...rep, soft: true, miss: 'slow' })).toBe('bang');
    expect(rowMark({ ...rep, soft: true, miss: 'quick' })).toBe('bang');
    expect(rowMark({ ...rep, soft: true, miss: 'high' })).toBe('bang');
    expect(rowMark({ ...rep, pace: undefined })).toBeNull();
    expect(legendMarks(CASES.sharpener_4x1km.planned_and_run!)).toEqual(['check', 'bang']);
    expect(legendMarks(highRep().planned_and_run!)).toEqual(['check', 'bang']);
    expect(legendMarks([warm])).toEqual([]);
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
    for (const gone of ['planned-and-run', 'steps', 'insights', 'compare']) expect(screen.queryByTestId(gone)).toBeNull();
    expect(screen.getByTestId('splits-toggle')).toBeTruthy();
    expect(screen.getByTestId('stats')).toBeTruthy();
    expect(texts(toJSON()).join(' ')).not.toMatch(/NaN|undefined/);
  });

  it('an unplanned run Garmin reads as easy: the easy sections, and "Not on the plan" joins the status line, not "Counts as done"', async () => {
    const d: RunDetail = { ...CASES.easy_run, effect: { head: 'Not on the plan', sub: 'It counts toward this week’s distance. Nothing on the plan changes.' } };
    await draw(of(d));
    expect(d.view).toBe('easy');
    expect(screen.getByTestId('run-status')).toHaveTextContent(/Not on the plan$/);
    expect(screen.getByTestId('run-status')).not.toHaveTextContent(/Counts as done/);
  });

  it('the green dot is only for a run that counts as done: the easy fixture has it, the part of a session and the no-plan notes do not', async () => {
    const first = await draw(res('easy_run'));
    expect(screen.getByTestId('run-status')).toHaveTextContent(/Counts as done$/);
    expect(screen.getByTestId('run-status-dot')).toBeTruthy();
    await first.unmount();
    await draw(res('missed_session'));
    expect(screen.getByTestId('run-status')).toHaveTextContent('Part of the session');
    expect(screen.queryByTestId('run-status-dot')).toBeNull();
  });

  it('a run well short of its session: what was on target, then how much of it was run in amber, then what it counts for', async () => {
    const easy = CASES.easy_run;
    const short = { text: '8 of 12 km', on: 'Heart rate on target' };
    const first = await draw(of({ ...easy, effect: { ...easy.effect!, short } }));
    expect(screen.getByTestId('run-status')).toHaveTextContent('Heart rate on target · 8 of 12 km · Counts as done');
    expect(screen.getByLabelText('Heart rate on target · 8 of 12 km · Counts as done')).toBeTruthy();
    expect(StyleSheet.flatten(screen.getByText('8 of 12 km').props.style).color).toBe(tones.warn);
    await first.unmount();
    // Off target: the amber words stay, never "on target".
    const slow = slowRep();
    const second = await draw(of({ ...slow, effect: { ...slow.effect!, short: { text: '6 of 9 km', on: 'Pace on target' } } }));
    expect(screen.getByTestId('run-status')).toHaveTextContent('Slightly off · 6 of 9 km · Counts as done');
    await second.unmount();
    // Miles, as the server writes them.
    await draw(of({ ...easy, unit: 'mi', pace_unit: '/mi', effect: { ...easy.effect!, short: { ...short, text: '5 of 7.5 mi' } } }));
    expect(screen.getByTestId('run-status')).toHaveTextContent('Heart rate on target · 5 of 7.5 mi · Counts as done');
  });

  it('compared with last time: when the earlier session was built differently the server says so, under the table', async () => {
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

  it('a row with no pace or heart rate reads "—", not a number; with no target it says "no target"', async () => {
    const rows = CASES.sharpener_4x1km.planned_and_run!.map((r) => (r.label === 'Rep 2' ? { ...r, pace: undefined, hr: undefined, target: undefined } : r));
    const { toJSON } = await draw(of({ ...CASES.sharpener_4x1km, planned_and_run: rows }));
    const row = within(screen.getByLabelText('Rep 2, 1 km'));
    expect(row.getAllByText('—')).toHaveLength(2);
    expect(row.getByText('no target')).toBeTruthy();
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
});

describe(`How did that feel? on Run detail (Dec 18), ${os}`, () => {
  const draw = async (coach: boolean, save = jest.fn(async (_level: string, _note: string) => {})) => {
    const value = { activity_id: CASES.easy_run.activity_id, level: null, note: null };
    const utils = await render(<ThemeProvider><RunView res={res('easy_run', coach)} coach={coach} onAsk={() => {}} feel={{ value, save }} /></ThemeProvider>);
    return { ...utils, save };
  };
  /** As the screen holds it: what was saved comes back in as the value. */
  const Held = ({ save, was }: { save: (level: FeelLevel, note: string) => Promise<void>; was?: Partial<RunFeel> }) => {
    const [value, setValue] = useState<RunFeel>({ activity_id: CASES.easy_run.activity_id!, level: null, note: null, ...was });
    return <ThemeProvider><RunView res={res('easy_run', true)} coach onAsk={() => {}} feel={{ value,
      save: async (level, note) => { await save(level, note); setValue((v) => ({ ...v, level, note: note || null })); } }} /></ThemeProvider>;
  };
  it('with the Coach on: one tap saves and folds the question to a line, with no box, no Save and no count', async () => {
    const save = jest.fn(async (_level: string, _note: string) => {});
    const { toJSON } = await render(<Held save={save} />);
    const card = within(screen.getByTestId('run-coach'));
    expect(['Easy', 'OK', 'Hard', 'Very hard'].map((l) => card.getByLabelText(l))).toHaveLength(4);
    await fireEvent.press(screen.getByTestId('feel-ok'));
    expect(save.mock.calls).toEqual([['ok', '']]);
    expect(await screen.findByTestId('feel-saved')).toHaveTextContent('Felt OK');
    for (const gone of ['feel-ok', 'feel-note', 'feel-save']) expect(screen.queryByTestId(gone)).toBeNull();
    expect(screen.queryByText('How did that feel?')).toBeNull();
    expect(smallTargets(toJSON())).toEqual([]);
  });
  it('Add a note opens the box; saving it keeps the level and folds again', async () => {
    const save = jest.fn(async (_level: string, _note: string) => {});
    const { toJSON } = await render(<Held save={save} was={{ level: 'very_hard' }} />);
    expect(screen.getByTestId('feel-saved')).toHaveTextContent('Felt very hard');
    await fireEvent.press(screen.getByText('Add a note'));
    await fireEvent.changeText(screen.getByTestId('feel-note'), 'Windy on the way back');
    expect(smallTargets(toJSON())).toEqual([]);
    await fireEvent.press(screen.getByTestId('feel-save'));
    expect(save.mock.calls).toEqual([['very_hard', 'Windy on the way back']]);
    expect(await screen.findByTestId('feel-words')).toHaveTextContent('Windy on the way back');
    expect(screen.queryByTestId('feel-note')).toBeNull();
    expect(screen.getByText('Edit note')).toBeTruthy();
  });
  it('Change brings the pills back: a new level keeps the note, the same one just folds', async () => {
    const save = jest.fn(async (_level: string, _note: string) => {});
    await render(<Held save={save} was={{ level: 'ok', note: 'Windy' }} />);
    await fireEvent.press(screen.getByTestId('feel-change'));
    expect(screen.getByTestId('feel-ok').props.accessibilityState).toMatchObject({ selected: true });
    await fireEvent.press(screen.getByTestId('feel-ok'));
    expect(save).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('feel-change'));
    await fireEvent.press(screen.getByTestId('feel-hard'));
    expect(save.mock.calls).toEqual([['hard', 'Windy']]);
    expect(await screen.findByTestId('feel-saved')).toHaveTextContent('Felt hard');
  });
  it('a refusal keeps the pills up and says why; it never reads as saved', async () => {
    await render(<Held save={async () => { throw new Error('No connection.'); }} />);
    await fireEvent.press(screen.getByTestId('feel-easy'));
    expect(await screen.findByTestId('feel-error')).toHaveTextContent('No connection.');
    expect(screen.queryByTestId('feel-saved')).toBeNull();
    expect(screen.getByTestId('feel-easy').props.accessibilityState).toMatchObject({ selected: false });
  });
  it('sits in the coach\'s take at the top, after the take and before Ask the coach; not drawn with the Coach off', async () => {
    await draw(true);
    const order = ids(screen.toJSON());
    expect(order.indexOf('coach-note-text')).toBeLessThan(order.indexOf('feel'));
    expect(order.indexOf('feel')).toBeLessThan(order.indexOf('coach-ask'));
    expect(order.indexOf('coach-ask')).toBeLessThan(order.indexOf('stats-card'));
    await draw(false);
    expect(screen.queryByTestId('run-coach')).toBeNull();
    expect(screen.queryByTestId('feel')).toBeNull();
  });
});

describe('a session saved as two runs (Dec 24)', () => {
  const two = (): RunDetail => {
    const d = CASES.sharpener_4x1km;
    return {
      ...d, outing: { text: '2 runs counted together', runs: [{ activity_id: '5003', text: '07:46 · 2.0 km' }] },
      planned_and_run: d.planned_and_run!.map((r) => (r.label === 'Cool down' ? { ...r, activity_id: '5003' } : r)),
    };
  };
  const open = async (d: RunDetail) => {
    const onOpen = jest.fn();
    const utils = await render(<ThemeProvider><RunView res={of(d)} coach={false} onAsk={jest.fn()} onOpen={onOpen} /></ThemeProvider>);
    return { ...utils, onOpen };
  };

  it('says so under the title, and the other run opens', async () => {
    const { onOpen, toJSON } = await open(two());
    expect(within(screen.getByTestId('outing')).getByText('2 runs counted together')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('outing-5003'));
    expect(onOpen).toHaveBeenCalledWith('5003');
    expect(smallTargets(toJSON())).toEqual([]);
    expect(unnamed(a11yElements(toJSON()))).toEqual([]);
  });

  it('the cool-down row is a button that opens its run; the other rows are not', async () => {
    const { onOpen } = await open(two());
    const steps = within(screen.getByTestId('steps'));
    expect(steps.getAllByRole('button')).toHaveLength(1);
    await fireEvent.press(steps.getByRole('button', { name: /^Cool down/ }));
    expect(onOpen).toHaveBeenCalledWith('5003');
  });

  it('a run saved once has neither', async () => {
    await open(CASES.sharpener_4x1km);
    expect(screen.queryByTestId('outing')).toBeNull();
    expect(within(screen.getByTestId('steps')).queryAllByRole('button')).toHaveLength(0);
  });
});

describe(`Run Detail on ${os}: a run without reps, km by km (Dec 25)`, () => {
  /** The easy run taken 2 km past a 6 km plan. */
  const ranOn = (): RunDetail => ({ ...CASES.easy_run, chart: { ...CASES.easy_run.chart!, plan_ends: 6 } });
  const bars = (tree: unknown, kind: 'bar' | 'extra') => new Set(ids(tree).filter((t) => t.startsWith(`km-${kind}-`))).size;

  it('a run past its plan: the planned km solid, the extra apart, the line where the plan ended, heart rate over its target', async () => {
    const { toJSON } = await draw(of(ranOn()));
    expect([bars(toJSON(), 'bar'), bars(toJSON(), 'extra')]).toEqual([6, 2]);
    for (const id of ['plan-ends', 'hr-band', 'hr-line']) expect(screen.getByTestId(id, { includeHiddenElements: true })).toBeTruthy();
    expect(screen.getByTestId('km-key')).toHaveTextContent('Km paceHeart rateTarget 120–145');
    expect(screen.getByTestId('km-chart').props.accessibilityLabel).toBe(
      'Pace for each km: 5:23, 5:22, 5:23, 5:22, 5:18, 5:17, 5:18, 5:17. The plan ended after km 6. Heart rate 130 to 142, target 120 to 145.');
  });

  it('a run that kept to its plan has no line and no extra km', async () => {
    const { toJSON } = await draw(res('easy_run'));
    expect([bars(toJSON(), 'bar'), bars(toJSON(), 'extra')]).toEqual([8, 0]);
    expect(screen.queryByTestId('plan-ends', { includeHiddenElements: true })).toBeNull();
  });

  it('a run with no plan keeps its bars, under "Km by km" with no step table', async () => {
    await draw(of({ ...CASES.easy_run, planned_and_run: undefined }));
    expect(within(screen.getByTestId('km-by-km')).getByText('Km by km')).toBeTruthy();
    expect(screen.queryByTestId('steps')).toBeNull();
  });

  it('no heart rate: the bars alone, and no key for a line that is not there', async () => {
    const chart = ranOn().chart!;
    await draw(of({ ...ranOn(), chart: { ...chart, band: undefined, parts: chart.parts!.map((p) => ({ ...p, hr: undefined, hy: undefined })) } }));
    expect(screen.queryByTestId('hr-line', { includeHiddenElements: true })).toBeNull();
    expect(screen.getByTestId('km-key')).toHaveTextContent('Km pace');
  });

  it('strides are ticks on the bars they fell in, named in the key', async () => {
    const chart = ranOn().chart!;
    const stride = { k: 'stride' as const, s: 20, p: 200, label: null, on: null, w: 0, y: 0, bar: 7, frac: 0.5 };
    await draw(of({ ...ranOn(), chart: { ...chart, strides: '2 × strides', parts: [...chart.parts!, stride, { ...stride, frac: 0.9 }] } }));
    expect(screen.getAllByTestId(/^stride-\d$/, { includeHiddenElements: true })).toHaveLength(2);
    expect(screen.getByTestId('km-key')).toHaveTextContent(/2 × strides/);
  });

  it('an answer from before the server worked out the heights draws no chart, never NaN', async () => {
    const chart = CASES.easy_run.chart!;
    const old = { ...chart, parts: chart.parts!.map((p) => ({ ...p, h: undefined })) };
    const { toJSON } = await render(<ThemeProvider><KmChart chart={old} colour="easy" /></ThemeProvider>);
    expect(toJSON()).toBeNull();
  });

  it('an easy run over its heart rate reads "over target", never short of it; one inside it needs no key', async () => {
    const d = ranOn();
    const { unmount } = await draw(of(d));
    expect(screen.queryByTestId('steps-legend')).toBeNull();
    await unmount();
    await draw(of({ ...d, planned_and_run: [{ ...d.planned_and_run![0], soft: true, miss: 'high', miss_text: 'HR 6 over range', hr: 151 }] }));
    expect(screen.getByLabelText('Run, over target')).toBeTruthy();
    expect(screen.getByTestId('steps-legend')).toHaveTextContent(/over target$/);
    expect(screen.queryByText('short of target')).toBeNull();
  });

  it('miles: the chart and its words say miles', () => {
    expect(kmWords(ranOn().chart!, true)).toMatch(/^Pace for each mile: .* The plan ended after mile 6\./);
  });
});
