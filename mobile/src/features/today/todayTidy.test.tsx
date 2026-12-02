// Today's tidy-up, on iOS and on Android (this suite runs once per platform): one ghost share icon on the
// next-run card, a week strip whose every day is a whole column (a button, or plain when there is nothing to
// open), "This week" in full. "Go as planned" in the accent is in today.test.tsx and the snapshot matrix.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { Platform, StyleSheet } from 'react-native';

import { setAnalyticsSink, type EventProps } from '../../analytics/analytics';
import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { accentButtons, redMarks, smallTargets } from '../../testing/a11y';
import { PERSONA_TODAY } from '../../testing/persona/today';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/tokens';
import type { TodayVM, WeekDay } from './model';
import { TodayView, type TodayActions } from './TodayView';

const os = Platform.OS;
const actions = (): TodayActions => ({
  signal: jest.fn(), recommended: jest.fn(), options: jest.fn(), how: jest.fn(), askWhy: jest.fn(), openSession: jest.fn(), refresh: jest.fn(),
  share: jest.fn(), openRun: jest.fn(), openPlanned: jest.fn(),
});

async function draw(vm: TodayVM, { scheme = 'dark' as 'dark' | 'light', fontScale = 1, a = actions() } = {}) {
  const utils = await render(
    <ThemeProvider initial={scheme}>
      <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: false }}>
        <TodayView vm={vm} coach={false} brand fontScale={fontScale} fresh={{ stale: false, label: '07:02' }}
          refreshing={false} error={null} actions={a} />
      </FlagsProvider>
    </ThemeProvider>,
  );
  return { ...utils, a };
}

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

// A day with nothing below usual: "Go as planned" is Today's one primary. Today is Fri 27 Nov.
const PUSH_DAY: TodayVM = { ...PERSONA_TODAY, readiness: { ...PERSONA_TODAY.readiness, decision: 'push', word: 'Push',
  recommended: { kind: 'as_planned', label: 'Go as planned' } } };

/** A finger goes down on it (and stays): what the control looks like while pressed. */
const grab = (el: Parameters<typeof fireEvent>[0]) => fireEvent(el, 'responderGrant', {
  nativeEvent: { touches: [], changedTouches: [] }, persist: () => {},
  currentTarget: { measure: (cb: (...a: number[]) => void) => cb(0, 0, 100, 48, 0, 0), measureInWindow: (cb: (...a: number[]) => void) => cb(0, 0, 100, 48) },
});

/** The finger slides off without lifting: pressed ends, nothing is pressed. */
const release = (el: Parameters<typeof fireEvent>[0]) => fireEvent(el, 'responderTerminate', { nativeEvent: { touches: [], changedTouches: [] }, persist: () => {} });

const events: [string, EventProps][] = [];
setAnalyticsSink((e, p) => { events.push([e, p]); });
afterEach(() => { events.length = 0; });

