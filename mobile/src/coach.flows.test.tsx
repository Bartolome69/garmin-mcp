// The Coach end to end (build prompt, sections 5.10 and 5.11, milestone 11), over the
// real routes, the real watch queue and a scripted Coach with the pilot's API shape:
//
//   1. Ask, watch the reply stream in, as words only (no source chips, no chart)
//   2. From a run: the question carries the run's tag, and the reply its rep numbers
//   3. A proposal goes through the shared diff and the watch confirm, and nothing before
//   4. "Not now" declines it on the server; nothing reaches the watch
//   5. No message limit: any number of questions a day; a server 429 is an ordinary failed send with Send again
//   6. Offline: the banner, sending off; a send that never left is marked, and Send again
//   7. A reply that fails part way keeps its words, says why, and Try again asks again
//   8. The phone's guard marks a reply that states a cause; it never rewrites it
//   9. The ⋯ menu: search, filter by run, clear with a confirm (memory stays)
//  10. Saved to memory from the chat, listed in What the coach knows
//  11. You: What the coach knows on, Training preferences off (one list, the server's); forget, add, clear
//  12. Turning the Coach off in You hides the tab and the Coach blocks; on again brings them back
//  13. Every number the Coach tab shows is one the server sent
import { describe, expect, it, jest } from '@jest/globals';
import { router, Stack } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';
import type { ReactNode } from 'react';

import TabsLayout from './app/(tabs)/_layout';
import CoachFilter from './app/(tabs)/coach/filter';
import CoachIndex from './app/(tabs)/coach/index';
import CoachLayout from './app/(tabs)/coach/_layout';
import CoachMenu from './app/(tabs)/coach/menu';
import CoachNewWeek from './app/(tabs)/coach/new-week';
import CoachWhy, { THANKS } from './app/(tabs)/coach/why';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import PlanBuilder from './app/(tabs)/plan/builder';
import PlanRun from './app/(tabs)/plan/run/[id]';
import PlanSession from './app/(tabs)/plan/session/[id]';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayIndex from './app/(tabs)/today/index';
import TodayReadiness from './app/(tabs)/today/readiness';
import YouLayout from './app/(tabs)/you/_layout';
import YouIndex from './app/(tabs)/you/index';
import YouMemory from './app/(tabs)/you/memory';
import YouMemoryClear from './app/(tabs)/you/memory-clear';
import YouMemoryEdit from './app/(tabs)/you/memory-edit';
import WatchConfirm from './app/watch/confirm';
import { setAnalyticsSink } from './analytics/analytics';
import { NotSignedIn } from './api/client';
import { numbersIn, numbersOfPayload } from './domain/replyGuard';
import type { CoachApi } from './features/coach/api';
import { STOPPED } from './features/coach/CoachProvider';
import { onPlanChanged } from './data/planChanged';
import { localToday } from './data/today';
import { coachWorkout, FakeCoach, readinessChoice, travelWords } from './features/coach/fake';
import { efforts } from './domain/paces';
import { received, stepLines } from './domain/workout';
import type { CoachEvent } from './features/coach/sse';
import { PERSONA_PLAN } from './testing/persona/plan';
import RUNS from './features/run/runs.fixture.json';
import { PERSONA_TODAY } from './testing/persona/today';
import type { ServerMessage } from './features/coach/model';
import { CoachApiContext } from './features/coach/source';
import PROPOSALS from './features/watch/proposals.fixture.json';
import type { Proposal } from './features/watch/model';
import { memoryStore } from './features/watch/store';
import { personaKnown } from './features/coach/memory';
import { FakeGarmin } from './features/watch/transport';
import { useWatch, WatchProvider, type WatchContext } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS, type Flags } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';
import { usePersonaWeek } from './testing/persona/mocks';
// The persona's frozen week (testing/persona/mocks.ts): the exact words these flows read.
jest.mock('./features/sample/today', () => require('./testing/persona/mocks').todayModule());
jest.mock('./features/sample/planVM', () => require('./testing/persona/mocks').planModule());
jest.mock('./features/sample/proposals', () => require('./testing/persona/mocks').proposalsModule());
usePersonaWeek();

const ON: Flags = { ...DEFAULT_FLAGS, coach_enabled: true };
let queue: WatchContext | null = null;
function Probe() { queue = useWatch(); return null; }

function app(coach: CoachApi, garmin = new FakeGarmin(), flags: Flags = ON) {
  const Root = ({ children }: { children?: ReactNode }) => (
    <ThemeProvider>
      <FlagsProvider initial={flags}>
        <WatchProvider transport={garmin} store={memoryStore()} auto={false} pollEveryMs={0}>
          <CoachApiContext.Provider value={coach}>
            <Probe />
            {children ?? <Stack screenOptions={{ headerShown: false }} />}
          </CoachApiContext.Provider>
        </WatchProvider>
      </FlagsProvider>
    </ThemeProvider>
  );
  return {
    _layout: () => <Root />,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout, '(tabs)/today/index': TodayIndex, '(tabs)/today/readiness': TodayReadiness,
    '(tabs)/plan/_layout': PlanLayout, '(tabs)/plan/index': PlanIndex, '(tabs)/plan/builder': PlanBuilder,
    '(tabs)/plan/run/[id]': PlanRun, '(tabs)/plan/session/[id]': PlanSession,
    '(tabs)/coach/_layout': CoachLayout, '(tabs)/coach/index': CoachIndex, '(tabs)/coach/menu': CoachMenu,
    '(tabs)/coach/filter': CoachFilter, '(tabs)/coach/why': CoachWhy,
    '(tabs)/coach/new-week': CoachNewWeek,
    '(tabs)/you/_layout': YouLayout, '(tabs)/you/index': YouIndex, '(tabs)/you/memory': YouMemory,
    '(tabs)/you/memory-edit': YouMemoryEdit, '(tabs)/you/memory-clear': YouMemoryClear,
    'watch/confirm': WatchConfirm,
  };
}

async function openCoach(coach: CoachApi, garmin?: FakeGarmin, flags?: Flags) {
  await renderRouter(app(coach, garmin, flags), { initialUrl: '/coach' });
  return screen.findByTestId('coach');
}

async function ask(text: string) {
  await fireEvent.changeText(screen.getByTestId('composer'), text);
  await fireEvent.press(screen.getByTestId('coach-send'));
}

type Node = { props?: Record<string, unknown>; children?: (Node | string)[] | null };
/** Every word on screen: text, and what screen readers are told. */
function words(tree: unknown): string[] {
  const out: string[] = [];
  const walk = (n: unknown) => {
    if (typeof n === 'string') { out.push(n); return; }
    if (!n || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(walk); return; }
    const node = n as Node;
    if (typeof node.props?.accessibilityLabel === 'string') out.push(node.props.accessibilityLabel);
    (node.children ?? []).forEach(walk);
  };
  walk(tree);
  return out;
}

const RUN = (RUNS as unknown as { cases: Record<string, unknown> }).cases['2026-11-25-intervals'];
const lastReply = () => screen.getAllByTestId(/^coach-reply-/).at(-1)!;
/** Now, in the server's seconds: a thread written today (the pilot sends no time; the v1 does). */
const nowS = () => Math.floor(Date.now() / 1000);

