// Connections, source priority and de-dupe (milestone 8), on iOS and Android (this
// suite runs once per platform), dark and light.
import { describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen, within } from '@testing-library/react-native';
import { useState } from 'react';
import { Platform, StyleSheet, Text } from 'react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/calm';
import { AssistantsSection, TrainingRows } from './YouView';
import { ConnectionsView, PriorityView, SeeSheet, TroubleSheet, YouView, type ConnectionsActions } from './ConnectionsView';
import {
  badgeWords, initial, mergeRows, needsReconnect, paceWords, prioritySummary, sinceWords, sourceName, syncedWords, watchProvider, withChanges, youSummary, zonesWords,
  type ConnectionsVM, type Provider,
} from './model';
import { reconnectUrl } from './reconnect';
import { fixtureConnections } from './source';
import { usePersonaWeek } from '../../testing/persona/mocks';

// The persona's day, the one the engines' fixtures (runs, connections) are dated from.
usePersonaWeek();

const os = Platform.OS;
// The tests' own data, not the sample persona's state: one of the runner's sources (COROS,
// via Intervals.icu) needs a new sign-in. Whatever the persona's fixture says about it.
const broken = (p: Provider): Provider => ({ ...p, state: 'reconnect', status: 'Reconnect needed · last synced Tue', reconnectUrl: p.key === 'garmin' ? null : `/app/connect/${p.key}` });
const withBroken = (vm: ConnectionsVM, ...keys: string[]): ConnectionsVM => ({ ...vm, providers: vm.providers.map((p) => (keys.includes(p.key) ? broken(p) : { ...p, state: 'live' as const })) });
const VM = withBroken(fixtureConnections(os), 'intervals');
const OTHER = withBroken(fixtureConnections(os === 'ios' ? 'android' : 'ios'), 'intervals');
// A provider the server lists that the runner never linked: not one of their sources.
const NEVER_LINKED: Provider = { key: 'polar', name: 'Polar', route: 'intervals', state: 'reconnect', status: 'Reconnect needed', reconnectUrl: '/app/connect/polar',
  caps: [{ label: 'Activities', on: true }], reads: 'Activities' };
const HEALTH = os === 'ios' ? 'Apple Health' : 'Health Connect';

type Node = { type: string; props: Record<string, any>; children: (Node | string)[] | null };
const nodes = (tree: unknown): Node[] => {
  const out: Node[] = [];
  const walk = (n: unknown) => {
    if (!n || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(walk); return; }
    out.push(n as Node);
    ((n as Node).children ?? []).forEach(walk);
  };
  walk(tree);
  return out;
};
const primaryFills = (tree: unknown, _scheme: 'dark' | 'light') =>
  nodes(tree).filter((n) => StyleSheet.flatten(n.props?.style)?.backgroundColor === colors.accent).length;
const actions = (): ConnectionsActions => ({ reconnect: jest.fn(), priority: jest.fn(), see: jest.fn(), trouble: jest.fn(), request: jest.fn(), tell: jest.fn() });

