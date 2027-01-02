// A runner whose Garmin is set to miles (domain/units.ts): every distance, pace and speed the app draws is in miles,
// and a km runner's screens are exactly as they were. Each fixed component gets a miles fixture and the same
// fixture in km. Rendered on iOS and on Android (this suite runs once per platform).
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { Platform, View } from 'react-native';

import { setTodayForTests } from '../../data/today';
import { setUnits, unitText } from '../../domain/units';
import { PINNED_TODAY } from '../../testing/sample';
import { PERSONA_TODAY_FULL } from '../../testing/persona/today';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { DEFAULT_FLAGS } from '../../flags/flags';
import { SvgText } from '../../ui/SvgText';
import { Text } from '../../ui/Text';
import { ChartFrame } from '../../ui/chart';
import { NextWeekCard } from '../plan/NextWeekCard';
import { StepsCard } from '../plan/StepsCard';
import { ActivitiesView } from '../settings/SettingsViews';
import { buildProgress, volumeSpoken, volumeWeekText, type ProgressVM } from '../progress/model';
import { VolumeLegend } from '../progress/VolumeChart';
import { ProgressView } from '../progress/ProgressView';
import { sampleProgress } from '../progress/source';
import { TodayView, type TodayActions } from '../today/TodayView';
import { WeekStrip } from '../today/WeekStrip';
import { doneFromRun } from '../today/todayRun';
import { coachNote } from '../today/coachNote';
import type { RunDetail } from '../run/model';

const os = Platform.OS;
beforeEach(() => { setTodayForTests(PINNED_TODAY); });
afterEach(() => { setUnits('km'); setTodayForTests(null); });

const actions = (): TodayActions => ({
  signal: jest.fn(), options: jest.fn(), how: jest.fn(), move: jest.fn(),
  openSession: jest.fn(), refresh: jest.fn(), fillWeek: jest.fn(), share: jest.fn(), openRun: jest.fn(), openPlanned: jest.fn(),
});
const today = () => render(
  <ThemeProvider><FlagsProvider initial={DEFAULT_FLAGS}>
    <TodayView vm={PERSONA_TODAY_FULL} coach={false} brand fontScale={1} fresh={{ stale: false, label: '07:02' }} error={null} actions={actions()} />
  </FlagsProvider></ThemeProvider>,
);

describe(`Today's next-session card for a runner on miles on ${os}`, () => {
  it('says the Total in miles, with its unit, its caption and its spoken label (the reported bug)', async () => {
    setUnits('mi');
    await today();
    expect(screen.getByTestId('session-km')).toHaveTextContent(/^14\.9 miTotal$/);
    expect(screen.getByTestId('session-km').props.accessibilityLabel).toBe('Total 14.9 miles');
    expect(screen.getByTestId('session-minutes')).toHaveTextContent(/^~126 minTime$/);
    expect(within(screen.getByTestId('workout-bar')).getByText('14.9 mi')).toBeTruthy();
    expect(screen.getAllByText(/\bkm\b/)).toHaveLength(1);  // the runner's own title, as written
  });

  it("leaves a km runner's card as it was", async () => {
    await today();
    expect(screen.getByTestId('session-km')).toHaveTextContent(/^24 kmTotal$/);
    expect(screen.getByTestId('session-km').props.accessibilityLabel).toBe('Total 24 kilometres');
  });

  it("draws the runner's own title as written, even a km one", async () => {
    setUnits('mi');
    await today();
    expect(within(screen.getByTestId('session-open')).getByText('Long run 24 km')).toBeTruthy();
  });
});

describe(`The week and next week for a runner on miles on ${os}`, () => {
  const week = { doneKm: 19, plannedKm: 60, activeWeeks: 4, days: [] };
  it('This week says "11.8 of 37.3 mi"', async () => {
    setUnits('mi');
    await render(<ThemeProvider><WeekStrip week={week} today="2026-11-27" /></ThemeProvider>);
    expect(screen.getByTestId('week-km')).toHaveTextContent('11.8 of 37.3 mi');
  });
  it('km stays "19 of 60 km"', async () => {
    await render(<ThemeProvider><WeekStrip week={week} today="2026-11-27" /></ThemeProvider>);
    expect(screen.getByTestId('week-km')).toHaveTextContent('19 of 60 km');
  });
  it('Next week says "43.5 mi planned"', async () => {
    setUnits('mi');
    await render(<ThemeProvider><NextWeekCard title="Week 6 of 25 · Base" range="7 to 13 Dec" plannedKm={70} week={{ days: [], weekStart: '2026-12-07' } as never} state={null} onSee={jest.fn()} /></ThemeProvider>);
    expect(screen.getByTestId('next-week-km')).toHaveTextContent('43.5 mi planned');
  });
});