describe('1. Ask', () => {
  it('the reply streams in, then shows its words: no source chips, no chart', async () => {
    const fake = new FakeCoach({ hold: true });
    await openCoach(fake);
    expect(await screen.findByTestId('coach-empty')).toBeTruthy();
    expect(screen.queryByTestId('coach-remaining')).toBeNull();
    expect(screen.getByTestId('coach-send').props.accessibilityState).toEqual({ disabled: true });
    await ask('Should I still do the tempo?');
    expect(await screen.findByTestId('streaming')).toBeTruthy();
    // While it streams, Send is Stop (MIN_TOUCH, named), and the composer stays open.
    expect(screen.queryByTestId('coach-send')).toBeNull();
    expect(screen.getByTestId('coach-stop').props.accessibilityLabel).toBe('Stop');
    expect(screen.getByTestId('composer').props.editable).not.toBe(false);
    await act(async () => { fake.release(); });
    const reply = within(lastReply());
    expect(screen.queryByTestId('streaming')).toBeNull();
    // The reason first (what the data shows), the choice last; no "Your call." opener.
    expect(reply.getByText('HRV has been under your range of 54–66 ms for two nights: 52 and 49 ms. Sleep was 4:45, 2h under your usual. ' + readinessChoice())).toBeTruthy();
    expect(reply.queryByLabelText(/^HRV, last 7 nights/)).toBeNull();
    expect(reply.queryByLabelText(/^Sources:/)).toBeNull();
    expect(fake.sent).toEqual([{ text: 'Should I still do the tempo?', starter: false, context: null }]);
  });
  it('Stop ends a reply that is streaming: what was written stays, marked stopped, and Send is back', async () => {
    const fake = new FakeCoach({ hold: true });
    await openCoach(fake);
    await ask('Should I still do the tempo?');
    await screen.findByTestId('streaming');
    await fireEvent.press(screen.getByTestId('coach-stop'));
    expect(screen.queryByTestId('streaming')).toBeNull();
    expect(within(lastReply()).getByText(STOPPED)).toBeTruthy();
    await act(async () => { fake.release(); }); // the held reply arriving late changes nothing
    expect(within(lastReply()).getByText(STOPPED)).toBeTruthy();
    expect(within(lastReply()).queryByText(/Below your range of 54 to 66/)).toBeNull();
    expect(screen.getByTestId('coach-send')).toBeTruthy();
    expect(screen.queryByTestId('coach-stop')).toBeNull();
  });

  it('a prompt chip sends itself, marked as a starter; thumbs reach the server', async () => {
    const fake = new FakeCoach();
    await openCoach(fake);
    await fireEvent.press(await screen.findByTestId('chip-How’s my week?'));
    expect(within(lastReply()).getByText(/This week you’ve run 28 of 54 km planned/)).toBeTruthy();
    expect(fake.sent[0].starter).toBe(true);
    await fireEvent.press(within(lastReply()).getByTestId('thumb-up'));
    expect(fake.feedbacks).toEqual([[expect.any(String), 'up']]);
    expect(within(lastReply()).getByTestId('thumb-up').props.accessibilityState).toEqual({ selected: true });
  });
});

