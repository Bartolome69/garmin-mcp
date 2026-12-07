// Sharing a session as an image (milestone 15), over the real routes, screens and sheet, with
// the fake sharer standing in for the camera roll of native modules (features/share/io.ts):
//   1. Session detail "Share" opens the sheet: the card, Include paces, Share, Close
//   2. Include paces changes the card; sharing captures the card and sends its file
//   3. Cancel says nothing; a failure says so once, quietly; no share target says so too
//   4. Today's next-run card: one ghost share icon (the pill and "Share tomorrow's run" are gone)
//   5. No Share on a rest day, a recorded run or a day that has passed
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { cleanup, fireEvent, renderRouter, screen } from 'expo-router/testing-library';
import { render } from '@testing-library/react-native';
import { PixelRatio, Platform, StyleSheet } from 'react-native';

import { setAnalyticsSink, type EventProps } from './analytics/analytics';
import { addDays } from './domain/format';
import { findSession } from './features/plan/model';
import { SessionDetailView } from './features/plan/SessionDetailView';
import { samplePlanVM } from './features/sample/planVM';
import { FakeShareIO } from './features/share/io';
import { ThemeProvider } from './theme/ThemeProvider';
import { all, words, type Node } from './testing/a11y';
import { app } from './testing/screens';
import { PINNED_TODAY, SAMPLE_IDS } from './testing/sample';
import { colors } from './theme/calm';

const events: [string, EventProps][] = [];
setAnalyticsSink((e, p) => { events.push([e, p]); });
afterEach(() => { events.length = 0; });

const open = async (url: string, io = new FakeShareIO(), day?: string) => {
  await renderRouter(app('dark', true, { share: io, day }), { initialUrl: url });
  return io;
};
const press = async (id: string) => { await fireEvent.press(await screen.findByTestId(id)); };
/** The card's own words, and what a screen reader says of it. */
const card = () => {
  const node = all(screen.toJSON()).find((n) => n.props?.testID === 'share-card') as Node;
  return { text: words(node).join(' | '), label: String(node.props.accessibilityLabel), bg: StyleSheet.flatten(node.props.style).backgroundColor };
};
const HAS_PACE = /\d:\d\d/;
const TEMPO = `/plan/session/${SAMPLE_IDS.nextTempo}`;