describe(`The share icon on the next-run card on ${os}`, () => {
  const icon = () => screen.getByTestId('share-run');
  const rest = () => StyleSheet.flatten(icon().props.style);
  // The pressed look: the style the control has while a finger is down on it.
  const held = async () => { await grab(icon()); const s = StyleSheet.flatten(icon().props.style); await release(icon()); return s; };

  it('is one icon button named "Share run": no label text, no Share pill, no "Share tomorrow" button', async () => {
    await draw(PUSH_DAY);
    expect(icon().props.accessibilityLabel).toBe('Share run');
    expect(icon().props.accessibilityRole).toBe('button');
    expect(within(icon()).queryAllByText(/./)).toHaveLength(0);
    expect(screen.queryByText('Share')).toBeNull();
    expect(screen.queryByTestId('share-today')).toBeNull();
    expect(screen.queryByTestId('share-tomorrow')).toBeNull();
    expect(screen.queryByText(/Share tomorrow/)).toBeNull();
    expect(screen.getAllByLabelText(/share/i)).toHaveLength(1);
  });

  it('is ghost: no fill and no border at rest, in the quiet text colour (never accent, never red)', async () => {
    for (const scheme of ['dark', 'light'] as const) {
      const { toJSON } = await draw(PUSH_DAY, { scheme });
      expect(rest().backgroundColor).toBe('transparent');
      expect(rest().borderWidth).toBeUndefined();
      expect((await held()).backgroundColor).toBe(colors[scheme].sunken);
      const drawn = JSON.stringify(nodes(toJSON()).find((n) => n.props?.testID === 'share-run'));
      expect(drawn).toContain(colors[scheme].text2);
      expect(drawn).not.toContain(colors[scheme].accent);
      expect(drawn).not.toContain(colors[scheme].brand);
      expect(redMarks(toJSON(), scheme)).toEqual([]);
      // It doesn't compete: the one primary is still "Go as planned".
      expect(accentButtons(toJSON(), scheme)).toBe(1);
      await screen.unmount();
    }
  });

  it('is at least 44 (48 on Android) square, and sits last in the card\'s first row, above the title', async () => {
    const { toJSON } = await draw(PUSH_DAY);
    expect(rest().minWidth).toBeGreaterThanOrEqual(44);
    expect(rest().minHeight).toBeGreaterThanOrEqual(44);
    expect(smallTargets(toJSON()).filter((s) => s.startsWith('share-run'))).toEqual([]);
    const row = nodes(toJSON()).find((n) => (n.children ?? []).some((c) => typeof c === 'object' && c.props?.testID === 'share-run')) as Node;
    expect(StyleSheet.flatten(row.props.style).flexDirection).toBe('row');
    expect((row.children as Node[]).at(-1)!.props.testID).toBe('share-run');
    const ids = nodes(toJSON()).map((n) => n.props?.testID).filter(Boolean);
    expect(ids.indexOf('share-run')).toBeLessThan(ids.indexOf('session-open'));
  });

  it('is drawn above the title\'s hit slop, so the part of its 44 that hangs below the row is the icon\'s, not the session link\'s', async () => {
    await draw(PUSH_DAY);
    const title = screen.getByTestId('session-open');
    expect(title.props.hitSlop?.top ?? 0).toBeGreaterThan(0);
    expect(rest().zIndex ?? 0).toBeGreaterThan(StyleSheet.flatten(title.props.style)?.zIndex ?? 0);
  });

  it('runs the share handler once and counts the tap once, with nothing but where it was', async () => {
    const { a } = await draw(PUSH_DAY);
    await fireEvent.press(icon());
    expect(a.share).toHaveBeenCalledTimes(1);
    expect(events).toEqual([['today_share_tapped', { where: 'next_run' }]]);
  });

  it('is not there for a session that has passed', async () => {
    await draw({ ...PUSH_DAY, session: { ...PUSH_DAY.session!, date: '2026-11-26' } });
    expect(screen.queryByTestId('share-run')).toBeNull();
  });

  it('is the only Share on a day with nothing planned: there is no card to put it on', async () => {
    await draw({ ...PUSH_DAY, session: null });
    expect(screen.queryByTestId('share-run')).toBeNull();
    expect(screen.queryByTestId('share-tomorrow')).toBeNull();
  });
});

