// A race's result on Run Detail (Dec 5), rendered on iOS and Android from the server's own answers for three
// synthetic worlds (runDetail.fixture.json, from tests/fixtures/run_detail/race_*.json): a Battersea Half in
// 1:21:33 with a 1:25 goal, the same run with no goal, and a 10 km whose second half faded. The headline, the
// goal and the story are the server's words; this proves the app lays them out, draws nothing for a goal there
// is not, fires race_result_viewed once with two yes/no answers and no text, and leaves any other run alone.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';

import { setAnalyticsSink, type EventProps } from '../../analytics/analytics';
import { serverPayload } from '../../analytics/serverSink';
import { a11yElements, all, redMarks, sharedNames, smallTargets, unnamed } from '../../testing/a11y';
import { usePersonaWeek } from '../../testing/persona/mocks';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { analysedRuns } from '../sample/runs';
import { runQuestion, type RunDetail, type RunResponse } from './model';
import { RunView } from './RunView';

usePersonaWeek();
afterEach(() => setAnalyticsSink(null));

const CASES = analysedRuns();
const half = CASES.race_battersea_half;
const noGoal = CASES.race_no_goal;
const blowup = CASES.race_blowup;
const response = (d: RunDetail): RunResponse => ({ id: String(d.activity_id), detail: d });

async function draw(d: RunDetail, coach = false) {
  const onAsk = jest.fn();
  const sent: [string, EventProps][] = [];
  setAnalyticsSink((e, p) => { sent.push([e, p]); });
  const utils = await render(<ThemeProvider><RunView res={response(d)} coach={coach} onAsk={onAsk} /></ThemeProvider>);
  return { ...utils, onAsk, sent };
}

const ids = (tree: unknown) => all(tree).map((n) => n.props?.testID).filter(Boolean) as string[];
const words = (tree: unknown) => all(tree).filter((n) => n.type === 'Text').flatMap((n) => (n.children ?? []).filter((c): c is string => typeof c === 'string'));

describe('the fixtures are the server\'s answers for a race', () => {
  it('Battersea Half: 21.3 km in 1:21:33 at 3:50, the headline, the goal and the story', () => {
    expect(half.verdict).toBe('Battersea Half done in 1:21:33, 3:27 under your 1:25 goal and a negative split.');
    expect(half.race!.headline).toBe(half.verdict);
    expect(half.race!.facts).toEqual(['beat_goal', 'negative_split']);
    expect(half.stats.slice(0, 3).map((s) => `${s.v} ${s.l}`)).toEqual(['21.3 km', '1:21:33 time', '3:50 /km avg']);
    expect(half.race!.goal).toMatchObject({ goal_time: '1:25', actual_time: '1:21:33', time_delta: '3:27 under goal', beat: true });
    expect(half.race!.story).toMatchObject({ first_half: '3:54', second_half: '3:45', kind: 'negative' });
  });
  it('the same run with no goal says nothing of a goal or a PB', () => {
    expect(noGoal.race!.has_goal).toBe(false);
    expect(noGoal.race!.goal).toBeUndefined();
    expect(noGoal.race!.rows).toBeUndefined();
    const { headline, story, recovery } = noGoal.race!;
    expect(JSON.stringify([headline, story!.text, recovery.text])).not.toMatch(/goal|PB|personal best/i);
    expect(noGoal.race!.facts.every((f) => f !== 'beat_goal' && f !== 'pb')).toBe(true);
    expect(noGoal.verdict).toBe('Battersea Half done in 1:21:33 at 3:50 /km, with a negative split and a strong finish.');
  });
  it('a fade is told kindly: nothing blames, nothing exclaims, nothing says why a body did it', () => {
    expect(blowup.race!.story!.kind).toBe('fade');
    const said = JSON.stringify(blowup.race);
    expect(said).not.toMatch(/!|—|overtrain|injur|mistake|fail|bad|blew|collapse|should have/i);
  });
});