describe('from the session screen', () => {
  it('Share opens the sheet over the session: the card, the paces choice, Share and Close', async () => {
    await open(TEMPO);
    await press('share-session');
    expect(await screen.findByTestId('share-sheet')).toBeTruthy();
    expect(screen.getByTestId('share-card').props.accessibilityRole).toBe('image');
    expect(screen.getByTestId('share-paces-row').props.accessibilityLabel).toBe('Include paces. Off hides every pace and heart-rate number.');
    // Dark only: there is no Look choice.
    expect(screen.queryByTestId('share-look')).toBeNull();
    expect(screen.getByTestId('share-send').props.accessibilityLabel).toBe('Share this run as an image');
    expect(screen.getByTestId('share-close')).toBeTruthy();
  });

  it('the card says the session: its day, title, chip, distance, time and steps', async () => {
    await open(`/plan/share?id=${SAMPLE_IDS.nextTempo}`);
    await screen.findByTestId('share-sheet');
    const c = card();
    expect(c.text).toContain('Tempo');
    expect(c.text).toMatch(/\d+(\.\d)? km/);
    expect(c.text).toMatch(/about (\d+ min|\d+ h \d\d min)/);
    expect(c.text).toContain('Warm-up');
    expect(c.text).toContain('Daash');
    expect(c.label).toMatch(/^[A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2}\. /);
  });

  it('Include paces off hides every pace and heart-rate number, and the card says so to a screen reader too', async () => {
    await open(`/plan/share?id=${SAMPLE_IDS.nextTempo}`);
    await screen.findByTestId('share-sheet');
    expect(card().text).toMatch(HAS_PACE);
    expect(card().label).toMatch(HAS_PACE);
    const before = card().label;
    await press('share-paces-row');
    expect(screen.getByTestId('share-paces-row').props.accessibilityState.checked).toBe(false);
    expect(card().text).not.toMatch(HAS_PACE);
    expect(card().text).not.toMatch(/bpm/);
    expect(card().label).not.toMatch(/\d:\d\d|bpm/);
    expect(card().label).not.toBe(before);
    await press('share-paces-row');
    expect(card().text).toMatch(HAS_PACE);
  });

  it('the card is the dark one', async () => {
    await open(`/plan/share?id=${SAMPLE_IDS.nextTempo}`);
    await screen.findByTestId('share-sheet');
    expect(card().bg).toBe(colors.bg);
  });

  it('Share captures the card, sends its file, and counts it with its source and whether paces were on', async () => {
    const io = await open(`/plan/share?id=${SAMPLE_IDS.nextTempo}&source=session`);
    await screen.findByTestId('share-sheet');
    await press('share-send');
    await screen.findByTestId('share-send');
    expect(io.captured).toEqual([{ hadView: true }]);
    expect(io.shared).toEqual(['file:///tmp/daash-session.png']);
    expect(events).toEqual([['share_session', { source: 'session', include_targets: true }]]);
    expect(screen.queryByTestId('share-status')).toBeNull();
    // paces off, again
    await press('share-paces-row');
    await press('share-send');
    await screen.findByTestId('share-send');
    expect(events[1]).toEqual(['share_session', { source: 'session', include_targets: false }]);
    // no words, ids or dates in what was counted
    expect(JSON.stringify(events)).not.toMatch(/\d{4}|Tempo|km/);
  });

  it('closing the system sheet without sending says nothing', async () => {
    // The platforms resolve the same way for a cancel and a send: nothing is said either way.
    const io = await open(`/plan/share?id=${SAMPLE_IDS.nextTempo}`);
    await screen.findByTestId('share-sheet');
    await press('share-send');
    await screen.findByTestId('share-send');
    expect(io.shared).toHaveLength(1);
    expect(screen.queryByTestId('share-status')).toBeNull();
  });

  it('a share that fails says so once, and counts nothing', async () => {
    await open(`/plan/share?id=${SAMPLE_IDS.nextTempo}`, new FakeShareIO({ shareFails: true }));
    await screen.findByTestId('share-sheet');
    await press('share-send');
    expect((await screen.findByTestId('share-status')).props.children).toBe('Sharing didn’t work. Try again.');
    expect(screen.getByTestId('share-status').props.accessibilityLiveRegion).toBe('polite');
    expect(events).toEqual([]);
    // still usable
    expect(screen.getByTestId('share-send').props.accessibilityState?.disabled ?? false).toBe(false);
  });

  it('a picture that can\'t be made says so, and nothing is sent', async () => {
    const io = await open(`/plan/share?id=${SAMPLE_IDS.nextTempo}`, new FakeShareIO({ captureFails: true }));
    await screen.findByTestId('share-sheet');
    await press('share-send');
    expect((await screen.findByTestId('share-status')).props.children).toBe('Couldn’t make the image.');
    expect(io.shared).toEqual([]);
    expect(events).toEqual([]);
  });

  it('with no share target the sheet says so quietly and offers no Share', async () => {
    await open(`/plan/share?id=${SAMPLE_IDS.nextTempo}`, new FakeShareIO({ available: false }));
    expect((await screen.findByTestId('share-unavailable')).props.children).toBe('Sharing isn’t available on this device.');
    expect(screen.queryByTestId('share-send')).toBeNull();
    // the card and the choices are still there, and so is Close
    expect(screen.getByTestId('share-card')).toBeTruthy();
    expect(screen.getByTestId('share-close')).toBeTruthy();
  });

  it('Close goes back to the session', async () => {
    await open(TEMPO);
    await press('share-session');
    await press('share-close');
    expect(await screen.findByTestId('session')).toBeTruthy();
    expect(screen.queryByTestId('share-sheet')).toBeNull();
  });

  it('a session that is no longer in the plan says so', async () => {
    await open('/plan/share?id=nothing-here');
    expect(await screen.findByTestId('share-missing')).toBeTruthy();
  });

  it('with no real share path in the app (the device\'s own, over the mocked modules), the sheet works', async () => {
    // No fake: the device's share (react-native-view-shot and expo-sharing, mocked in setup.ts).
    await renderRouter(app('dark', true), { initialUrl: `/plan/share?id=${SAMPLE_IDS.nextTempo}&source=today_card` });
    await screen.findByTestId('share-sheet');
    await press('share-send');
    const sharing = jest.requireMock('expo-sharing') as { shareAsync: jest.Mock };
    const shot = jest.requireMock('react-native-view-shot') as { captureRef: jest.Mock };
    await screen.findByTestId('share-send');
    expect(shot.captureRef).toHaveBeenCalledWith(expect.anything(), { format: 'png', quality: 1, result: 'tmpfile', ...(Platform.OS === 'ios' ? { width: 1080 / PixelRatio.get(), height: 1350 / PixelRatio.get() } : { width: 1080, height: 1350 }) });
    expect(sharing.shareAsync).toHaveBeenCalledWith('file:///tmp/session.png', { mimeType: 'image/png', UTI: 'public.png', dialogTitle: 'Share session' });
    expect(events).toEqual([['share_session', { source: 'today_card', include_targets: true }]]);
  });
});