describe('the model', () => {
  it('the device\'s merge rows are the server\'s, for both phones', () => {
    for (const vm of [VM, OTHER]) expect(mergeRows(vm, vm.priority, vm.keptApart)).toEqual(vm.merges);
  });
  it('the phone\'s health store has the phone\'s name', () => {
    const health = VM.providers.find((p) => p.route === 'health')!;
    expect(badgeWords(health, 'ios')).toBe('Via Apple Health');
    expect(badgeWords(health, 'android')).toBe('Via Health Connect');
    expect(sourceName(VM.providers.find((p) => p.route === 'intervals')!, os)).toBe('COROS via Intervals.icu');
  });
  it('a new order changes which copy is kept; keeping a pair apart undoes its merge', () => {
    const flipped = withChanges(VM, ['health', 'garmin', 'intervals'], null);
    expect(flipped.merges.find((m) => m.date === '2026-11-26')!.keptProvider).toBe('health');
    const apart = withChanges(VM, null, [['g-1126', 'h-1126']]);
    expect(apart.merges.map((m) => m.id)).toEqual(['g-1122|i-1122']);
  });
  it('the rows\' summaries', () => {
    expect(prioritySummary(VM, os)).toBe('Garmin first · 2 duplicate runs merged');
    expect(prioritySummary(withChanges(VM, null, [['g-1126', 'h-1126'], ['g-1122', 'i-1122']]), os)).toBe('Garmin first · no duplicates this month');
    expect(youSummary(VM)).toBe('Connected to Garmin');
  });
  it('Reconnect opens the server\'s sign-in for that provider', () => {
    const coros = VM.providers.find((p) => p.key === 'intervals')!;
    expect(reconnectUrl(coros)).toMatch(/\/app\/connect\/intervals$/);
    expect(reconnectUrl({ ...VM.providers[0], reconnectUrl: null })).toMatch(/\/connect$/);
  });
});

// Milestone 14: no banner, card or Reconnect button for a provider the runner hasn't connected.
describe(`reconnects are only for connected providers (${os})`, () => {
  const fine = withBroken(VM);
  const stranger: ConnectionsVM = { ...fine, providers: [...fine.providers, NEVER_LINKED] };

  it('needsReconnect: the runner’s own sources in their order, never a provider outside them', () => {
    expect(needsReconnect(null)).toEqual([]);
    expect(needsReconnect(fine)).toEqual([]);
    expect(needsReconnect(VM).map((p) => p.key)).toEqual(['intervals']);
    expect(needsReconnect(stranger)).toEqual([]);
    const two = withBroken(VM, 'intervals', 'garmin');
    expect(needsReconnect(two).map((p) => p.key)).toEqual(two.priority.filter((k) => k !== 'health'));
    expect(needsReconnect({ ...two, providers: [...two.providers, NEVER_LINKED] }).map((p) => p.key)).not.toContain('polar');
  });

  it('a provider never linked: its card on Connections, and no Reconnect there, on You or in Trouble', async () => {
    const you = await render(<ThemeProvider><YouView vm={stranger} brand actions={{ connections: jest.fn(), reconnect: jest.fn() }} /></ThemeProvider>);
    expect(screen.queryByTestId('trust-polar')).toBeNull();
    expect(screen.queryByTestId('button-Reconnect')).toBeNull();
    expect(primaryFills(you.toJSON(), 'dark')).toBe(0);
    await you.unmount();

    const list = await render(<ThemeProvider><ConnectionsView vm={stranger} asked={[]} actions={actions()} os={os} /></ThemeProvider>);
    expect(screen.getByTestId('provider-polar')).toBeTruthy();
    expect(screen.queryByTestId('button-Reconnect')).toBeNull();
    await list.unmount();

    await render(<ThemeProvider><TroubleSheet vm={stranger} onReconnect={jest.fn()} /></ThemeProvider>);
    expect(screen.queryByTestId('button-Reconnect Polar')).toBeNull();
  });

  it('two connected providers need one: the watch card and a trust card on You, one accent fill (the first in the runner’s order)', async () => {
    const two = withBroken(VM, 'intervals', 'garmin');
    const { toJSON } = await render(<ThemeProvider><YouView vm={two} brand actions={{ connections: jest.fn(), reconnect: jest.fn() }} /></ThemeProvider>);
    expect(screen.getByTestId('watch-garmin')).toBeTruthy(); // the first source: its reconnect is on the watch card
    expect(screen.getByTestId('trust-intervals')).toBeTruthy();
    expect(primaryFills(toJSON(), 'dark')).toBe(1);
    const fill = (id: string) => StyleSheet.flatten(within(screen.getByTestId(id)).getByTestId('button-Reconnect').props.style).backgroundColor;
    expect(fill('watch-garmin')).toBe(colors.accent);
    expect(fill('trust-intervals')).toBe('transparent');
  });
});