describe(`The week strip on ${os}`, () => {
  const D = (date: string, day: number, status: WeekDay['status'], type: WeekDay['type'], label: string, extra: Partial<WeekDay> = {}): WeekDay =>
    ({ date, letter: 'x', day, type, label, status, today: false, ...extra });
  const week = (days: WeekDay[]): TodayVM => ({ ...PUSH_DAY, week: { ...PUSH_DAY.week, days } });
  const DAYS = [
    D('2026-11-23', 23, 'rest_done', 'rest', 'Rest'),
    D('2026-11-24', 24, 'done', 'easy', 'Easy', { runId: 'run-24' }),
    D('2026-11-25', 25, 'done', 'tempo', 'Tempo'),
    D('2026-11-26', 26, 'planned', 'easy', 'Easy'),
    D('2026-11-27', 27, 'planned', 'intervals', 'Int', { today: true }),
    D('2026-11-28', 28, 'rest', 'rest', 'Rest'),
    D('2026-11-29', 29, 'planned', 'long', 'Long'),
  ];
  const day = (iso: string) => screen.getByTestId(`day-${iso}`);
  const look = (iso: string) => StyleSheet.flatten(day(iso).props.style);
  const held = async (iso: string) => { await grab(day(iso)); const s = look(iso); await release(day(iso)); return s; };

  it('says each day as "<Weekday D Month>, <session>, <state>"', async () => {
    await draw(week(DAYS));
    expect(day('2026-11-23').props.accessibilityLabel).toBe('Monday 23 November, rest day');
    expect(day('2026-11-24').props.accessibilityLabel).toBe('Tuesday 24 November, Easy, done');
    expect(day('2026-11-26').props.accessibilityLabel).toBe('Thursday 26 November, Easy, planned');
    expect(day('2026-11-27').props.accessibilityLabel).toBe('Friday 27 November, Intervals, planned, today');
    expect(day('2026-11-28').props.accessibilityLabel).toBe('Saturday 28 November, rest day');
    expect(day('2026-11-29').props.accessibilityLabel).toBe('Sunday 29 November, Long run, planned');
  });

  it('a completed day is a button that opens that run', async () => {
    const { a } = await draw(week(DAYS));
    expect(day('2026-11-24').props.accessibilityRole).toBe('button');
    await fireEvent.press(day('2026-11-24'));
    expect(a.openRun).toHaveBeenCalledWith('run-24');
    expect(a.openPlanned).not.toHaveBeenCalled();
  });

  it('today\'s planned day and a later planned day are buttons that open the planned session, by their date', async () => {
    const { a } = await draw(week(DAYS));
    for (const iso of ['2026-11-27', '2026-11-29']) {
      expect(day(iso).props.accessibilityRole).toBe('button');
      expect(day(iso).props.accessibilityHint).toBe('Opens the session');
      await fireEvent.press(day(iso));
    }
    expect((a.openPlanned as jest.Mock).mock.calls).toEqual([['2026-11-27'], ['2026-11-29']]);
    expect(a.openRun).not.toHaveBeenCalled();
  });

  it('a rest day opens nothing, is not a button, has no pressed state, and is still read in order', async () => {
    const { a } = await draw(week(DAYS));
    for (const iso of ['2026-11-23', '2026-11-28']) {
      expect(day(iso).props.accessibilityRole).toBe('summary');
      expect(day(iso).props.accessible).toBe(true);
      expect(day(iso).props.onPress).toBeUndefined();
      const before = look(iso);
      await grab(day(iso));
      expect(look(iso)).toEqual(before);
      await release(day(iso));
      await fireEvent.press(day(iso));
    }
    expect(a.openRun).not.toHaveBeenCalled();
    expect(a.openPlanned).not.toHaveBeenCalled();
    const labels = screen.getAllByLabelText(/^[A-Z][a-z]+day \d+ November/).map((n) => String(n.props.accessibilityLabel));
    expect(labels.map((l) => l.split(' ')[1])).toEqual(['23', '24', '25', '26', '27', '28', '29']);
  });

  it('a done day with no recorded run opens its session by date, like every other done day; a planned day that has passed is plain, as in the Plan tab', async () => {
    const { a } = await draw(week(DAYS));
    expect(day('2026-11-25').props.accessibilityRole).toBe('button');
    await fireEvent.press(day('2026-11-25'));
    expect(a.openPlanned).toHaveBeenCalledWith('2026-11-25');
    expect(a.openRun).not.toHaveBeenCalled();
    expect(day('2026-11-26').props.accessibilityRole).toBe('summary');
    await fireEvent.press(day('2026-11-26'));
    expect(a.openPlanned).toHaveBeenCalledTimes(1);
  });

  it('every tappable day is the whole column, at least 44 wide and tall, and changes when pressed', async () => {
    for (const [iso, at, pressed] of [['2026-11-24', 'transparent', colors.dark.sunken], ['2026-11-29', 'transparent', colors.dark.sunken],
      // Today's own tile is already sunken: pressed, it still changes (to the button grey).
      ['2026-11-27', colors.dark.sunken, colors.dark.button]] as const) {
      await draw(week(DAYS));
      expect(look(iso).flexBasis).toBeGreaterThanOrEqual(44);
      expect(look(iso).minHeight).toBeGreaterThanOrEqual(44);
      expect(look(iso).backgroundColor).toBe(at);
      expect((await held(iso)).backgroundColor).toBe(pressed);
      await screen.unmount();
    }
    // A rest day keeps the column's width, so the strip doesn't jump.
    await draw(week(DAYS));
    expect(look('2026-11-28').flexBasis).toBe(44);
  });

  it('no day is flagged as a small target, and the strip takes back enough padding for seven 44-wide days on a 360 pt phone', async () => {
    const { toJSON } = await draw(week(DAYS));
    expect(smallTargets(toJSON()).filter((s) => s.startsWith('day-'))).toEqual([]);
    const strip = nodes(toJSON()).find((n) => (n.children ?? []).some((c) => typeof c === 'object' && c.props?.testID === 'day-2026-11-23')) as Node;
    const bleed = -(StyleSheet.flatten(strip.props.style).marginHorizontal as number);
    // 360 - 2 × 16 gutter - 2 × 1 border - 2 × 14 padding = 298 inside the card.
    expect(298 + 2 * bleed).toBeGreaterThanOrEqual(7 * 44);
  });
});

describe(`The week card's header on ${os}`, () => {
  it('reads "This week" in full, at 100% and 200%: its own width, never cut to a line, the figures wrapping below it', async () => {
    for (const fontScale of [1, 2]) {
      await draw(PERSONA_TODAY, { fontScale });
      const title = screen.getByTestId('week-heading');
      expect(title).toHaveTextContent('This week');
      expect(title.props.numberOfLines).toBeUndefined();
      expect(title.props.ellipsizeMode).toBeUndefined();
      expect(StyleSheet.flatten(title.props.style).flexShrink).toBe(0);
      const figures = screen.getByTestId('week-km');
      expect(figures.props.numberOfLines).toBeUndefined();
      expect(figures).toHaveTextContent('28 of 54 km · 11 active weeks');
      const row = nodes(screen.toJSON()).find((n) => (n.children ?? []).some((c) => typeof c === 'object' && c.props?.testID === 'week-heading')) as Node;
      expect(StyleSheet.flatten(row.props.style).flexWrap).toBe('wrap');
      expect(StyleSheet.flatten(row.props.style).alignItems).not.toBe('baseline');
      await screen.unmount();
    }
  });
});