describe(`Race result on Run Detail`, () => {
  it('the headline replaces the flat verdict, then Goal vs actual, How it unfolded, the goal pace rows, Recovery', async () => {
    const { toJSON } = await draw(half, true);
    expect(screen.getByTestId('verdict')).toHaveTextContent('Battersea Half done in 1:21:33, 3:27 under your 1:25 goal and a negative split.');
    const order = ids(toJSON()).filter((t) => ['verdict', 'stats-card', 'race-goal', 'race-story', 'race-rows', 'race-recovery', 'effect', 'coach-ask'].includes(t));
    // With the Coach on, its take and Ask the coach sit right under the headline (Dec 18).
    expect(order.slice(0, 7)).toEqual(['verdict', 'coach-ask', 'stats-card', 'race-goal', 'race-story', 'race-rows', 'race-recovery']);
  });

  it('Goal vs actual: time and average pace, and the difference in words with a check', async () => {
    await draw(half);
    const card = within(screen.getByTestId('race-goal'));
    expect(card.getByLabelText('Time: goal 1:25, actual 1:21:33')).toBeTruthy();
    expect(card.getByLabelText('Avg pace: goal 3:59 /km, actual 3:50 /km')).toBeTruthy();
    expect(screen.getByTestId('race-delta').props.accessibilityLabel).toBe('3:27 under goal · 10 s/km quicker');
  });

  it('How it unfolded is one line from the server; Recovery next few days is generic and promises nothing of the plan', async () => {
    await draw(half);
    expect(within(screen.getByTestId('race-story')).getByLabelText(half.race!.story!.text)).toBeTruthy();
    const rec = within(screen.getByTestId('race-recovery'));
    expect(rec.getByText('Recovery next few days')).toBeTruthy();
    expect(rec.getByText(half.race!.recovery.text)).toBeTruthy();
    expect(half.race!.recovery.text).not.toMatch(/plan|your next|we will|doctor|injur|medical/i);
  });

  it('the goal pace rows are closed, then open: each km with its target, its pace and a small ahead or behind', async () => {
    await draw(half);
    expect(screen.getAllByText('Show 22 rows').length).toBeGreaterThan(0);
    expect(screen.queryByTestId('race-rows-table')).toBeNull();
    await fireEvent.press(screen.getByTestId("race-rows-accordion-toggle"));
    const table = within(screen.getByTestId('race-rows-table'));
    expect(table.getByLabelText('1, target 3:59, 3:57, 2 s ahead')).toBeTruthy();
    expect(table.getByLabelText('0.3 km, target 3:59, 3:40, 19 s ahead')).toBeTruthy();
    expect(screen.getAllByText('Hide rows').length).toBeGreaterThan(0);
  });

  it('with no goal there is no Goal vs actual and no goal pace rows, and no placeholder for them', async () => {
    const { toJSON } = await draw(noGoal);
    expect(ids(toJSON())).not.toContain('race-goal');
    expect(ids(toJSON())).not.toContain('race-rows');
    expect(JSON.stringify(words(toJSON()))).not.toMatch(/goal|no goal|set a goal/i);
    expect(ids(toJSON())).toContain('race-story');
    expect(ids(toJSON())).toContain('race-recovery');
  });

  it('the button says Ask the coach, and asks the race question; any other run has the same words', async () => {
    const { onAsk } = await draw(half, true);
    const button = within(screen.getByTestId('coach-ask')).getByTestId('button-Ask the coach');
    await fireEvent.press(button);
    expect(onAsk).toHaveBeenCalledTimes(1);
    const other = await draw(CASES.sharpener_4x1km, true);
    expect(screen.getAllByTestId('button-Ask the coach').length).toBe(1);
    expect(other.toJSON()).toBeTruthy();
  });

  it('the question is the server\'s, else the app\'s words for the race', () => {
    expect(runQuestion({ ...half, coach: undefined })).toBe('How did my Battersea Half go? What should I take from it, and how should I recover?');
    expect(runQuestion({ ...half, coach: { text: 'The server\'s question', context: { activity_id: 7001 } } })).toBe('The server\'s question');
  });

  it('no NaN or undefined, every control named, touch targets, never red, for all three', async () => {
    for (const d of [half, noGoal, blowup]) {
      const { toJSON, unmount } = await draw(d, true);
      const said = JSON.stringify([words(toJSON()), a11yElements(toJSON())]);
      expect(said).not.toMatch(/NaN|undefined|null|0:00/);
      const els = a11yElements(toJSON());
      expect(unnamed(els)).toEqual([]);
      expect(sharedNames(els)).toEqual([]);
      expect(smallTargets(toJSON())).toEqual([]);
      expect(redMarks(toJSON(), 'dark')).toEqual([]);
      await unmount();
    }
  });
});

describe('race_result_viewed', () => {
  it('fires once per view with two yes/no answers: beat the goal and had one', async () => {
    const { sent, rerender } = await draw(half);
    expect(sent).toEqual([['race_result_viewed', { beat_goal: true, has_goal: true }]]);
    // A redraw of the same view is not another view.
    await rerender(<ThemeProvider><RunView res={response({ ...half })} coach={false} onAsk={() => {}} /></ThemeProvider>);
    expect(sent).toHaveLength(1);
  });
  it('no goal: beat_goal is false and has_goal is false', async () => {
    const { sent } = await draw(noGoal);
    expect(sent).toEqual([['race_result_viewed', { beat_goal: false, has_goal: false }]]);
  });
  it('a goal that was missed: has_goal true, beat_goal false', async () => {
    const missed = { ...half, race: { ...half.race!, beat_goal: false, goal: { ...half.race!.goal!, beat: false } } };
    const { sent } = await draw(missed);
    expect(sent).toEqual([['race_result_viewed', { beat_goal: false, has_goal: true }]]);
  });
  it('a run that was not a race fires nothing', async () => {
    const { sent } = await draw(CASES.sharpener_4x1km);
    expect(sent).toEqual([]);
  });
  it('carries no text: only booleans, whatever the card said', async () => {
    const { sent } = await draw(half);
    expect(Object.values(sent[0][1]).every((v) => typeof v === 'boolean')).toBe(true);
    expect(JSON.stringify(sent)).not.toMatch(/Battersea|1:21|3:50|1:25/);
  });
  it('the server sink sends the two booleans and drops everything else', () => {
    expect(serverPayload('race_result_viewed', { beat_goal: true, has_goal: true })).toEqual({ name: 'race_result_viewed', properties: { beat_goal: true, has_goal: true } });
    expect(serverPayload('race_result_viewed', { beat_goal: true, has_goal: false, name: 'Battersea Half', time: '1:21:33' }))
      .toEqual({ name: 'race_result_viewed', properties: { beat_goal: true, has_goal: false } });
    // Not a yes/no answer: nothing is sent, better a gap than a wrong count.
    expect(serverPayload('race_result_viewed', { beat_goal: 'yes', has_goal: true })).toBeNull();
    expect(serverPayload('race_result_viewed', { has_goal: true })).toBeNull();
  });
});