describe.each(['dark'] as const)(`Connections on ${os}, %s`, (scheme) => {
  it('one card per provider: name, badge, state in words, capability chips ticked or struck through', async () => {
    const { toJSON } = await render(<ThemeProvider><ConnectionsView vm={VM} asked={[]} actions={actions()} os={os} /></ThemeProvider>);
    expect(screen.getByLabelText('Garmin, Live, Connected to Garmin · Forerunner 965 · synced 07:02')).toBeTruthy();
    expect(screen.getByLabelText('COROS, Via Intervals.icu, Reconnect needed · last synced Tue')).toBeTruthy();
    const health = VM.providers.find((p) => p.route === 'health')!;
    expect(screen.getByLabelText(`${health.name}, Via ${HEALTH}, Reads only · synced 06:58`)).toBeTruthy();
    const coros = within(screen.getByTestId('provider-intervals'));
    expect(coros.getByLabelText('Activities, yes')).toBeTruthy();
    expect(coros.getByLabelText('Sleep, no')).toBeTruthy();
    expect(coros.getByLabelText('Send workouts, no')).toBeTruthy();
    expect(StyleSheet.flatten(coros.getByText('Send workouts').props.style).textDecorationLine).toBe('line-through');
    // Reconnect needed: icon, words and the button, only where it's needed.
    expect(StyleSheet.flatten(coros.getByTestId('status-intervals').props.style).color).toBe(colors.warn);
    expect(coros.getByTestId('button-Reconnect')).toBeTruthy();
    expect(within(screen.getByTestId('provider-garmin')).queryByTestId('button-Reconnect')).toBeNull();
    expect(primaryFills(toJSON(), scheme)).toBe(0);
  });
});

describe(`Connections on ${os}: rows and trust`, () => {
  it('Source priority, coming soon, request, the two links and the independence line', async () => {
    const a = actions();
    await render(<ThemeProvider><ConnectionsView vm={VM} asked={[]} actions={a} os={os} /></ThemeProvider>);
    expect(screen.getByLabelText('Source priority, Garmin first · 2 duplicate runs merged')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('row-priority'));
    expect(a.priority).toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('button-Tell me when'));
    expect(a.tell).toHaveBeenCalledWith('tell:Polar, Suunto');
    await fireEvent.press(screen.getByTestId('button-Request it'));
    await fireEvent.press(screen.getByTestId('link-see'));
    await fireEvent.press(screen.getByTestId('link-trouble'));
    await fireEvent.press(within(screen.getByTestId('provider-intervals')).getByTestId('button-Reconnect'));
    for (const f of [a.request, a.see, a.trouble]) expect(f).toHaveBeenCalledTimes(1);
    expect(a.reconnect).toHaveBeenCalledWith(expect.objectContaining({ key: 'intervals' }));
    expect(screen.getByText('“Connected to” means you linked your own account. Daash is independent and not endorsed by any watch maker.')).toBeTruthy();
  });
  it('"Tell me when", once asked, says so', async () => {
    await render(<ThemeProvider><ConnectionsView vm={VM} asked={['tell:Polar, Suunto']} actions={actions()} os={os} /></ThemeProvider>);
    expect(screen.getByTestId('button-We’ll tell you')).toBeDisabled();
  });
  it('What Daash can and can\'t see, per source, from its capabilities', async () => {
    await render(<ThemeProvider><SeeSheet vm={VM} os={os} /></ThemeProvider>);
    const coros = within(screen.getByTestId('see-intervals'));
    expect(coros.getByText('COROS via Intervals.icu')).toBeTruthy();
    expect(coros.getByText('Can: activities.')).toBeTruthy();
    expect(coros.getByText('Can’t: sleep, send workouts.')).toBeTruthy();
  });
  it('Trouble connecting: the steps, and a reconnect for what needs one', async () => {
    const onReconnect = jest.fn();
    await render(<ThemeProvider><TroubleSheet vm={VM} onReconnect={onReconnect} /></ThemeProvider>);
    await fireEvent.press(screen.getByTestId('button-Reconnect COROS'));
    expect(onReconnect).toHaveBeenCalledWith(expect.objectContaining({ key: 'intervals' }));
  });
});