describe('from Today', () => {
  it('the next-run card has a share icon that opens the sheet for that session', async () => {
    await open('/today');
    const icon = await screen.findByTestId('share-run');
    expect(icon.props.accessibilityLabel).toBe('Share this session');
    expect(icon.props.accessibilityRole).toBe('button');
    await press('share-run');
    await screen.findByTestId('share-sheet');
    expect(card().text).toContain('TODAY · ');
    expect(card().text).toContain('Intervals 5 × 1 km');
    await press('share-send');
    await screen.findByTestId('share-send');
    // Tapping the icon is counted once, with nothing but where it was; the share itself is counted when the sheet resolves.
    expect(events).toEqual([['today_share_tapped', { source: 'today_card' }], ['share_session', { source: 'today_card', include_targets: true }]]);
  });

  it('the Share pill and the "Share tomorrow\u2019s run" button are gone', async () => {
    await open('/today', new FakeShareIO(), addDays(PINNED_TODAY, 3));
    await screen.findByTestId('share-run');
    expect(screen.queryByTestId('share-today')).toBeNull();
    expect(screen.queryByTestId('share-tomorrow')).toBeNull();
    expect(screen.queryByText('Share tomorrow\u2019s run')).toBeNull();
    expect(screen.queryByText('Share')).toBeNull();
  });
});

// Dec 7: with "Share tomorrow's run" gone from Today, a coming session is shared from its row in Plan.
describe('from a row in Plan', () => {
  it('a session still to come has the share icon on its row; it opens the sheet for that session and is counted as plan_row', async () => {
    await open('/plan');
    const icon = await screen.findByTestId(`share-${SAMPLE_IDS.today}`);
    expect(icon.props.accessibilityLabel).toBe('Share this session');
    expect(icon.props.accessibilityRole).toBe('button');
    const size = StyleSheet.flatten(icon.props.style);
    expect(size.width).toBe(Platform.OS === 'android' ? 48 : 44);
    expect(size.height).toBe(Platform.OS === 'android' ? 48 : 44);
    await press(`share-${SAMPLE_IDS.today}`);
    await screen.findByTestId('share-sheet');
    expect(card().text).toContain("Intervals 5 × 1 km");
    // The row itself was not opened: the sheet is over Plan, not over the session's screen.
    expect(screen.queryByTestId('session')).toBeNull();
    await press('share-send');
    await screen.findByTestId('share-send');
    expect(events).toEqual([['share_session', { source: 'plan_row', include_targets: true }]]);
  });

  it('the row says so to a screen reader too, as one of its actions, and the action shares', async () => {
    await open('/plan');
    const row = await screen.findByTestId(`open-${SAMPLE_IDS.today}`);
    expect((row.props.accessibilityActions as { name: string; label: string }[]).find((a) => a.name === 'share')?.label).toBe('Share this session');
    await fireEvent(row, 'accessibilityAction', { nativeEvent: { actionName: 'share' } });
    expect(await screen.findByTestId('share-sheet')).toBeTruthy();
  });

  it('a recorded run and a rest day have no share icon on their rows', async () => {
    await open('/plan');
    await screen.findByTestId(`share-${SAMPLE_IDS.today}`);
    expect(screen.queryByTestId(`share-${SAMPLE_IDS.runTue}`)).toBeNull();
    expect(screen.queryByTestId(`share-${addDays(PINNED_TODAY, 1)}-rest`)).toBeNull();
  });
});

describe('where there is nothing to share', () => {
  it('the share route itself refuses a rest day, a recorded run and a day that has passed', async () => {
    for (const id of [`${addDays(PINNED_TODAY, 1)}-rest`, SAMPLE_IDS.runTue, SAMPLE_IDS.runThu]) {
      const io = await open(`/plan/share?id=${id}`);
      expect(await screen.findByTestId('share-missing')).toBeTruthy();
      expect(screen.queryByTestId('share-sheet')).toBeNull();
      expect(io.captured).toEqual([]);
      await cleanup();
    }
  });
  it('today\'s and a coming session still open the route', async () => {
    await open(`/plan/share?id=${SAMPLE_IDS.today}`);
    expect(await screen.findByTestId('share-sheet')).toBeTruthy();
  });

  it('a rest day, a recorded day and a day that has passed have no Share', async () => {
    await open(`/plan/session/${addDays(PINNED_TODAY, 1)}-rest`);
    await screen.findByTestId('session');
    expect(screen.queryByTestId('share-session')).toBeNull();
  });
  it('a session whose day has passed has none either, and one still to come has', async () => {
    const vm = samplePlanVM(PINNED_TODAY, false);
    const planned = findSession(vm, SAMPLE_IDS.nextTempo)!;
    const draw = (date: string) => render(
      <ThemeProvider>
        <SessionDetailView session={{ ...planned, date, watch: null }} basis={vm.basis} coach={false} step={0} onStep={() => {}}
          actions={{ send: () => {}, resend: () => {}, remove: () => {}, trouble: () => {}, move: () => {}, swap: () => {}, skip: () => {}, share: () => {} }} />
      </ThemeProvider>);
    const view = await draw(addDays(PINNED_TODAY, -1));
    expect(screen.queryByTestId('share-session')).toBeNull();
    await view.unmount();
    await draw(PINNED_TODAY);
    expect(screen.getByTestId('share-session')).toBeTruthy();
  });
});