describe('2. From a run', () => {
  it('"Ask about this run" opens the Coach with the run’s tag; the question carries it', async () => {
    const fake = new FakeCoach();
    await renderRouter(app(fake), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await act(async () => { router.push({ pathname: '/plan/run/[id]', params: { id: '2026-11-25-intervals' } }); });
    await fireEvent.press(within(await screen.findByTestId('coach-ask')).getByTestId('button-Ask the coach'));
    await screen.findByTestId('coach');
    expect(screen.getByTestId('context-tag').props.accessibilityLabel).toBe('About · Wed 25 · Sharpener 4 × 1 km');
    // The run's question is started in the composer, for the runner to send or change.
    expect(screen.getByTestId('composer').props.value).toBe('How did my run on Wed 25 Nov (Sharpener 4 × 1 km) go against the plan?');
    await ask('Why did rep 6 feel harder?');
    expect(fake.sent[0].context).toEqual({ kind: 'run', id: '2026-11-25-intervals', label: 'About · Wed 25 · Sharpener 4 × 1 km' });
    expect(screen.getAllByTestId('context-tag')).toHaveLength(1); // on the question now, gone from the composer
    expect(within(lastReply()).getByText('Rep pace averaged 4:01. Your peak heart rate on rep 6 was 172, 4 bpm above rep 5.')).toBeTruthy();
    expect(screen.queryByTestId('context-remove')).toBeNull();
  });
  it('an easy run and a session with no note still open the Coach with their tag', async () => {
    const fake = new FakeCoach();
    await renderRouter(app(fake), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await act(async () => { router.push({ pathname: '/plan/run/[id]', params: { id: '2026-11-24-easy' } }); });
    await screen.findByTestId('run');
    await fireEvent.press(within(screen.getByTestId('coach-ask')).getByTestId('button-Ask the coach'));
    expect((await screen.findByTestId('context-tag')).props.accessibilityLabel).toMatch(/^About · Tue 24 · /);
    await act(async () => { router.push({ pathname: '/plan/session/[id]', params: { id: '2026-11-29-long' } }); });
    await screen.findByTestId('coach-ask');
    expect(screen.queryByTestId('coach-note')).toBeNull();
    await fireEvent.press(within(screen.getByTestId('coach-ask')).getByTestId('button-Ask the coach'));
    expect((await screen.findByTestId('context-tag')).props.accessibilityLabel).toMatch(/^About · .*Sun 29.*Long/i);
    await ask('Can I do this one slower?');
    expect(fake.sent[0].context).toMatchObject({ kind: 'session', id: '2026-11-29-long' });
  });
  it('a tag can be removed before sending', async () => {
    const fake = new FakeCoach();
    await renderRouter(app(fake), { initialUrl: '/coach?about=readiness&label=Back%20off' });
    expect((await screen.findByTestId('context-tag')).props.accessibilityLabel).toBe('From Today · Back off');
    await fireEvent.press(screen.getByTestId('context-remove'));
    await ask('Hello');
    expect(fake.sent[0].context).toBeNull();
  });
});

describe('3. A proposal', () => {
  it('goes through the shared diff and the watch confirm; nothing reaches the watch before Confirm', async () => {
    const fake = new FakeCoach();
    const garmin = new FakeGarmin([], 'ok', 1);
    await openCoach(fake, garmin);
    await ask('Make it easier then');
    const card = within(await screen.findByTestId(/^proposal-\d+$/));
    expect(card.getByLabelText('FRI 27: 3 × 2 km at threshold, becomes Easy 6 km')).toBeTruthy();
    await fireEvent.press(card.getByTestId('button-Review 1 watch change'));
    expect(await screen.findByTestId('diff')).toBeTruthy();
    expect(garmin.sent).toHaveLength(0);
    await fireEvent.press(screen.getByTestId('button-Review watch changes'));
    expect(await screen.findByTestId('confirm-sheet')).toBeTruthy();
    expect(screen.getByLabelText('Replace, Fri 27, 3 × 2 km at threshold, with Easy 6 km')).toBeTruthy();
    expect(garmin.sent).toHaveLength(0);
    await fireEvent.press(screen.getByTestId('button-Confirm and send 1 change'));
    await act(async () => { await queue!.pump(); });
    expect(garmin.sent).toHaveLength(1);
    const sent = within(await screen.findByTestId(/^proposal-sent-/));
    expect(sent.getByTestId(/^watch-(changed_pending_sync|on_watch)$/)).toBeTruthy();
    // The pilot's Confirm (which writes to Garmin itself) is never called.
    expect(fake.decisions).toEqual([]);
  });
  it('a move the server describes is reviewed, confirmed and sent from the chat, then the card is settled on the server', async () => {
    const s = { id: 'g501', type: 'long', typeLabel: 'Long', title: 'Long 18 km easy', sub: 'Long · 18 km', distanceKm: 18 } as const;
    const before = { ...s, date: '2026-11-29' }, after = { ...s, date: '2026-11-28' };
    const proposal: Proposal = { load: null, disclaimer: null, id: 'swap:coach-ab12', source: 'swap', kicker: 'From the coach', title: '1 session changes',
      subtitle: '1 moved.', rule: 'Checked: no hard running too close together.',
      days: [{ date: after.date, label: 'SAT 28', before: null, after, changed: true }, { date: before.date, label: 'SUN 29', before, after: null, changed: true }],
      ops: [{ kind: 'remove', sessionId: s.id, date: before.date, dayLabel: 'Sun 29', what: s.title, withWhat: null, before, after: null },
        { kind: 'add', sessionId: s.id, date: after.date, dayLabel: 'Sat 28', what: s.title, withWhat: null, before: null, after }] };
    const fake = new FakeCoach({ messages: [
      { id: 1, role: 'user', text: 'Move my long run', status: 'sent', at: nowS() },
      { id: 2, role: 'action', text: 'Move “Long 18 km easy” from Sun 29 Nov to Sat 28 Nov.', status: 'pending', tool: 'move_session', at: nowS(), proposal },
    ] });
    const garmin = new FakeGarmin();
    await openCoach(fake, garmin);
    const card = within(await screen.findByTestId('proposal-2'));
    await fireEvent.press(card.getByTestId('button-Review 2 watch changes'));
    await fireEvent.press(await screen.findByTestId('button-Review watch changes'));
    expect(garmin.sent).toHaveLength(0);
    await fireEvent.press(await screen.findByTestId('button-Confirm and send 2 changes'));
    await act(async () => { await queue!.pump(); });
    await act(async () => { await queue!.pump(); });
    expect(garmin.sent.map((o) => [o.kind, o.date])).toEqual([['remove', '2026-11-29'], ['add', '2026-11-28']]);
    await waitFor(() => expect(fake.decisions).toEqual([['2', 'applied']]));
  });
  it('the card’s Review is the screen’s one brand fill; a proposal the server can’t describe is finished in Plan', async () => {
    const fake = new FakeCoach({ messages: [
      { id: 1, role: 'user', text: 'Move my long run', status: 'sent', at: nowS() },
      { id: 2, role: 'action', text: 'Move “Long 18 km easy” from Sun 29 Nov to Sat 28 Nov. The watch follows.', status: 'pending', tool: 'move_session', at: nowS() },
    ] });
    await openCoach(fake);
    const card = within(await screen.findByTestId('proposal-2'));
    expect(card.getByTestId('proposal-hint-2')).toHaveTextContent('In Plan, open the session above and use Move, Swap or Skip. It goes through the same review there.');
    await fireEvent.press(card.getByTestId('button-Do it in Plan'));
    expect(await screen.findByTestId('week-title')).toBeTruthy();
  });
  it('a new workout the server can’t describe opens the workout editor in Plan', async () => {
    await openCoach(new FakeCoach({ messages: [
      { id: 1, role: 'user', text: 'Add strides on Saturday', status: 'sent', at: nowS() },
      { id: 2, role: 'action', text: 'Create “Easy 6 km + strides” on Sat 28 Nov.', status: 'pending', tool: 'create_workout', at: nowS() },
    ] }));
    const card = within(await screen.findByTestId('proposal-2'));
    expect(card.getByTestId('proposal-hint-2')).toHaveTextContent(/^Open the workout editor in Plan/);
    await fireEvent.press(card.getByTestId('button-Open the workout editor'));
    expect(await screen.findByTestId('builder')).toBeTruthy();
    expect(screen.getByTestId('type-intervals')).toBeTruthy();         // the editor's types: nothing was read from the card's words
  });
});

describe('3b. A workout the Coach made', () => {
  it('asks the Coach, reviews its steps in the editor, sends them through the confirm sheet, and the Coach is told it was sent', async () => {
    // The Coach builds with the runner's paces, as the server does (the persona's 10K of 43:30).
    const mine = efforts(10, 2610);
    const fake = new FakeCoach({ efforts: mine });
    const garmin = new FakeGarmin();
    await openCoach(fake, garmin);
    await ask('Make me a workout: threshold, 3 times 2 km');
    const card = within(await screen.findByTestId(/^proposal-\d+$/));
    // Nothing is sent before the runner has seen the steps.
    expect(garmin.sent).toHaveLength(0);
    await fireEvent.press(card.getByTestId('button-Review the workout'));
    expect(await screen.findByTestId('builder')).toBeTruthy();
    // It is held by the editor: the chips say what the Coach built, and the title is its structure.
    expect(within(screen.getByTestId('builder')).getByText('3 × 2 km at threshold')).toBeTruthy();
    expect(screen.getByTestId('chip-reps')).toHaveTextContent('3 ×');
    expect(screen.getByTestId('chip-rep.length')).toHaveTextContent('2 km');
    await fireEvent.press(screen.getByTestId('button-Save and send'));
    const sheet = await screen.findByTestId('confirm-sheet');
    const listed = within(screen.getByTestId('confirm-steps')).getAllByText(/./).map((n) => n.props.children as string);
    expect(listed).toEqual(stepLines(coachWorkout(mine)).map((l) => l.text));
    expect(listed[0]).toBe('Warm-up · 10 min · 5:27–6:10 /km');
    await fireEvent.press(within(sheet).getByTestId('button-Confirm and send'));
    await act(async () => { await queue!.pump(); });
    // What Garmin got is the workout the sheet listed.
    expect(garmin.sent).toHaveLength(1);
    expect(garmin.sent[0].workout).toEqual(coachWorkout(mine));
    // The Coach's card is settled and the server is told it was applied, not confirmed.
    await act(async () => { await queue!.pump(); });
    expect(fake.decisions).toEqual([[expect.any(String), 'applied']]);
  });

  it('a workout the Coach made that the editor can’t hold is listed as it is, and sent unchanged', async () => {
    const pyramid = received({ schema: 'daash.workout.v1', name: 'Fartlek 6 × 2 min', sport: 'running', steps: [
      { type: 'warmup', duration_seconds: 600, pace: ['5:39', '6:23'] },
      { type: 'repeat', times: 6, steps: [{ type: 'interval', duration_seconds: 120, open: true, note: 'Hard' }, { type: 'recovery', duration_seconds: 60 }] },
      { type: 'cooldown', duration_seconds: 600, pace: ['5:39', '6:23'] }] });
    const garmin = new FakeGarmin();
    await openCoach(new FakeCoach({ messages: [
      { id: 1, role: 'user', text: 'A fartlek please', status: 'sent', at: nowS() },
      { id: 2, role: 'action', text: 'Add Fartlek 6 × 2 min.', status: 'pending', tool: 'create_workout', at: nowS(), workout: pyramid, date: '2026-12-02' },
    ] }), garmin);
    await fireEvent.press(within(await screen.findByTestId('proposal-2')).getByTestId('button-Review the workout'));
    expect(await screen.findByTestId('review-steps')).toBeTruthy();
    expect(screen.getByTestId('step-line-2')).toHaveTextContent('Run · 2 min · by feel · Hard');
    await fireEvent.press(screen.getByTestId('button-Save and send'));
    await fireEvent.press(within(await screen.findByTestId('confirm-sheet')).getByTestId('button-Confirm and send'));
    await act(async () => { await queue!.pump(); });
    expect(garmin.sent[0].workout).toEqual(pyramid);
    expect(garmin.sent[0].date).toBe('2026-12-02');
  });
});

describe('4. Not now', () => {
  it('declines on the server and changes nothing', async () => {
    const fake = new FakeCoach();
    const garmin = new FakeGarmin();
    await openCoach(fake, garmin);
    await ask('Make it easier');
    const card = await screen.findByTestId(/^proposal-\d+$/);
    await fireEvent.press(within(card).getByTestId('button-Not now'));
    expect(within(card).getByTestId(/^proposal-status-/)).toHaveTextContent('Not now · nothing changed');
    expect(fake.decisions).toEqual([[expect.any(String), 'decline']]);
    expect(garmin.sent).toHaveLength(0);
  });
});

const today10 = (): ServerMessage[] => Array.from({ length: 10 }, (_, i) => ({ id: i + 1, role: 'user', text: `Question ${i + 1}`, status: 'sent', at: nowS() }));

describe('5. No message limit', () => {
  it('ten questions already today: no banner, no count, chips and the composer stay on', async () => {
    await openCoach(new FakeCoach({ messages: today10() }));
    await screen.findByTestId('coach-thread');
    expect(screen.queryByTestId('coach-limit')).toBeNull();
    expect(screen.queryByTestId('coach-remaining')).toBeNull();
    expect(screen.getByTestId('composer').props.editable).not.toBe(false);
    expect(screen.queryByText(/Plus|free messages|left today/)).toBeNull();
  });
  it('an eleventh question is sent like the first', async () => {
    const fake = new FakeCoach({ messages: today10() });
    await openCoach(fake);
    await ask('One more');
    expect(await screen.findByText('One more')).toBeTruthy();
    expect(fake.sent).toHaveLength(1);
  });
  it('a question that never left is marked Not sent with Send again, and nothing about a limit', async () => {
    const fake = new FakeCoach({ failures: ['offline'] });
    await openCoach(fake);
    await ask('One more');
    expect(await screen.findByTestId(/^not-sent-/)).toBeTruthy();
    expect(screen.queryByTestId('coach-limit')).toBeNull();
    expect(screen.queryByText(/limit|Plus/i)).toBeNull();
  });
  it('a web thread with no times (the pilot’s) sits under Earlier, all of it', async () => {
    const web: ServerMessage[] = Array.from({ length: 12 }, (_, i) => [
      { id: 2 * i + 1, role: 'user', text: `Web question ${i + 1}`, status: 'sent' },
      { id: 2 * i + 2, role: 'assistant', text: `Web answer ${i + 1}`, status: 'done' },
    ]).flat();
    await openCoach(new FakeCoach({ messages: web }));
    expect(await screen.findByTestId('question-1')).toBeTruthy();
    expect(screen.getByTestId('coach-day')).toHaveTextContent('Earlier');
    expect(screen.queryByTestId('coach-remaining')).toBeNull();
  });
});

describe('5b. Today’s messages', () => {
  const day = (left: number) => ({ cap: 3, used: 3 - left, left, free: true });
  it('counts down as they’re sent, then says when they are back, with nothing for sale', async () => {
    const fake = new FakeCoach({ allowance: day(2), followups: true });
    await openCoach(fake);
    expect(await screen.findByTestId('coach-left')).toHaveTextContent('2 of 3 free Coach messages left today');
    await ask('Am I recovered?');
    expect(screen.getByTestId('coach-left')).toHaveTextContent('1 of 3 free Coach messages left today');
    expect(screen.queryByTestId('coach-out')).toBeNull();
    await ask('And tomorrow?');
    // Straight after the third reply, before another is tried; the chips under it, each a message, go.
    expect(await screen.findByTestId('coach-out')).toHaveTextContent('You’ve used today’s 3 free Coach messages. They reset tomorrow.Your chat stays here, and Daash in ChatGPT and Claude stays free.');
    expect(screen.queryByTestId('coach-left')).toBeNull();
    expect(screen.queryByTestId('coach-followups')).toBeNull();
    expect(words(screen.toJSON()).join(' ')).not.toMatch(/\bPro\b|upgrade|subscri|£/i);
    await ask('One more');
    expect(screen.getByTestId('composer').props.value).toBe('One more');
    expect(screen.queryByTestId(/^not-sent-/)).toBeNull();
    expect(screen.queryByText('One more')).toBeNull();
    // A new day: the message goes, and the count is the server's again.
    fake.allowance = day(3);
    await fireEvent.press(screen.getByTestId('coach-send'));
    await waitFor(() => expect(screen.getByTestId('coach-left')).toHaveTextContent('2 of 3 free Coach messages left today'));
    expect(screen.queryByTestId('coach-out')).toBeNull();
  });
  it('an account that isn’t counted sees nothing of it', async () => {
    await openCoach(new FakeCoach());
    await ask('Am I recovered?');
    expect(screen.queryByTestId('coach-left')).toBeNull();
    expect(screen.queryByTestId('coach-out')).toBeNull();
  });
});

describe('6. Offline', () => {
  it('the thread can’t load: the banner, and sending is off until it’s back', async () => {
    const fake = new FakeCoach({ offlineThread: true });
    await openCoach(fake);
    expect(await screen.findByTestId('coach-offline')).toBeTruthy();
    await fireEvent.changeText(screen.getByTestId('composer'), 'Hello');
    expect(screen.getByTestId('coach-send').props.accessibilityState).toEqual({ disabled: true });
    fake.offlineThread = false;
    await fireEvent.press(within(screen.getByTestId('coach-offline')).getByTestId('button-Try again'));
    expect(screen.queryByTestId('coach-offline')).toBeNull();
    expect(screen.getByTestId('coach-send').props.accessibilityState).toEqual({ disabled: false });
  });
  it('a send that never left is marked "Not sent", never retried by itself; Send again once back', async () => {
    const fake = new FakeCoach({ failures: ['offline'] });
    await openCoach(fake);
    await ask('Am I recovered?');
    expect(await screen.findByTestId(/^not-sent-/)).toHaveTextContent('Not sent. No connection.');
    expect(fake.sent).toHaveLength(1);
    await fireEvent.press(within(screen.getByTestId('coach-offline')).getByTestId('button-Try again'));
    await fireEvent.press(screen.getByTestId('button-Send again'));
    expect(fake.sent).toHaveLength(2);
    expect(screen.queryByTestId(/^not-sent-/)).toBeNull();
    expect(within(lastReply()).getByText(/This week you’ve run 28 of 54 km planned/)).toBeTruthy();
  });
});

describe('7. A reply that fails part way', () => {
  it('keeps its words, says why, and Try again asks again', async () => {
    const fake = new FakeCoach({ failures: ['error'] });
    await openCoach(fake);
    await ask('How’s my week?');
    const reply = within(lastReply());
    expect(reply.getByTestId(/^reply-error-/)).toHaveTextContent('The coach isn’t answering right now. Try again in a minute.');
    // The words so far: the first sentence, where in the plan this is (the plan model's words).
    expect(reply.getByText('Week 4 of 25, Base.')).toBeTruthy();
    await fireEvent.press(reply.getByTestId('button-Try again'));
    expect(fake.sent.map((s) => s.text)).toEqual(['How’s my week?', 'How’s my week?']);
    expect(within(lastReply()).queryByTestId(/^reply-error-/)).toBeNull();
  });
  it('the connection drops after the server stored the question: the question was sent, the words so far stay', async () => {
    const fake = new FakeCoach({ failures: ['drop'] });
    await openCoach(fake);
    await ask('How’s my week?');
    const reply = within(lastReply());
    expect(reply.getByTestId(/^reply-error-/)).toHaveTextContent('The connection dropped before the reply finished. Try again.');
    expect(reply.getByText(/^Week 4 of 25, Base\. This week you’ve run/)).toBeTruthy();
    expect(screen.queryByTestId(/^not-sent-/)).toBeNull();
    expect(screen.queryByTestId('button-Send again')).toBeNull();
    expect(fake.sent).toHaveLength(1);
  });
});

describe('3b. A quick reschedule', () => {
  it('is made as the reply comes, without the watch confirm, and Undo puts it back; a refused Undo stays offered', async () => {
    const fake = new FakeCoach();
    const changed = jest.fn();
    const off = onPlanChanged(changed);
    await openCoach(fake);
    await ask('Swap Tuesday and Thursday');
    const undo = await screen.findByTestId(/^made-undo-/);
    expect(screen.getByTestId(/^made-text-/)).toHaveTextContent(/Moved “Tempo” from Tuesday to Thursday/);
    expect(screen.queryByTestId('button-Review the change')).toBeNull();
    expect(changed).toHaveBeenCalledTimes(1);
    fake.undoFails = true;
    await fireEvent.press(undo);
    await waitFor(() => expect(fake.decisions).toHaveLength(1));
    expect(await screen.findByTestId(/^made-undo-/)).toBeTruthy();
    expect(changed).toHaveBeenCalledTimes(1);
    fake.undoFails = false;
    await fireEvent.press(screen.getByTestId(/^made-undo-/));
    await waitFor(() => expect(screen.getByTestId(/^made-status-/)).toHaveTextContent('Undone'));
    expect(fake.decisions.map((d) => d[1])).toEqual(['undo', 'undo']);
    expect(screen.queryByTestId(/^made-undo-/)).toBeNull();
    expect(changed).toHaveBeenCalledTimes(2);
    off();
  });
});

describe('7b. Signed out', () => {
  it('a send that finds the sign-in gone says so with Sign in; no Send again, sending off', async () => {
    const fake = new FakeCoach({ messages: [
      { id: 1, role: 'user', text: 'How’s my week?', status: 'sent', at: nowS() },
      { id: 2, role: 'assistant', text: 'This week you’ve run 28 of 54 km planned.', status: 'done', at: nowS() },
    ] });
    const api: CoachApi = { thread: () => fake.thread(), decide: (i, d) => fake.decide(i, d), feedback: (i, v) => fake.feedback(i, v),
      send: async () => { throw new NotSignedIn(); } };
    await openCoach(api);
    await screen.findByTestId('question-1');
    await ask('And the tempo?');
    expect(await screen.findByTestId('failure-banner')).toHaveTextContent(/You’re signed out/);
    expect(screen.getByTestId('question-1')).toBeTruthy();
    expect(screen.getByTestId(/^not-sent-/)).toBeTruthy();
    expect(screen.queryByTestId('button-Send again')).toBeNull();
    await fireEvent.changeText(screen.getByTestId('composer'), 'Hello');
    expect(screen.getByTestId('coach-send').props.accessibilityState).toEqual({ disabled: true });
  });
});

describe('8. The guard', () => {
  it('a reply stating a cause is marked as an observation, its words unchanged; a medical claim gets the medical line', async () => {
    await openCoach(new FakeCoach({ messages: [
      { id: 1, role: 'user', text: 'Why was rep 6 slow?', status: 'sent', at: nowS() },
      { id: 2, role: 'assistant', text: 'Rep 6 was slower, in line with your short sleep.', status: 'done', at: nowS() },
      { id: 3, role: 'user', text: 'My achilles hurts', status: 'sent', at: nowS() },
      { id: 4, role: 'assistant', text: 'It sounds like tendinitis. Ice it after runs.', status: 'done', at: nowS() },
      { id: 5, role: 'user', text: 'And the tempo?', status: 'sent', at: nowS() },
      { id: 6, role: 'assistant', text: 'Rep 6 peaked at 172 bpm, 4 above rep 5.', status: 'done', at: nowS() },
    ] }));
    expect(await screen.findByText('Rep 6 was slower, in line with your short sleep.')).toBeTruthy();
    expect(screen.getByTestId('flag-2').props.accessibilityLabel).toBe('Read this as an observation. Daash can’t tell what caused it, or what will happen.');
    expect(screen.getByTestId('flag-4').props.accessibilityLabel).toBe("Daash doesn't give medical advice. If you're unwell or hurt, check with a doctor or physio.");
    expect(screen.queryByTestId('flag-6')).toBeNull();
  });
});

describe('9. The ⋯ menu', () => {
  const thread: ServerMessage[] = [
    { id: 1, role: 'user', text: 'Why did rep 6 feel harder?', status: 'sent', at: nowS(), context: { kind: 'run', id: 'r1', label: 'About · Wed 25 · 6 × 800 m' } },
    { id: 2, role: 'assistant', text: 'Rep 6 peaked at 172 bpm.', status: 'done', at: nowS() },
    { id: 3, role: 'user', text: 'Should I still do the tempo?', status: 'sent', at: nowS() },
    { id: 4, role: 'assistant', text: 'HRV is below your range.', status: 'done', at: nowS() },
  ];
  it('search finds words; filter keeps one run’s questions; clear asks first, and memory stays', async () => {
    const fake = new FakeCoach({ messages: thread, known: personaKnown() });
    await openCoach(fake);
    await fireEvent.press(await screen.findByTestId('coach-more'));
    expect(await screen.findByTestId('coach-menu')).toHaveTextContent(/5 things the coach keeps in mind/);
    await fireEvent.press(screen.getByTestId('menu-search'));
    await fireEvent.changeText(await screen.findByTestId('coach-search-input'), 'tempo');
    expect(screen.getByTestId('question-3')).toBeTruthy();
    expect(screen.queryByTestId('question-1')).toBeNull();
    await fireEvent.press(screen.getByTestId('button-Done'));

    await fireEvent.press(screen.getByTestId('coach-more'));
    await fireEvent.press(await screen.findByTestId('menu-filter'));
    await fireEvent.press(await screen.findByTestId('filter-r1'));
    expect(await screen.findByTestId('coach-filter')).toHaveTextContent('About · Wed 25 · 6 × 800 m');
    expect(screen.getByTestId('question-1')).toBeTruthy();
    expect(screen.queryByTestId('question-3')).toBeNull();
    await fireEvent.press(screen.getByTestId('button-Show all'));

    // One running conversation (Dec 26): the menu doesn't offer to clear it.
    await fireEvent.press(screen.getByTestId('coach-more'));
    expect(within(await screen.findByTestId('coach-menu')).queryByText(/clear/i)).toBeNull();
    await fireEvent.press(within(screen.getByTestId('coach-menu')).getByTestId('button-Close'));
    await act(async () => { router.push('/you/memory'); });
    expect(within(await screen.findByTestId('memory-list')).getByText('No runs on Fridays')).toBeTruthy();
    expect(fake.known).toHaveLength(5);
  });
});

describe('10. Saved to memory from the chat', () => {
  it('the thread says so, the server keeps it, and Edit opens What the coach knows', async () => {
    const fake = new FakeCoach();
    await openCoach(fake);
    // The three days from tomorrow on the device's own calendar, not a date written for a design.
    const trip = `Travelling ${travelWords(localToday())}`;
    await ask('I’m travelling for a few days');
    expect(await screen.findByText(`Saved to memory: ${trip}`)).toBeTruthy();
    await waitFor(() => expect(fake.known.map((l) => [l.text, l.kind])).toEqual([[trip, 'travel']]));
    await fireEvent.press(screen.getByLabelText(`Edit memory: ${trip}`));
    expect(await screen.findByLabelText(`Travel: ${trip}`)).toBeTruthy();
  });
});

describe('11. You: one list, the server’s', () => {
  it('Coach on: one row, What the coach knows, by kind, and the plan’s facts; forget, add, clear', async () => {
    const fake = new FakeCoach({ known: personaKnown() });
    await renderRouter(app(fake), { initialUrl: '/you' });
    expect(await screen.findByTestId('row-memory')).toHaveTextContent(/What the coach knows/);
    expect(screen.queryByText(/Coach memory/)).toBeNull();
    await fireEvent.press(screen.getByTestId('row-memory'));
    const list = within(await screen.findByTestId('memory-list'));
    expect(list.getByLabelText('Injuries you mentioned: Left achilles · 12 Nov')).toBeTruthy();
    expect(await screen.findByLabelText(/^Goal: London Marathon, /)).toBeTruthy();
    // Edit (Dec 22): the sheet opens with the line's words and kind, and saves over it.
    await fireEvent.press(screen.getByLabelText('Edit Injuries you mentioned: Left achilles · 12 Nov'));
    expect((await screen.findByTestId('memory-text')).props.value).toBe('Left achilles · 12 Nov');
    expect(screen.getByTestId('kind-injury').props.accessibilityState).toEqual({ checked: true });
    await fireEvent.changeText(screen.getByTestId('memory-text'), 'Right knee, on and off');
    await fireEvent.press(screen.getByTestId('button-Save'));
    expect(await screen.findByLabelText('Injuries you mentioned: Right knee, on and off')).toBeTruthy();
    expect(screen.queryByLabelText('Injuries you mentioned: Left achilles · 12 Nov')).toBeNull();
    expect(fake.known).toHaveLength(5);
    await fireEvent.press(screen.getByLabelText('Forget Travel: Works away one week a month'));
    await waitFor(() => expect(screen.queryByLabelText(/^Travel:/)).toBeNull());
    expect(fake.known.some((l) => l.kind === 'travel')).toBe(false);
    await fireEvent.press(screen.getByTestId('button-Add something to remember'));
    await fireEvent.press(await screen.findByTestId('kind-travel'));
    await fireEvent.changeText(screen.getByTestId('memory-text'), '1 to 3 Dec · treadmill only');
    await fireEvent.press(screen.getByTestId('button-Save'));
    expect(await screen.findByLabelText('Travel: 1 to 3 Dec · treadmill only')).toBeTruthy();
    expect(fake.added).toEqual([['1 to 3 Dec · treadmill only', 'travel', false]]);
    // The same words again: the sheet stays open with the server's reason.
    await fireEvent.press(screen.getByTestId('button-Add something to remember'));
    await fireEvent.changeText(await screen.findByTestId('memory-text'), '1 to 3 dec · treadmill only');
    await fireEvent.press(screen.getByTestId('button-Save'));
    expect(await screen.findByTestId('memory-problem')).toHaveTextContent('That line is already kept.');
    await fireEvent.press(screen.getByTestId('button-Cancel'));
    await fireEvent.press(await screen.findByTestId('memory-clear'));
    await fireEvent.press(await screen.findByTestId('button-Clear memory'));
    expect(await screen.findByTestId('memory-empty')).toBeTruthy();
    expect(fake.known).toEqual([]);
    // An example opens the sheet with its words; nothing is kept until Save.
    await fireEvent.press(screen.getByText('I can’t run on Fridays'));
    expect((await screen.findByTestId('memory-text')).props.value).toBe('I can’t run on Fridays');
    expect(fake.known).toEqual([]);
    await fireEvent.press(screen.getByTestId('button-Save'));
    expect(await screen.findByLabelText('Day limits: I can’t run on Fridays')).toBeTruthy();
  });
  it('Coach off: the same lines as Training preferences; niggles, no tone, no Clear memory, no Coach anywhere', async () => {
    await renderRouter(app(new FakeCoach({ known: personaKnown() }), undefined, DEFAULT_FLAGS), { initialUrl: '/you' });
    expect(await screen.findByTestId('row-memory')).toHaveTextContent(/Training preferences/);
    expect(screen.queryByTestId('coach-switch-row')).toBeNull();
    await fireEvent.press(screen.getByTestId('row-memory'));
    const view = await screen.findByTestId('memory');
    expect(await within(view).findByLabelText('Niggles to plan around: Left achilles · 12 Nov')).toBeTruthy();
    expect(within(view).queryByLabelText(/^Tone:/)).toBeNull();
    expect(screen.queryByTestId('memory-clear')).toBeNull();
    expect(words(screen.toJSON()).join(' ')).not.toMatch(/Coach/);
  });
  it('Coach off and the server unreachable: the failure, not an empty list', async () => {
    await renderRouter(app(new FakeCoach({ memoryOffline: true }), undefined, DEFAULT_FLAGS), { initialUrl: '/you/memory' });
    expect(await screen.findByTestId('memory-failed')).toHaveTextContent(/Couldn’t load this just now/);
    expect(screen.queryByTestId('memory-empty')).toBeNull();
  });
});

describe('12. The Coach switch in You', () => {
  it('off hides the tab and every Coach block; on brings them back', async () => {
    // Today's Coach line is in its readiness sheet.
    await renderRouter(app(new FakeCoach()), { initialUrl: '/today/readiness?signal=sleep' });
    expect(await screen.findByTestId('coach-line')).toBeTruthy();
    await act(async () => { router.push('/you'); });
    await fireEvent.press(await screen.findByTestId('coach-switch-row'));
    expect(await screen.findByTestId('row-memory')).toHaveTextContent(/Training preferences/);
    await act(async () => { router.push('/today/readiness?signal=sleep'); });
    await screen.findByTestId('readiness-sheet');
    expect(screen.queryByTestId('coach-line')).toBeNull();
    await act(async () => { router.push('/coach'); });
    expect(screen.queryByTestId('coach')).toBeNull();
    await act(async () => { router.push('/you'); });
    // The switch drawn in the row only shows the state: it takes no touches, so the row is the one control.
    const drawn = screen.getByTestId('coach-switch', { includeHiddenElements: true });
    expect(drawn.props.value ?? drawn.props.on).toBe(false);
    await fireEvent.press(screen.getByTestId('coach-switch-row'));
    await act(async () => { router.push('/coach'); });
    expect(await screen.findByTestId('coach')).toBeTruthy();
  });
});

describe('13. The Coach tab shows only the server’s numbers', () => {
  /** Numbers drawn inside replies, proposal cards and memory notes: text and what screen readers are told. */
  const coachNumbers = (tree: unknown): string[] => {
    const shown: string[] = [];
    const walk = (n: unknown, on: boolean) => {
      if (typeof n === 'string') { if (on) shown.push(...numbersIn(n)); return; }
      if (!n || typeof n !== 'object') return;
      if (Array.isArray(n)) { n.forEach((c) => walk(c, on)); return; }
      const node = n as Node;
      const id = typeof node.props?.testID === 'string' ? node.props.testID : '';
      const here = on || /^(coach-reply-|proposal-|memory-note-)/.test(id);
      if (here && typeof node.props?.accessibilityLabel === 'string') shown.push(...numbersIn(node.props.accessibilityLabel));
      (node.children ?? []).forEach((c) => walk(c, here));
    };
    walk(tree, false);
    return shown;
  };
  /**
   * What the numbers may come from: the data the Coach read (the persona's Today, Wednesday's
   * run, the plan and its proposals), the structured parts of what the server sent (tags,
   * proposals), and the runner's own questions. Never the reply's words: a number the
   * model wrote must be in the data, not merely in its own reply.
   */
  const dataNumbers = (fake: FakeCoach, events: CoachEvent[]) => numbersOfPayload([
    PERSONA_TODAY, RUN, PERSONA_PLAN, PROPOSALS,
    fake.sent.map((b) => [b.text, b.context]),
    events.map((e) => (e.type === 'pending' ? [e.proposal, e.request] : null)),
    fake.messages.filter((m) => m.role === 'user').map((m) => m.text),
    fake.messages.map((m) => [m.context, m.proposal, m.request]),
  ]);
  const recording = (fake: FakeCoach, events: CoachEvent[]): CoachApi => ({
    thread: () => fake.thread(), decide: (i, d) => fake.decide(i, d), feedback: (i, v) => fake.feedback(i, v),
    send: (b, on) => fake.send(b, (e) => { events.push(e); on(e); }),
  });

  it('every number in a reply, proposal card or memory note is in the data or what the server sent as data', async () => {
    const fake = new FakeCoach();
    const events: CoachEvent[] = [];
    await openCoach(recording(fake, events));
    for (const q of ['Should I still do the tempo?', 'Why was rep 6 hard on Wednesday?', 'Make it easier', 'I’m travelling for a few days', 'How’s my week?']) await ask(q);
    await screen.findByTestId(/^proposal-days-/);
    const shown = coachNumbers(screen.toJSON());
    expect(shown.length).toBeGreaterThan(20);
    const payload = dataNumbers(fake, events);
    expect([...new Set(shown.filter((n) => !payload.has(n)))]).toEqual([]);
  });
  it('a reply with a number that isn’t in the data fails the check', async () => {
    const fake = new FakeCoach({ messages: [
      { id: 1, role: 'user', text: 'How was my sleep?', status: 'sent', at: nowS() },
      { id: 2, role: 'assistant', text: 'Your resting heart rate was 47, and HRV 91 ms.', status: 'done', at: nowS() },
    ] });
    await openCoach(fake);
    await screen.findByTestId('coach-reply-2');
    const payload = dataNumbers(fake, []);
    expect([...new Set(coachNumbers(screen.toJSON()).filter((n) => !payload.has(n)))]).toEqual(['47', '91']);
  });
});

describe('14. Measuring and feedback (Dec 4)', () => {
  const seen: [string, Record<string, string | number | boolean>][] = [];
  const record = () => { seen.length = 0; setAnalyticsSink((e, p) => { seen.push([e, p]); }); };

  it('a thumbs-down reaches the server first, then its sheet sends the one chip as reason and the words as note, then a quiet thanks', async () => {
    const fake = new FakeCoach();
    await openCoach(fake);
    await ask('How’s my week?');
    await fireEvent.press(within(lastReply()).getByTestId('thumb-down'));
    expect(fake.feedbacks).toEqual([[expect.any(String), 'down']]);
    const sheet = within(await screen.findByTestId('why-sheet'));
    expect(['wrong', 'too_generic', 'too_long', 'didnt_answer'].map((t) => sheet.getByTestId(`why-${t}`).props.accessibilityLabel))
      .toEqual(['Wrong', 'Too generic', 'Too long', 'Didn’t answer']);
    // Send is off until a chip or a word is given.
    expect(sheet.getByTestId('why-send').props.accessibilityState?.disabled).toBe(true);
    // One choice: the next chip replaces the last, the same one again clears it.
    const checked = () => ['wrong', 'too_generic', 'too_long', 'didnt_answer'].filter((t) => sheet.getByTestId(`why-${t}`).props.accessibilityState.checked);
    await fireEvent.press(sheet.getByTestId('why-wrong'));
    expect(checked()).toEqual(['wrong']);
    await fireEvent.press(sheet.getByTestId('why-too_long'));
    expect(checked()).toEqual(['too_long']);
    await fireEvent.press(sheet.getByTestId('why-too_long')); // pressed again: off
    expect(checked()).toEqual([]);
    await fireEvent.press(sheet.getByTestId('why-didnt_answer'));
    expect(checked()).toEqual(['didnt_answer']);
    expect(sheet.getByTestId('why-didnt_answer').props.accessibilityRole).toBe('radio');
    await fireEvent.changeText(sheet.getByTestId('why-note'), '  It ignored my knee  ');
    await fireEvent.press(sheet.getByTestId('why-send'));
    const id = fake.feedbacks[0][0];
    expect(fake.feedbacks).toEqual([[id, 'down'], [id, 'down']]);
    expect(fake.reasons).toEqual([[id, { reason: 'didnt_answer', note: 'It ignored my knee' }]]);
    expect(await screen.findByTestId('coach-toast')).toHaveTextContent(THANKS);
    expect(screen.queryByTestId('why-sheet')).toBeNull();
    // The chosen thumb stays lit.
    expect(within(lastReply()).getByTestId('thumb-down').props.accessibilityState).toEqual({ selected: true });
  });
  it('a chip alone is enough; Skip sends nothing more and shows no toast', async () => {
    const fake = new FakeCoach();
    await openCoach(fake);
    await ask('How’s my week?');
    await fireEvent.press(within(lastReply()).getByTestId('thumb-down'));
    await fireEvent.press(await screen.findByTestId('why-skip'));
    expect(fake.reasons).toEqual([]);
    expect(screen.queryByTestId('coach-toast')).toBeNull();
    expect(within(lastReply()).getByTestId('thumb-down').props.accessibilityState).toEqual({ selected: true });
    await fireEvent.press(within(lastReply()).getByTestId('thumb-down'));
    await fireEvent.press(await screen.findByTestId('why-too_generic'));
    await fireEvent.press(screen.getByTestId('why-send'));
    expect(fake.reasons).toEqual([[fake.feedbacks[0][0], { reason: 'too_generic' }]]);
  });
  it('words meant for the coach go to it as a message, and not as feedback (Dec 23)', async () => {
    const fake = new FakeCoach();
    await openCoach(fake);
    await ask('How’s my week?');
    await fireEvent.press(within(lastReply()).getByTestId('thumb-down'));
    const sheet = within(await screen.findByTestId('why-sheet'));
    expect(sheet.queryByTestId('why-ask')).toBeNull();
    await fireEvent.changeText(sheet.getByTestId('why-note'), ' Move my tempo to Wednesday ');
    await fireEvent.press(sheet.getByTestId('why-ask'));
    expect(await screen.findByText('Move my tempo to Wednesday')).toBeTruthy();
    expect(screen.queryByTestId('why-sheet')).toBeNull();
    expect(fake.reasons).toEqual([]);
  });
  it('words alone are enough too, and go as the note', async () => {
    const fake = new FakeCoach();
    await openCoach(fake);
    await ask('How’s my week?');
    await fireEvent.press(within(lastReply()).getByTestId('thumb-down'));
    await fireEvent.changeText(await screen.findByTestId('why-note'), 'Too much about my sleep');
    await fireEvent.press(screen.getByTestId('why-send'));
    expect(fake.reasons).toEqual([[fake.feedbacks[0][0], { note: 'Too much about my sleep' }]]);
  });
  it('coach_opened from the tab says tab, and carries nothing else', async () => {
    record();
    await openCoach(new FakeCoach());
    expect(seen.filter(([e]) => e === 'coach_opened')).toEqual([['coach_opened', { entry: 'tab' }]]);
    setAnalyticsSink(null);
  });
  it('native_coach_message_sent once per message, with no properties and never the words', async () => {
    record();
    await openCoach(new FakeCoach());
    await ask('My left knee hurts after the long run');
    expect(seen.filter(([e]) => e === 'native_coach_message_sent')).toEqual([['native_coach_message_sent', {}]]);
    expect(JSON.stringify(seen)).not.toMatch(/knee/);
    setAnalyticsSink(null);
  });
  it('coach_opened from Today’s Ask the coach says today; the question is never in it', async () => {
    record();
    await renderRouter(app(new FakeCoach()), { initialUrl: '/today' });
    await fireEvent.press(await screen.findByTestId('today-ask-coach'));
    await screen.findByTestId('coach');
    expect(seen.filter(([e]) => e === 'coach_opened')).toEqual([['coach_opened', { entry: 'today' }]]);
    expect(JSON.stringify(seen)).not.toMatch(/tempo|session|HRV/i);
    setAnalyticsSink(null);
  });
  it('coach_opened from a run says run', async () => {
    record();
    await renderRouter(app(new FakeCoach()), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await act(async () => { router.push({ pathname: '/plan/run/[id]', params: { id: '2026-11-25-intervals' } }); });
    await fireEvent.press(within(await screen.findByTestId('coach-ask')).getByTestId('button-Ask the coach'));
    await screen.findByTestId('coach');
    expect(seen.filter(([e]) => e === 'coach_opened')).toEqual([['coach_opened', { entry: 'run' }]]);
    setAnalyticsSink(null);
  });
});

describe('14. Follow-ups and how a run felt (Dec 18)', () => {
  it('chips sit under the latest reply only; one sends itself as a starter with its kind, and the chips move to the new reply', async () => {
    const fake = new FakeCoach({ followups: true });
    await openCoach(fake);
    await ask('Should I still do the tempo?');
    const first = lastReply().props.testID;
    const chips = within(screen.getByTestId('coach-followups'));
    expect(chips.getByTestId('followup-tomorrow')).toBeTruthy();
    expect(screen.getAllByTestId(/^followup-/).length).toBeLessThanOrEqual(3);
    await fireEvent.press(chips.getByTestId('followup-tomorrow'));
    expect(fake.sent[1]).toEqual({ text: 'What should I do tomorrow?', starter: true, followup: 'tomorrow', context: null });
    // The chips now belong to the newest reply: drawn once, after it, never under the first.
    expect(lastReply().props.testID).not.toBe(first);
    expect(screen.getAllByTestId('coach-followups')).toHaveLength(1);
    expect(screen.queryByTestId('followup-tomorrow')).toBeNull(); // the chip just tapped isn't offered again
  });
  it('no chips while a reply streams, or with a Coach that sends none', async () => {
    const fake = new FakeCoach({ hold: true, followups: true });
    await openCoach(fake);
    await ask('Should I still do the tempo?');
    await screen.findByTestId('streaming');
    expect(screen.queryByTestId('coach-followups')).toBeNull();
    await act(async () => { fake.release(); });
    expect(screen.getByTestId('coach-followups')).toBeTruthy();
    const plain = new FakeCoach();
    await openCoach(plain);
    await ask('Should I still do the tempo?');
    expect(screen.queryByTestId('coach-followups')).toBeNull();
  });
  it('after a run review, "How did that feel?" saves a level and a note to the server, from the Coach', async () => {
    const fake = new FakeCoach({ followups: true });
    await renderRouter(app(fake), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await act(async () => { router.push({ pathname: '/plan/run/[id]', params: { id: '2026-11-25-intervals' } }); });
    await fireEvent.press(within(await screen.findByTestId('coach-ask')).getByTestId('button-Ask the coach'));
    await screen.findByTestId('coach');
    await ask('Why did rep 6 feel harder?');
    const feel = within(await screen.findByTestId('coach-feel'));
    expect(feel.getByText('How did that feel?')).toBeTruthy();
    expect(feel.queryByTestId('coach-feel-save')).toBeNull(); // a tap is the save: no button for it
    await fireEvent.press(feel.getByTestId('coach-feel-hard'));
    expect(await screen.findByTestId('coach-feel-saved')).toHaveTextContent('Felt hard');
    await fireEvent.press(screen.getByTestId('coach-feel-add-note'));
    await fireEvent.changeText(screen.getByTestId('coach-feel-note'), 'Legs heavy from Sunday');
    await fireEvent.press(screen.getByTestId('coach-feel-save'));
    await waitFor(() => expect(fake.feelSaves).toEqual([['2026-11-25-intervals', 'hard', '', 'coach'],
      ['2026-11-25-intervals', 'hard', 'Legs heavy from Sunday', 'coach']]));
    expect(await screen.findByTestId('coach-feel-words')).toHaveTextContent('Legs heavy from Sunday');
  });
  it('the note stops at 140 characters', async () => {
    const fake = new FakeCoach({ followups: true });
    await renderRouter(app(fake), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await act(async () => { router.push({ pathname: '/plan/run/[id]', params: { id: '2026-11-25-intervals' } }); });
    await fireEvent.press(within(await screen.findByTestId('coach-ask')).getByTestId('button-Ask the coach'));
    await screen.findByTestId('coach');
    await ask('Why did rep 6 feel harder?');
    await fireEvent.press(await screen.findByTestId('coach-feel-ok'));
    await fireEvent.press(await screen.findByTestId('coach-feel-add-note'));
    expect(screen.getByTestId('coach-feel-note').props.maxLength).toBe(140);
  });
});