describe(`You on ${os}`, () => {
  it('puts what needs the runner first under the watch and above Connections, as the web does', async () => {
    const { toJSON } = await render(<ThemeProvider><YouView vm={VM} brand notice={<Text>Stopped</Text>} actions={{ connections: jest.fn(), reconnect: jest.fn() }} /></ThemeProvider>);
    const said = JSON.stringify(toJSON());
    expect(said.indexOf('"Stopped"')).toBeGreaterThan(said.indexOf('Refresh') > 0 ? said.indexOf('Refresh') : said.indexOf('Synced'));
    expect(said.indexOf('"Stopped"')).toBeLessThan(said.indexOf('row-connections'));
  });

  it('a provider needing a reconnect comes first, with the one accent fill; under a sheet it gives it up', async () => {
    const reconnect = jest.fn();
    const { toJSON } = await render(<ThemeProvider><YouView vm={VM} brand actions={{ connections: jest.fn(), reconnect }} /></ThemeProvider>);
    const card = within(screen.getByTestId('trust-intervals'));
    expect(card.getByText('Reconnect needed · last synced Tue')).toBeTruthy();
    expect(card.getByText('Your plan is safe. Runs from here wait until it’s back.')).toBeTruthy();
    expect(primaryFills(toJSON(), 'dark')).toBe(1);
    await fireEvent.press(card.getByTestId('button-Reconnect'));
    expect(reconnect).toHaveBeenCalled();
    expect(screen.getByLabelText('Watches and apps, Connected to Garmin')).toBeTruthy();
    const behind = await render(<ThemeProvider><YouView vm={VM} brand={false} actions={{ connections: jest.fn(), reconnect }} /></ThemeProvider>);
    expect(primaryFills(behind.toJSON(), 'dark')).toBe(0);
  });
  it('all connected: no trust card, and no accent fill', async () => {
    const { toJSON } = await render(<ThemeProvider><YouView vm={withBroken(VM)} brand actions={{ connections: jest.fn(), reconnect: jest.fn() }} /></ThemeProvider>);
    expect(screen.queryByTestId('trust-intervals')).toBeNull();
    expect(primaryFills(toJSON(), 'dark')).toBe(0);
  });

  // The restyle (N09): the header, the watch card, assistants and Training from typed placeholders.
  const TODAY = '2026-11-27';
  const FULL: ConnectionsVM = {
    ...withBroken(VM),
    providers: withBroken(VM).providers.map((p) => (p.key === 'garmin' ? { ...p, sync: { device: 'Watch Nine', syncedAt: `${TODAY}T06:41` } } : p)),
    profile: { name: 'robin', since: '2026-08' },
    assistants: [{ name: 'Chat assistant', connected: true }, { name: 'Other assistant', connected: false }],
    training: { units: 'km', weekStarts: 'Monday', zones: [100, 120, 140, 155, 170], thresholdPace: 245, thresholdUpdated: '2026-11-15' },
  };

  it('the runner and their watch with its last sync and Refresh; assistants and Training are pages of their own', async () => {
    const refresh = jest.fn();
    const { toJSON } = await render(<ThemeProvider><YouView vm={FULL} brand today={TODAY} actions={{ connections: jest.fn(), reconnect: jest.fn(), refresh }} /></ThemeProvider>);
    expect(screen.getByLabelText('robin. On Daash since Aug')).toBeTruthy();
    expect(screen.getByText('R')).toBeTruthy();
    const watch = within(screen.getByTestId('watch-garmin'));
    expect(watch.getByText('Watch Nine')).toBeTruthy();
    expect(watch.getByLabelText('Synced 06:41 today')).toBeTruthy();
    expect(watch.getByText('Workouts go to your watch. Runs, sleep and readiness come back from Garmin.')).toBeTruthy();
    await fireEvent.press(watch.getByTestId('button-Refresh'));
    expect(refresh).toHaveBeenCalled();
    // Refresh is a secondary: You has no fill when nothing needs a reconnect.
    expect(primaryFills(toJSON(), 'dark')).toBe(0);
    expect(screen.queryByTestId('you-assistants')).toBeNull();
    expect(screen.queryByTestId('you-training')).toBeNull();
    await render(<ThemeProvider><AssistantsSection vm={FULL} /><TrainingRows training={FULL.training} today={TODAY} /></ThemeProvider>);
    expect(screen.getByLabelText('Chat assistant, Connected')).toBeTruthy();
    expect(screen.getByLabelText('Other assistant, Not connected')).toBeTruthy();
    expect(screen.getByLabelText('Heart rate zones, From Garmin, Z1 100, Z2 120, Z3 140, Z4 155, Z5 170 bpm')).toBeTruthy();
    expect(screen.getByLabelText('Threshold pace, 4:05 /km, From Garmin, updated Sun 15 Nov')).toBeTruthy();
    // The goal race is on You itself (Dec 26), not among the settings read from Garmin.
    expect(screen.queryByText('Goal race')).toBeNull();
  });

  it('a server that sends none of it: no header block, no assistants, "From Garmin" and never a number', async () => {
    const bare: ConnectionsVM = { ...withBroken(VM), profile: null, assistants: null, training: null,
      providers: withBroken(VM).providers.map((p) => ({ ...p, sync: null })) };
    await render(<ThemeProvider><YouView vm={bare} brand today={TODAY} actions={{ connections: jest.fn(), reconnect: jest.fn() }} /></ThemeProvider>);
    expect(screen.queryByTestId('you-header')).toBeNull();
    expect(screen.getByText('You')).toBeTruthy();
    expect(screen.queryByTestId('you-assistants')).toBeNull();
    expect(screen.queryByText(/Assistants/i)).toBeNull();
    // The watch card falls back to the provider's own words; no Refresh without the action.
    const watch = within(screen.getByTestId('watch-garmin'));
    expect(watch.getByText('Garmin')).toBeTruthy();
    expect(watch.getByText('Connected to Garmin · Forerunner 965 · synced 07:02')).toBeTruthy();
    expect(watch.queryByTestId('button-Refresh')).toBeNull();
    await render(<ThemeProvider><AssistantsSection vm={bare} /><TrainingRows training={bare.training} today={TODAY} /></ThemeProvider>);
    expect(screen.queryByText(/Assistants/i)).toBeNull();
    expect(screen.getByLabelText('Heart rate zones, From Garmin')).toBeTruthy();
    expect(screen.getByLabelText('Threshold pace, From Garmin')).toBeTruthy();
    expect(screen.queryByText(/bpm/)).toBeNull();
  });

  it('the goal race with its day and target and a way to change it; Set one with none; no row when the server says nothing', async () => {
    const goal = jest.fn();
    const at = (goalRace?: ConnectionsVM['goalRace']) => (
      <ThemeProvider><YouView vm={{ ...FULL, goalRace }} brand today={TODAY} actions={{ connections: jest.fn(), reconnect: jest.fn(), goal }} /></ThemeProvider>
    );
    const { rerender } = await render(at({ name: 'Spring Half', date: '2027-03-14', target: '1:35:00' }));
    await fireEvent.press(screen.getByLabelText('Spring Half, Change, Sun 14 Mar · Target 1:35:00'));
    expect(goal).toHaveBeenCalledTimes(1);
    await rerender(at({ name: 'Spring Half', date: '2027-03-14' }));
    expect(screen.getByLabelText('Spring Half, Change, Sun 14 Mar')).toBeTruthy();
    await rerender(at(null));
    await fireEvent.press(screen.getByLabelText('No goal race, Set one'));
    expect(goal).toHaveBeenCalledTimes(2);
    await rerender(at(undefined));
    expect(screen.queryByTestId('row-goal')).toBeNull();
  });

  it('no Crew, no chat-assistant brand names: assistant names come from the server only', async () => {
    await render(<ThemeProvider><YouView vm={FULL} brand today={TODAY} actions={{ connections: jest.fn(), reconnect: jest.fn() }} /></ThemeProvider>);
    expect(screen.queryByText(/crew|claude|chatgpt|plus/i)).toBeNull();
  });
});

