// Goal confidence draws the server's words for made-up runners (tests/fixtures/confidence.json, which the web app's test
// draws too): the estimate beside the goal, the gap, what would help, the factors with their labels, and the trend.
// The goal is changed on the screen. The score is not a chance, and thin data shows none.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';

import said from '../../../../tests/fixtures/confidence.json';
import saidV1 from '../../../../tests/fixtures/confidence_v1.json';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { ConfidenceSummary, ConfidenceView } from './ConfidenceView';
import { ConfidenceViewV1 } from './ConfidenceViewV1';
import { sampleConfidence, type ConfidenceAnswer } from './confidence';

const SAID = said as unknown as Record<string, ConfidenceAnswer>;
const draw = (answer: ConfidenceAnswer, onTarget?: (t: string) => Promise<void>) => render(<ThemeProvider><ConfidenceView answer={answer} onTarget={onTarget} /></ThemeProvider>);

describe('goal confidence', () => {
  it.each(Object.keys(SAID))('%s: draws every sentence the server sent', async (name) => {
    const d = SAID[name];
    const { toJSON } = await draw(d, async () => {});
    await fireEvent.press(screen.getByTestId('confidence-how-toggle'));
    const text = JSON.stringify(toJSON()).replace(/\\"/g, '"');
    const lines = [d.headline, d.band_said, d.how, d.gap?.line, d.estimate?.said, d.result?.line, d.set_target, d.data_note, d.past_line, d.trend?.line,
      d.change?.line, d.change?.score_line, d.change?.week, ...(d.change?.reasons ?? []).flatMap((r) => [r.title, r.label, r.text]),
      ...(d.actions ?? []).flatMap((a) => [a.text, a.why]), ...d.factors.flatMap((f) => [f.label, f.line])].filter((t): t is string => !!t);
    expect(lines.filter((t) => !text.includes(t))).toEqual([]);
    expect(text).not.toMatch(/undefined|% chance|NaN/);
  });

  it('no goal race: Build a plan, only when the server says the builder is on', async () => {
    const none = Object.values(SAID).find((d) => d.state === 'no_goal')!;
    for (const View of [ConfidenceView, ConfidenceViewV1]) {
      const onBuild = jest.fn();
      const { rerender, unmount } = await render(<ThemeProvider><View answer={none} onBuild={onBuild} /></ThemeProvider>);
      expect(screen.queryByText('Build a plan')).toBeNull();
      await rerender(<ThemeProvider><View answer={{ ...none, build: true }} onBuild={onBuild} /></ThemeProvider>);
      await fireEvent.press(screen.getByText('Build a plan'));
      expect(onBuild).toHaveBeenCalledTimes(1);
      await unmount();
    }
  });

  it('thin data shows no score and says missing days are not poor training', async () => {
    await draw(SAID.sparse);
    expect(screen.queryByTestId('confidence-score')).toBeNull();
    expect(screen.queryByTestId('confidence-factors')).toBeNull();
  });

  it('says what changed this week, and leaves it out when the server does', async () => {
    const { unmount } = await draw(SAID['fresh-race']);
    expect(screen.getByTestId('confidence-change-pace')).toHaveTextContent(/10 km race/);
    await unmount();
    await draw(SAID['after-race']);
    expect(screen.queryByTestId('confidence-change')).toBeNull();
  });

  it('the score and the finish time alone (Dec 31): no empty card, and nothing said to be missing', async () => {
    const part = ({ estimate, ...d }: ConfidenceAnswer) => ({ ...Object.fromEntries((['version', 'state', 'race', 'headline', 'score', 'score_said', 'band', 'band_said', 'honest',
      'weeks_left', 'days_left', 'finish_only', 'taper', 'today', 'units', 'goal', 'feel', 'how'] as (keyof ConfidenceAnswer)[]).filter((k) => k in d).map((k) => [k, (d as ConfidenceAnswer)[k]])),
      factors: [], estimate: estimate && { said: estimate.said, range_said: estimate.range_said } }) as unknown as ConfidenceAnswer;
    for (const [View, whole] of [[ConfidenceView, Object.values(SAID).find((d) => d.state === 'ok' && d.estimate)!], [ConfidenceViewV1, saidV1 as unknown as ConfidenceAnswer]] as const) {
      const { toJSON, unmount } = await render(<ThemeProvider><View answer={part(whole)} /></ThemeProvider>);
      const text = JSON.stringify(toJSON());
      expect([whole.score_said, whole.estimate!.said, whole.headline].filter((t) => !text.includes(t as string))).toEqual([]);
      expect(text).not.toMatch(/undefined|Next step|What this rests on|What would help|What to do next|\bPro\b/);
      await unmount();
    }
  });

  it('an answer without a version, for an account the new one is not on for, is drawn as it was', async () => {
    const old = saidV1 as unknown as ConfidenceAnswer;
    const setTarget = jest.fn();
    const { toJSON, unmount } = await render(<ThemeProvider><ConfidenceViewV1 answer={old} onSetTarget={setTarget} /></ThemeProvider>);
    const text = JSON.stringify(toJSON());
    expect([old.headline, old.honest, old.band_said, old.next_step, old.how, old.estimate!.said, ...old.factors.map((f) => f.line)]
      .filter((t) => !text.includes(t as string))).toEqual([]);
    expect(screen.getByTestId('confidence-score')).toHaveTextContent(`${old.score_said} of 100`);
    expect(screen.queryByTestId('confidence-feel')).toBeNull();
    expect(screen.queryByText('Set a goal time')).toBeNull();
    await fireEvent.press(screen.getByText('Set a target'));
    expect(setTarget).toHaveBeenCalled();
    await unmount();
    await render(<ThemeProvider><ConfidenceSummary answer={old} onOpen={() => {}} /></ThemeProvider>);
    expect(screen.getByText(/^Daash estimate/)).toBeTruthy();
    expect(screen.getByTestId('confidence-score')).toHaveTextContent(`${old.score_said} of 100`);
  });

  it('changes the goal on the screen, and says why a time could not be read', async () => {
    const onTarget = jest.fn(async (t: string) => { if (t === 'soon') throw new Error('Write the target as a finish time like 1:21.'); });
    await draw(SAID['marathon-330'], onTarget);
    await fireEvent.press(screen.getByText('Change goal'));
    expect(screen.getByTestId('confidence-goal-time').props.value).toBe('3:30');
    await fireEvent.changeText(screen.getByTestId('confidence-goal-time'), 'soon');
    await fireEvent.press(screen.getByText('Save goal'));
    await waitFor(() => expect(screen.getByTestId('confidence-goal-problem')).toHaveTextContent(/finish time/));
    await fireEvent.changeText(screen.getByTestId('confidence-goal-time'), '3:20');
    await fireEvent.press(screen.getByText('Save goal'));
    await waitFor(() => expect(screen.queryByTestId('confidence-goal-form')).toBeNull());
    expect(onTarget).toHaveBeenLastCalledWith('3:20');
    await fireEvent.press(screen.getByText('Change goal'));
    await fireEvent.press(screen.getByText('I just want to finish'));
    await waitFor(() => expect(onTarget).toHaveBeenLastCalledWith('finish'));
  });

  it('asks whether the estimate feels right, keeps a tap at once, and takes a reason after', async () => {
    const asked = SAID['marathon-330'].feel!;
    const onFeel = jest.fn(async (said: string, why: string) => {
      if (why === 'broken') throw new Error('Keep it to 280 characters.');
      return { ...asked, said, why: why || null };
    });
    await render(<ThemeProvider><ConfidenceView answer={SAID['marathon-330']} onFeel={onFeel} /></ThemeProvider>);
    expect(screen.getByText(asked.question)).toBeTruthy();
    expect(screen.getByText(asked.note)).toBeTruthy();
    expect(screen.queryByTestId('confidence-feel-why')).toBeNull();
    await fireEvent.press(screen.getByTestId('confidence-feel-too_slow'));
    await waitFor(() => expect(screen.getByTestId('confidence-feel-why')).toBeTruthy());
    expect(onFeel).toHaveBeenLastCalledWith('too_slow', '');
    expect(screen.getByTestId('confidence-feel-too_slow').props.accessibilityState).toMatchObject({ checked: true });
    await fireEvent.changeText(screen.getByTestId('confidence-feel-why'), 'broken');
    await fireEvent.press(screen.getByText('Save reason'));
    await waitFor(() => expect(screen.getByTestId('confidence-feel-said')).toHaveTextContent(/280/));
    await fireEvent.changeText(screen.getByTestId('confidence-feel-why'), 'My last long run was into the wind');
    await fireEvent.press(screen.getByText('Save reason'));
    await waitFor(() => expect(screen.getByTestId('confidence-feel-said')).toHaveTextContent(/reason saved/));
    expect(onFeel).toHaveBeenLastCalledWith('too_slow', 'My last long run was into the wind');
  });

  it('asks nothing where there is no estimate', async () => {
    await render(<ThemeProvider><ConfidenceView answer={SAID.sparse} onFeel={async () => SAID['marathon-330'].feel!} /></ThemeProvider>);
    expect(screen.queryByTestId('confidence-feel')).toBeNull();
  });

  it('Progress summarises it and opens the full screen', async () => {
    const open = jest.fn();
    await render(<ThemeProvider><ConfidenceSummary answer={sampleConfidence()} onOpen={open} /></ThemeProvider>);
    expect(screen.getByTestId('goal-confidence')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText(/^Goal confidence\. /));
    expect(open).toHaveBeenCalled();
  });
});