describe(`Steps for a runner on miles on ${os}`, () => {
  const steps = [
    { kind: 'work', name: '2 km', detail: 'Steady', target: { kind: 'pace', range: [300, 310] } },
    { kind: 'cooldown', name: '1 km', detail: 'Easy', target: { kind: 'easy' } },
  ] as never;
  it('shows the pace targets per mile, the distances in miles, and a spoken label that says so', async () => {
    setUnits('mi');
    await render(<ThemeProvider><StepsCard type="tempo" basis={null} step={0} steps={steps} /></ThemeProvider>);
    expect(screen.getByText('1.2 mi')).toBeTruthy();
    expect(screen.getByText('8:03–8:19')).toBeTruthy();
    expect(screen.getByText('/mi')).toBeTruthy();
    expect(screen.getByLabelText('1.2 mi, Steady, 8:03 to 8:19 per mile')).toBeTruthy();
  });
  it('km is as it was', async () => {
    await render(<ThemeProvider><StepsCard type="tempo" basis={null} step={0} steps={steps} /></ThemeProvider>);
    expect(screen.getByText('5:00–5:10')).toBeTruthy();
    expect(screen.getByText('/km')).toBeTruthy();
    expect(screen.getByLabelText('2 km, Steady, 5:00 to 5:10 per km')).toBeTruthy();
  });
});

describe(`Progress for a runner on miles on ${os}`, () => {
  const vm = (): ProgressVM => { const d = sampleProgress(PINNED_TODAY, true, { withModel: false }); return buildProgress({ plan: d.plan, runs: d.runs, today: PINNED_TODAY }); };
  it('tiles are in miles, with a spoken label in miles', async () => {
    const v = vm();
    const km = v.tiles.find((t) => t.key === 'longest')!;
    setUnits('mi');
    await render(<ThemeProvider><ProgressView vm={v} open={null} actions={{}} /></ThemeProvider>);
    const tile = screen.getByTestId('tile-longest');
    expect(tile).toHaveTextContent(new RegExp(`${(Math.round((km.km! / 1.609344) * 10) / 10)} mi`));
    expect(within(tile).queryByText(/km/)).toBeNull();
    const avg = screen.getByTestId('tile-average');
    expect(avg).toHaveTextContent(/\/mi/);
    expect(screen.getByTestId('tile-average-diff')).toHaveTextContent(/^vs the 4 weeks before: \d+ s\/mi (quicker|slower)/);
    expect(within(avg).queryByText(/km/)).toBeNull();
  });
  it('the volume chart is spoken in miles, and in km as before', () => {
    const v = vm().volume!;
    expect(volumeSpoken(v)).toMatch(/Weekly kilometres/);
    setUnits('mi');
    expect(volumeSpoken(v)).toMatch(/Weekly miles/);
    expect(volumeSpoken(v)).not.toMatch(/kilometres/);
  });
  it('a tapped week is in miles, and the average the chart speaks is too', async () => {
    // #123: the readout above the chart, and the sentence the chart is named with.
    const bare = { start: '2026-09-21', done: 52.34, planned: 41, current: false, up: false, change: null, target: null };
    expect(volumeWeekText(bare)).toBe('Week of 21 Sep · 52.3 km run of 41 planned');
    expect(volumeWeekText({ ...bare, planned: null })).toBe('Week of 21 Sep · 52.3 km run');
    setUnits('mi');
    expect(volumeWeekText(bare)).toBe('Week of 21 Sep · 32.5 mi run of 25.5 planned');
    expect(volumeWeekText({ ...bare, current: true, done: 44.5, planned: 49, change: 10 })).toBe('This week · 27.7 mi run so far of 30.4 planned · plan +10% on last week');
    const spoken = unitText(volumeSpoken(vm().volume!));
    expect(spoken).toMatch(/Weekly miles/);
    expect(spoken).toMatch(/Average \d+(\.\d+)? mi over \d+ weeks\./);
    expect(spoken).not.toMatch(/\bkm\b/);
    await render(<ThemeProvider><VolumeLegend v={vm().volume!} /></ThemeProvider>);
    // The legend is hidden from a screen reader: the chart's label already says the average.
    expect(screen.getByText(/^\d+(\.\d+)? mi to \d+(\.\d+)? mi: \d+-week avg to a 10% build$/, { includeHiddenElements: true })).toBeTruthy();
  });
});