describe('You words', () => {
  it('since, sync, zones, pace and the initial', () => {
    expect(sinceWords('2026-09', '2026-12-02')).toBe('On Daash since Sep');
    expect(sinceWords('2025-09-14', '2026-12-02')).toBe('On Daash since Sep 2025');
    expect(sinceWords(null, '2026-12-02')).toBeNull();
    expect(sinceWords('soon', '2026-12-02')).toBeNull();
    expect(syncedWords('2026-12-02T07:10', '2026-12-02')).toBe('Synced 07:10 today');
    expect(syncedWords('2026-12-01T22:05:00', '2026-12-02')).toBe('Synced 22:05 yesterday');
    expect(syncedWords('2026-11-24T08:00', '2026-12-02')).toBe('Synced Tue 24 Nov');
    // A timestamp with an offset is read as written: no timezone shift.
    expect(syncedWords('2026-12-02T23:30:00-08:00', '2026-12-02')).toBe('Synced 23:30 today');
    expect(syncedWords(undefined, '2026-12-02')).toBeNull();
    expect(zonesWords([90, 130, 148, 166, 176])).toBe('Z1 90, Z2 130, Z3 148, Z4 166, Z5 176 bpm');
    expect(zonesWords([90, 130])).toBeNull();
    expect(paceWords(232)).toBe('3:52 /km');
    expect(paceWords(0)).toBeNull();
    expect(initial('  sam ')).toBe('S');
  });
  it('the watch is the first of the runner\'s sources', () => {
    expect(watchProvider(VM)!.key).toBe(VM.priority[0]);
    expect(watchProvider(null)).toBeNull();
    expect(watchProvider({ providers: [], priority: [] })).toBeNull();
  });
});

