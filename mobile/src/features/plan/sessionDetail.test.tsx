// Session detail's restyle (design brief N04: not designed, the current screen on the tokens and
// shared components): the type tag, the 28 title, the workout bar, share as the small icon button,
// Send to watch as the one primary, and "Ask the coach" (Coach on) as a secondary. iOS and Android.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import { accentButtons, brandFills, smallTargets } from '../../testing/a11y';
import { usePersonaWeek } from '../../testing/persona/mocks';
import { PERSONA_PLAN, PERSONA_PLAN_COACH } from '../../testing/persona/plan';
import { colors, type as scale } from '../../theme/calm';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { findSession } from './model';
import { SessionDetailView } from './SessionDetailView';

usePersonaWeek();

async function draw(id: string, { coach = false, vm = PERSONA_PLAN, share = true } = {}) {
  const fns = { send: jest.fn(), move: jest.fn(), swap: jest.fn(), skip: jest.fn(), resend: jest.fn(), remove: jest.fn(), trouble: jest.fn(), ask: jest.fn(), share: jest.fn() };
  const { share: onShare, ask, ...rest } = fns;
  const utils = await render(
    <ThemeProvider>
      <SessionDetailView session={findSession(vm, id)!} basis={vm.basis} coach={coach} step={0} onStep={jest.fn()}
        actions={{ ...rest, ask, ...(share ? { share: onShare } : {}) }} />
    </ThemeProvider>,
  );
  return { ...utils, ...fns };
}

describe('Session detail, restyled', () => {
  it('the title is the 28 size, under the session-type word', async () => {
    await draw('2026-12-02-intervals');
    const title = screen.getAllByRole('header')[0];
    expect(title).toHaveTextContent('10 × 400 m');
    expect(StyleSheet.flatten(title.props.style).fontSize).toBe(scale.t28.fontSize);
    expect(screen.getByTestId('type-intervals')).toBeTruthy();
  });

  it('today\'s readiness shows on a session still to run, not on one that is done', async () => {
    const readiness = { word: 'Take it easier', summary: 'Sleep was short.', garminScore: 41, decision: 'back_off', signals: [] } as never;
    const s = findSession(PERSONA_PLAN, '2026-12-02-intervals')!;
    const show = (done: boolean) => render(<ThemeProvider><SessionDetailView session={{ ...s, done }} basis={null} coach={false} step={0} onStep={jest.fn()}
      readiness={readiness} actions={{ send: jest.fn(), move: jest.fn(), swap: jest.fn(), skip: jest.fn(), resend: jest.fn(), remove: jest.fn(), trouble: jest.fn() }} /></ThemeProvider>);
    const { unmount } = await show(false);
    expect(screen.getByTestId('session-readiness')).toHaveTextContent(/41.*Take it easier.*Sleep was short\./);
    await unmount();
    await show(true);
    expect(screen.queryByTestId('session-readiness')).toBeNull();
  });

  it('what the run is for sits under the title, set as a run\'s verdict and take are, the same with the Coach on or off', async () => {
    const s = findSession(PERSONA_PLAN, '2026-12-02-intervals')!;
    const purpose = { kind: 'speed', head: 'Build speed and a more efficient stride.', text: 'Short, fast reps train your running economy.' };
    const vm = { ...PERSONA_PLAN, weeks: PERSONA_PLAN.weeks.map((w) => ({ ...w, days: w.days.map((day) => ({ ...day,
      sessions: day.sessions.map((x) => (x.id === s.id ? { ...x, detail: { ...x.detail!, purpose } } : x)) })) })) };
    for (const coach of [false, true]) {
      const { unmount } = await draw(s.id, { coach, vm });
      expect(screen.getByTestId('purpose')).toBeTruthy();
      expect(StyleSheet.flatten(screen.getByText(purpose.head).props.style).fontSize).toBe(scale.t20.fontSize);
      expect(StyleSheet.flatten(screen.getByText(purpose.text).props.style).fontSize).toBe(scale.t15.fontSize);
      await unmount();
    }
  });

  it('an older server sends no purpose, and nothing is drawn for it', async () => {
    const s = findSession(PERSONA_PLAN, '2026-12-02-intervals')!;
    await render(
      <ThemeProvider>
        <SessionDetailView session={{ ...s, detail: { ...s.detail!, purpose: undefined } }} basis={PERSONA_PLAN.basis} coach={false} step={0} onStep={jest.fn()}
          actions={{ send: jest.fn(), move: jest.fn(), swap: jest.fn(), skip: jest.fn(), resend: jest.fn(), remove: jest.fn(), trouble: jest.fn() }} />
      </ThemeProvider>,
    );
    expect(screen.queryByTestId('purpose')).toBeNull();
  });

  it('the structure is the shared workout bar, named by the session\'s parts', async () => {
    const s = findSession(PERSONA_PLAN, '2026-12-02-intervals')!;
    await draw('2026-12-02-intervals');
    expect(screen.getByTestId('workout-bar').props.accessibilityLabel).toBe(`Session structure: ${s.detail!.legend.join(', ')}`);
  });

  it('share is the small icon button, named for what it shares, a 44 pt target; not a filled button', async () => {
    const { toJSON, share } = await draw('2026-12-02-intervals');
    const button = screen.getByTestId('share-session');
    expect(button.props.accessibilityLabel).toBe('Share this run as an image');
    expect(screen.queryByTestId('button-Share')).toBeNull();
    expect(smallTargets(toJSON())).toEqual([]);
    await fireEvent.press(button);
    expect(share).toHaveBeenCalledTimes(1);
  });

  it('no share icon when the screen offers no share', async () => {
    await draw('2026-12-02-intervals', { share: false });
    expect(screen.queryByTestId('share-session')).toBeNull();
  });

  it('Send to watch is the one accent fill; nothing red', async () => {
    const { toJSON } = await draw('2026-12-02-intervals');
    expect(accentButtons(toJSON(), 'dark')).toBe(1);
    expect(brandFills(toJSON(), 'dark')).toBe(0);
    expect(StyleSheet.flatten(screen.getByTestId('button-Send to watch').props.style).backgroundColor).toBe(colors.accent);
  });

  it('Coach on: the note in a plain card (the hairline border) and "Ask the coach" as a secondary; still one accent', async () => {
    const { toJSON, ask } = await draw('2026-12-02-intervals', { coach: true, vm: PERSONA_PLAN_COACH });
    const card = StyleSheet.flatten(screen.getByTestId('coach-note').props.style);
    expect(card.backgroundColor).toBe(colors.surface);
    expect([card.borderWidth, card.borderColor]).toEqual([1, colors.line]);
    expect(screen.queryByText('Ask about this session')).toBeNull();
    const button = screen.getByTestId('button-Ask the coach');
    expect(StyleSheet.flatten(button.props.style).backgroundColor).toBe('transparent');
    await fireEvent.press(button);
    expect(ask).toHaveBeenCalledTimes(1);
    expect(accentButtons(toJSON(), 'dark')).toBe(1);
  });
});
