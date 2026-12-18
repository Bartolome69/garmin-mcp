// Today's way into the Coach, in every state of the day (Dec 4): with the Coach on, Today always has
// exactly one card with an Ask the coach link, whatever the day holds (a session still to run, a rest
// day, a run already done, with a note or without one); with the Coach off, none. The link is a text link,
// never a second primary: Today's one fill stays "See the session".
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { PERSONA_TODAY, PERSONA_TODAY_FULL } from '../../testing/persona/today';
import { colors } from '../../theme/calm';
import { ThemeProvider } from '../../theme/ThemeProvider';
import type { CoachNote } from './coachNote';
import type { TodayVM } from './model';
import { TodayView, type TodayActions } from './TodayView';
import type { FeelProps } from '../run/RunView';

const BEFORE: CoachNote = { when: 'before', text: 'Threshold work raises the pace you can hold for a long time.' };
const AFTER: CoachNote = { when: 'after', text: 'Easy means easy, and this was.' };
const RUN_STILL_TO_DO = PERSONA_TODAY;
const REST_DAY: TodayVM = { ...PERSONA_TODAY, session: null as unknown as TodayVM['session'], planStart: null };
const RUN_DONE = PERSONA_TODAY_FULL;

async function draw(vm: TodayVM, { coach = true, note = null as CoachNote | null, feel = null as FeelProps | null } = {}) {
  const askCoach = jest.fn();
  const actions = { signal: jest.fn(), options: jest.fn(), how: jest.fn(), move: jest.fn(), openSession: jest.fn(), refresh: jest.fn(),
    fillWeek: jest.fn(), share: jest.fn(), openRun: jest.fn(), openPlanned: jest.fn(), askCoach } as unknown as TodayActions;
  const utils = await render(
    <ThemeProvider>
      <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: coach }}>
        <TodayView vm={vm} coach={coach} note={note} feel={feel} brand fontScale={1} fresh={{ stale: false, label: '07:02' }}
          error={null} actions={actions} />
      </FlagsProvider>
    </ThemeProvider>,
  );
  return { ...utils, askCoach };
}

const STATES: [string, TodayVM, CoachNote | null][] = [
  ['a session still to run, no note', RUN_STILL_TO_DO, null],
  ['a session still to run, with its note', RUN_STILL_TO_DO, BEFORE],
  ['a rest day, no note', REST_DAY, null],
  ['a run already done, no note', RUN_DONE, null],
  ['a run already done, with its note', RUN_DONE, AFTER],
];

describe('Today’s Ask the coach', () => {
  it.each(STATES)('%s: one Coach card with the link', async (_name, vm, note) => {
    const { askCoach } = await draw(vm, { note });
    expect(screen.getAllByTestId('today-coach')).toHaveLength(1);
    const link = screen.getByTestId('today-ask-coach');
    expect(link).toBeTruthy();
    await fireEvent.press(link);
    expect(askCoach).toHaveBeenCalledTimes(1);
  });
  it.each(STATES)('%s: with the Coach off there is no card', async (_name, vm, note) => {
    await draw(vm, { coach: false, note });
    expect(screen.queryByTestId('today-coach')).toBeNull();
    expect(screen.queryByTestId('today-ask-coach')).toBeNull();
  });
  it('the link is a text link: no accent fill of its own', async () => {
    await draw(RUN_STILL_TO_DO);
    const fill = StyleSheet.flatten(screen.getByTestId('today-ask-coach').props.style)?.backgroundColor;
    expect(fill).not.toBe(colors.accent);
  });
});

// Dec 18 (Bart: "Should the insights be attached to the run so it's clearer?"): after the run, the coach's take
// is part of the Done today card, not a second box under it.
describe('the coach’s take inside the Done today card', () => {
  const ids = (n: unknown): string[] => {
    const out: string[] = [];
    const walk = (x: any) => { if (!x) return; if (Array.isArray(x)) return x.forEach(walk); if (x.props?.testID) out.push(x.props.testID); (x.children ?? []).forEach(walk); };
    walk(n);
    return out;
  };
  it('the run, the take, How did that feel? and the link are one card, before the next session', async () => {
    const save = jest.fn(async () => {});
    const { toJSON, askCoach } = await draw(RUN_DONE, { note: AFTER, feel: { value: { activity_id: '1', level: null, note: null }, save } });
    const unit = within(screen.getByTestId('done-unit'));
    expect(unit.getByTestId('done-today')).toBeTruthy();
    expect(unit.getByTestId('coach-note-text')).toHaveTextContent(`Coach’s take · ${AFTER.text}`);
    // No heading of its own (Dec 18): the take is the card's next line, led by "Coach’s take".
    expect(unit.queryByText('Coach · how it went')).toBeNull();
    expect(unit.getByTestId('coach-note-text').props.accessibilityLabel).toBe(`Coach’s take: ${AFTER.text}`);
    expect(unit.getByTestId('feel')).toBeTruthy();
    await fireEvent.press(unit.getByTestId('today-ask-coach'));
    expect(askCoach).toHaveBeenCalledTimes(1);
    const order = ids(toJSON());
    expect(order.indexOf('done-unit')).toBeLessThan(order.indexOf('session-card'));
    expect(order.filter((t) => t === 'today-coach')).toHaveLength(1);
  });
  it('the row still opens the run, and is a button of its own beside the take’s controls', async () => {
    await draw(RUN_DONE, { note: AFTER });
    const row = screen.getByTestId('done-today');
    expect(row.props.accessibilityRole).toBe('button');
    expect(row.props.accessibilityLabel).toMatch(/^Done today/);
  });
  it('with the Coach off: the Done today row card as before, nothing of the Coach’s', async () => {
    await draw(RUN_DONE, { coach: false, note: AFTER });
    expect(screen.queryByTestId('done-unit')).toBeNull();
    expect(screen.getByTestId('done-today')).toBeTruthy();
    expect(screen.queryByTestId('today-coach')).toBeNull();
  });
});