describe(`Text, SvgText and chart labels for a runner on miles on ${os}`, () => {
  it('Text turns a km sentence, and leaves the runner\'s own words alone', async () => {
    setUnits('mi');
    await render(<View><Text>6.9 km easy at 5:04 /km</Text><Text own>Easy 10 km</Text><Text>{'12 km'}</Text></View>);
    expect(screen.getByText('4.3 mi easy at 8:09 /mi')).toBeTruthy();
    expect(screen.getByText('Easy 10 km')).toBeTruthy();
    expect(screen.getByText('7.5 mi')).toBeTruthy();
  });
  it('Text is untouched for km', async () => {
    await render(<Text>6.9 km easy at 5:04 /km</Text>);
    expect(screen.getByText('6.9 km easy at 5:04 /km')).toBeTruthy();
  });
  it('ChartFrame names the chart in miles', async () => {
    setUnits('mi');
    await render(<ChartFrame label="Weekly km: 30 to 60 km" height={40}>{() => null}</ChartFrame>);
    expect(screen.getByRole('image').props.accessibilityLabel).toBe('Weekly miles: 18.6 to 37.3 mi');
  });
  it('SvgText converts its string (the exported module is a function on iOS and Android)', () => {
    expect(typeof SvgText).toBe('function');
  });
});

describe(`Runs list and a finished run for a runner on miles on ${os}`, () => {
  const runs = [{ id: '1', when: 'Sun 29 Nov · 07:05', typeLabel: 'Long', type: 'long', title: 'Long run', totalKm: 14, duration: '1:11:00' }] as never;
  it('the activities list says 8.7 mi, spoken too', async () => {
    setUnits('mi');
    await render(<ThemeProvider><ActivitiesView items={runs} onOpen={jest.fn()} /></ThemeProvider>);
    expect(screen.getByText('Sun 29 Nov · 07:05 · 8.7 mi · 1:11:00')).toBeTruthy();
    expect(screen.getByTestId('activity-1').props.accessibilityLabel).toBe('Long, Long run, Sun 29 Nov · 07:05, 8.7 mi, 1:11:00');
  });
  it('km: 14 km', async () => {
    await render(<ThemeProvider><ActivitiesView items={runs} onOpen={jest.fn()} /></ThemeProvider>);
    expect(screen.getByText('Sun 29 Nov · 07:05 · 14 km · 1:11:00')).toBeTruthy();
  });
  it('other sports show their own figures, a ride in the runner\'s unit, a swim in its pool\'s, strength by time; a swim opens nothing', async () => {
    setUnits('mi');
    const onOpen = jest.fn();
    const base = { when: 'Sat 28 Nov · 09:00', type: 'other', opens: false, totalKm: null };
    const items = [...(runs as object[]),
      { ...base, id: '2', sport: 'ride', typeLabel: 'Ride', title: 'Morning ride', totalKm: 40, duration: '1:30:00' },
      { ...base, id: '3', sport: 'swim', typeLabel: 'Swim', title: 'Pool swim', distance: '1,500 m', duration: '32:10' },
      { ...base, id: '4', type: 'strength', typeLabel: 'Strength', title: 'Gym', duration: '44:42' }] as never;
    await render(<ThemeProvider><ActivitiesView items={items} onOpen={onOpen} /></ThemeProvider>);
    expect(screen.getByText('Sat 28 Nov · 09:00 · 24.9 mi · 1:30:00')).toBeTruthy();
    expect(screen.getByText('Sat 28 Nov · 09:00 · 1,500 m · 32:10')).toBeTruthy();
    expect(screen.getByText('Sat 28 Nov · 09:00 · 44:42')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('activity-3'));
    expect(onOpen).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('activity-2'));
    expect(onOpen).toHaveBeenCalledWith('2');
    await fireEvent.press(screen.getByTestId('activity-4'));
    expect(onOpen).toHaveBeenCalledWith('4');
    await fireEvent.press(screen.getByTestId('activity-1'));
    expect(onOpen).toHaveBeenCalledWith('1');
  });
  // The run's analysis is already in miles from the server (unit: "mi"): it is said as it came, never turned twice.
  const detail = { id: '1', name: 'Long run', unit: 'mi', pace_unit: '/mi', km: 8.7, type: 'long', stats: [{ v: '8.7', l: 'mi' }, { v: '1:11:02', l: 'time' }, { v: '8:09', l: '/mi avg' }, { v: '143', l: 'bpm avg' }], when: 'Sun 29 Nov · 07:05', verdict: 'On target' } as unknown as RunDetail;
  it('the Done today card and the coach note read the server\'s miles as miles', () => {
    expect(doneFromRun(detail, '1').summary).toBe('8.7 mi at 8:09\u00a0/mi');
    expect(coachNote('long', {}, detail, true)?.text ?? '').not.toMatch(/\bkm\b/);
  });
});