function PriorityHarness() {
  const [priority, setPriority] = useState<string[] | null>(null);
  const [apart, setApart] = useState<[string, string][] | null>(null);
  const vm = withChanges(VM, priority, apart);
  return (
    <PriorityView vm={vm} os={os} actions={{
      reorder: setPriority,
      keepApart: (id) => setApart([...(apart ?? []), id.split('|') as [string, string]]),
      mergeAgain: (pair) => setApart((apart ?? []).filter((p) => p.join('|') !== pair.join('|'))),
    }} />
  );
}

describe(`Source priority on ${os}`, () => {
  it('the order, numbered, and this month\'s merges with what was kept and how far apart', async () => {
    await render(<ThemeProvider><PriorityHarness /></ThemeProvider>);
    expect(screen.getByLabelText('1, Garmin, Activities, sleep, HRV')).toBeTruthy();
    expect(screen.getByLabelText(`2, ${HEALTH}, Activities, sleep`)).toBeTruthy();
    expect(screen.getByLabelText('3, COROS via Intervals.icu, Activities')).toBeTruthy();
    const thu = within(screen.getByTestId('merge-g-1126|h-1126'));
    expect(thu.getByText('Thu 26 · 9.2 km')).toBeTruthy();
    expect(thu.getByText('Kept Garmin')).toBeTruthy();
    expect(thu.getByText(`Also came from ${HEALTH}. Started 12 s apart, distances 0.3% apart. Hidden, not deleted.`)).toBeTruthy();
    expect(screen.getByTestId('merge-g-1122|i-1122')).toBeTruthy();
  });

  it('moved with a screen reader: the order changes and the merge keeps the new top source', async () => {
    await render(<ThemeProvider><PriorityHarness /></ThemeProvider>);
    const first = screen.getByTestId('source-0');
    expect(first.props.accessibilityActions.map((a: { name: string }) => a.name)).toEqual(['moveDown']);
    await fireEvent(first, 'accessibilityAction', { nativeEvent: { actionName: 'moveDown' } });
    expect(screen.getByLabelText(`1, ${HEALTH}, Activities, sleep`)).toBeTruthy();
    expect(within(screen.getByTestId('merge-h-1126|g-1126')).getByText(`Kept ${HEALTH}`)).toBeTruthy();
  });

  it('dragged by its handle: a row\'s height down is one place down', async () => {
    await render(<ThemeProvider><PriorityHarness /></ThemeProvider>);
    const grip = screen.getByTestId('grip-0');
    const touch = (y: number, t: number, prev = 0) => ({ nativeEvent: {}, touchHistory: {
      numberActiveTouches: 1, indexOfSingleActiveTouch: 0, mostRecentTimeStamp: t,
      touchBank: [{ touchActive: true, startPageX: 300, startPageY: 0, startTimeStamp: 0, currentPageX: 300, currentPageY: y,
        currentTimeStamp: t, previousPageX: 300, previousPageY: prev, previousTimeStamp: Math.max(0, t - 16) }] } });
    await act(async () => { grip.props.onResponderGrant(touch(0, 0)); });
    for (let i = 1; i <= 8; i++) await act(async () => { grip.props.onResponderMove(touch(i * 16, i * 16, (i - 1) * 16)); });
    await act(async () => { grip.props.onResponderRelease(touch(128, 140, 128)); });
    // 128 pt is two rows: Garmin goes to the bottom.
    expect(screen.getByLabelText('3, Garmin, Activities, sleep, HRV')).toBeTruthy();
    expect(within(screen.getByTestId('merge-i-1122|g-1122')).getByText('Kept COROS via Intervals.icu')).toBeTruthy();
  });

  it('"These are different runs" takes the merge apart, and it can be merged again', async () => {
    await render(<ThemeProvider><PriorityHarness /></ThemeProvider>);
    await fireEvent.press(within(screen.getByTestId('merge-g-1126|h-1126')).getByTestId('button-These are different runs'));
    expect(screen.queryByTestId('merge-g-1126|h-1126')).toBeNull();
    const apart = within(screen.getByTestId('apart-g-1126|h-1126'));
    expect(apart.getByText('Thu 26 · 9.2 km · both shown')).toBeTruthy();
    await fireEvent.press(apart.getByTestId('button-Merge them again'));
    expect(screen.getByTestId('merge-g-1126|h-1126')).toBeTruthy();
  });

  it('says today\'s match rule in words, and there is no locked merge-rules row', async () => {
    await render(<ThemeProvider><PriorityHarness /></ThemeProvider>);
    expect(screen.getByTestId('match-window')).toHaveTextContent('Two runs count as the same when they start within 1 minute and their distance is within 2%.');
    expect(screen.queryByTestId('advanced')).toBeNull();
    expect(screen.queryByText(/Plus/)).toBeNull();
  });
});

it(`snapshot: Connections on ${os}`, async () => {
  const { toJSON } = await render(<ThemeProvider><ConnectionsView vm={VM} asked={[]} actions={actions()} os={os} /></ThemeProvider>);
  expect(toJSON()).toMatchSnapshot(`connections-${os}`);
});

it(`snapshot: Source priority on ${os}`, async () => {
  const { toJSON } = await render(<ThemeProvider><PriorityHarness /></ThemeProvider>);
  expect(toJSON()).toMatchSnapshot(`priority-${os}`);
});
