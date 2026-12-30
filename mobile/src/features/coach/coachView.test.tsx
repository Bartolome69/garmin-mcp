// The Coach tab as drawn (design N08, plus the states CoachStreaming, CoachOffline, P1-Coach-confirm):
// one thread, dark only (this suite runs once per platform): the in-content header, replies as plain
// words with plain links, the bordered question bubble, plain thumbs, Send as the one accent fill,
// proposals as words and text links, and the states.
import { describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react-native';
import { FlatList, Platform, StyleSheet, Text as RNText } from 'react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/calm';
import FIXTURE from '../watch/proposals.fixture.json';
import type { Proposal } from '../watch/model';
import { CoachView, type CardState, type CoachActions } from './CoachView';
import { setKeyboardForTests } from '../../ui/keyboard';
import { memoryItemsStore, type MemoryItem } from './memory';
import { MemoryProvider, useMemory, type MemoryContext } from './MemoryProvider';
import { localToday } from '../../data/today';
import type { KnownLine, PlanKnown } from './api';
import { MemoryView } from './MemoryView';
import { FakeCoach } from './fake';
import { CoachApiContext } from './source';
import { MIN_TOUCH } from '../../ui/Button';
import { askingReply, latestChips, threadRows, withLinks, type CoachMessage } from './model';
type LatestChips = ReturnType<typeof latestChips>;

const os = Platform.OS;
const EASIER = (FIXTURE as unknown as { cases: Record<string, Proposal> }).cases.easier;
const NOW = new Date(2026, 10, 27, 9, 0).getTime();
const H = 3_600_000;
const THREAD: CoachMessage[] = [
  { id: '1', role: 'user', text: 'Why did rep 6 feel harder?', status: 'sent', at: NOW - 40 * H, context: { kind: 'run', id: 'r', label: 'About · Wed 25 · 6 × 800 m' } },
  { id: '2', role: 'assistant', text: 'Rep 6 peaked at 172 bpm, 4 above rep 5.', status: 'done', at: NOW - 40 * H },
  { id: '3', role: 'user', text: 'Should I still do the tempo? I feel fine.', status: 'sent', at: NOW - 2 * H, context: { kind: 'readiness', id: null, label: 'From Today · Back off' } },
  { id: '4', role: 'assistant', text: 'HRV has been under your range of 54–66 ms for two nights: 52 and 49 ms. Keep the tempo or make today easier.', status: 'done', at: NOW - 2 * H,
    sources: ['HRV · Garmin', 'Sleep · Garmin'], feedback: 'up', flags: [] },
  { id: '5', role: 'user', text: 'Make it easier then.', status: 'sent', at: NOW - H },
  { id: '6', role: 'action', text: 'Make today easier: 3 × 2 km at threshold becomes Easy 6 km.', status: 'pending', at: NOW - H, request: { kind: 'easier' }, proposalId: EASIER.id },
];

const SHORT_STARTERS = ['Why Back off?', 'How’s my week?', 'Move Sunday'];
// The live server's starters (garmin_mcp/chat_pilot.py STARTERS): the longest is wider than a 360 dp screen on one line.
const SERVER_STARTERS = ['How did my last run go?', 'Am I on track for my race?', 'Put a 30 min easy run on my watch', 'I’m short on time tomorrow, adjust', 'Move my long run to Saturday',
  'Am I recovered enough for a hard session today?', 'What’s on my plan this weekend?'];

function draw({ messages = THREAD, offline = false, streaming = false, brand = true, starters = SHORT_STARTERS, latest = null as LatestChips,
  authFailure = null as 'signedOut' | 'reconnect' | null, cards = { 6: { proposal: EASIER, canReview: true, batch: null } } as Record<string, CardState> } = {}) {
  const actions = Object.fromEntries(['send', 'sendAgain', 'retry', 'removeContext', 'feedback', 'whyDown', 'review', 'decline', 'inPlan', 'resend',
    'editMemory', 'retryLoad', 'endSearch', 'clearFilter', 'openLink', 'more', 'stop', 'handoff', 'followup', 'saveFeel', 'undo'].map((k) => [k, jest.fn()])) as unknown as CoachActions;
  return render(
    <ThemeProvider>
      <CoachView rows={threadRows(withLinks(messages), NOW)} empty={!messages.length} starters={starters}
        offline={offline} streaming={streaming} context={null} searching={false} query="" onQuery={() => {}} filter={null}
        cards={cards} brand={brand} actions={actions} loadFailed={null} authFailure={authFailure} latest={latest} />
    </ThemeProvider>,
  ).then((u) => ({ ...u, actions }));
}

type Node = { type: string; props: Record<string, any>; children: (Node | string)[] | null };
const nodes = (t: unknown): Node[] => {
  const out: Node[] = [];
  const walk = (n: unknown) => { if (!n || typeof n !== 'object') return; if (Array.isArray(n)) { n.forEach(walk); return; } out.push(n as Node); ((n as Node).children ?? []).forEach(walk); };
  walk(t);
  return out;
};
// Send is the inverse pill (ink fill): the Coach's main action.
const primaryFills = (t: unknown, _scheme: 'dark' | 'light') => nodes(t).filter((n) => n.props.accessibilityRole === 'button' && [colors.accent, colors.text].includes(StyleSheet.flatten(n.props.style)?.backgroundColor)).length;

describe.each(['dark'] as const)(`The Coach on ${os}, %s`, (scheme) => {
  it('one thread: every day with its tags, a reply in words, a proposal as words and links', async () => {
    const { toJSON } = await draw({});
    expect(screen.getAllByTestId('coach-day').map((d) => d.props.children)).toEqual(['Wed 25 · 17:00', 'Today · 07:00']);
    expect(screen.getAllByTestId('context-tag').map((t) => t.props.accessibilityLabel)).toEqual(['About · Wed 25 · 6 × 800 m', 'From Today · Back off']);
    expect(screen.queryByTestId('chart-4')).toBeNull();
    expect(within(screen.getByTestId('proposal-6')).getByLabelText('FRI 27: 3 × 2 km at threshold, becomes Easy 6 km')).toBeTruthy();
    expect(toJSON()).toMatchSnapshot(`coach-${scheme}-${os}`);
  });
  it('one main action, Send (the inverse pill), even with nothing typed; none behind a sheet; Review is a text link, never a fill', async () => {
    const { toJSON } = await draw({});
    expect(primaryFills(toJSON(), scheme)).toBe(1);
    const send = StyleSheet.flatten(screen.getByTestId('coach-send').props.style);
    expect([send.backgroundColor, send.borderRadius]).toEqual([colors.text, 999]);
    expect(StyleSheet.flatten(screen.getByTestId('button-Review 1 watch change').props.style).backgroundColor).toBeUndefined();
    const behind = await draw({ brand: false });
    expect(primaryFills(behind.toJSON(), scheme)).toBe(0);
  });
  it('the header: the 28 title alone (no label over it) and More; one conversation, so no button starts another', async () => {
    const { actions } = await draw({});
    expect(screen.queryByTestId('coach-pilot')).toBeNull();
    expect(screen.queryByText('Your training, in plain words')).toBeNull();
    expect(screen.getByRole('header', { name: 'Coach' })).toBeTruthy();
    expect(screen.queryByText('New conversation')).toBeNull();
    expect(screen.getByTestId('coach-more').props.accessibilityLabel).toBe('Conversation options');
    await fireEvent.press(screen.getByTestId('coach-more'));
    expect(actions.more).toHaveBeenCalled();
  });
});

describe(`Messages are words only on ${os}`, () => {
  it('a reply is plain text on the background: no card, no border, no source chips', async () => {
    await draw({});
    const reply = StyleSheet.flatten(screen.getByTestId('coach-reply-4').props.style);
    expect([reply.backgroundColor, reply.borderWidth]).toEqual([undefined, undefined]);
    expect(screen.queryByTestId('sources')).toBeNull();
    expect(screen.queryByText('HRV · Garmin')).toBeNull();
  });
  it('the runner’s words are a bordered bubble on the right', async () => {
    await draw({});
    const q = StyleSheet.flatten(screen.getByTestId('question-5').props.style);
    expect([q.alignSelf, q.borderWidth, q.borderColor]).toEqual(['flex-end', 1, colors.line]);
  });
  it('a reply to a question about a run carries a plain link that opens it; the server’s own links win', async () => {
    const { actions } = await draw({});
    const link = screen.getByTestId('coach-link-run-r');
    expect(within(link).getByText('See the run')).toBeTruthy();
    expect(link.props.accessibilityRole).toBe('button');
    expect(StyleSheet.flatten(link.props.style).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
    await fireEvent.press(link);
    expect(actions.openLink).toHaveBeenCalledWith({ kind: 'run', id: 'r', label: 'See the run' });
    // A reply to an untagged question has none.
    expect(screen.queryByTestId('reply-links-4')).toBeNull();
    const own: CoachMessage[] = [THREAD[0], { ...THREAD[1], links: [{ kind: 'session', id: 's1', label: 'See tomorrow’s session' }] }];
    await draw({ messages: own, cards: {} });
    expect(within(screen.getByTestId('coach-link-session-s1')).getByText('See tomorrow’s session')).toBeTruthy();
    expect(screen.queryByTestId('coach-link-run-r')).toBeNull();
  });
  it('thumbs are plain 44 pt icons, no ring', async () => {
    await draw({});
    const up = within(screen.getByTestId('coach-reply-4')).getByTestId('thumb-up');
    const s = StyleSheet.flatten(up.props.style);
    expect([s.width >= MIN_TOUCH, s.height >= MIN_TOUCH, s.borderWidth]).toEqual([true, true, undefined]);
    expect(up.props.accessibilityState).toEqual({ selected: true });
  });
});

// Dec 4: thumbs on every reply; a thumbs-down is sent at once, then opens the small "What was wrong?" sheet (one chip and a note).
describe(`A thumbs-down on ${os}`, () => {
  const reply = () => within(screen.getByTestId('coach-reply-4'));
  it('sends the thumb at once, then asks what was wrong in its sheet; no box under the reply', async () => {
    const { actions } = await draw({});
    await fireEvent.press(reply().getByTestId('thumb-down'));
    expect(actions.feedback).toHaveBeenCalledWith('4', 'down');
    expect(actions.whyDown).toHaveBeenCalledWith('4');
    expect(screen.queryByTestId('reason-input')).toBeNull();
    expect(screen.queryByTestId('reason-chips')).toBeNull();
    expect(screen.queryByText('What was wrong?')).toBeNull();
  });
  it('a thumbs-up is sent and opens nothing', async () => {
    const { actions } = await draw({});
    await fireEvent.press(reply().getByTestId('thumb-up'));
    expect(actions.feedback).toHaveBeenLastCalledWith('4', 'up');
    expect(actions.whyDown).not.toHaveBeenCalled();
  });
  it('the chosen thumb is the lit one, from the message (kept with the thread, or the server’s rating)', async () => {
    const msgs: CoachMessage[] = [THREAD[0], { ...THREAD[1], id: '4', feedback: 'down' }];
    await draw({ messages: msgs, cards: {} });
    expect(reply().getByTestId('thumb-down').props.accessibilityState).toEqual({ selected: true });
    expect(reply().getByTestId('thumb-up').props.accessibilityState).toEqual({ selected: false });
  });
});

// Dec 22: the latest reply asks "Did this help?" in words until it is rated; the others keep the plain icons.
describe(`Did this help? on ${os}`, () => {
  const TWO: CoachMessage[] = [
    { id: '1', role: 'user', text: 'What is on tomorrow?', status: 'sent', at: NOW - 60_000 },
    { id: '2', role: 'assistant', text: 'An easy 8 km.', status: 'done', at: NOW - 60_000 },
    { id: '3', role: 'user', text: 'And Friday?', status: 'sent', at: NOW - 50_000 },
    { id: '4', role: 'assistant', text: 'A rest day.', status: 'done', at: NOW - 50_000 },
  ];
  it('only the latest reply asks, with Yes and No as full targets that send the same rating', async () => {
    const { actions } = await draw({ messages: TWO, cards: {} });
    expect(screen.getAllByText('Did this help?')).toHaveLength(1);
    const last = within(screen.getByTestId('coach-reply-4'));
    expect(last.getByText('Yes')).toBeTruthy();
    expect(last.getByText('No')).toBeTruthy();
    expect(StyleSheet.flatten(last.getByTestId('thumb-up').props.style).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
    expect(within(screen.getByTestId('coach-reply-2')).getByTestId('thumb-up')).toBeTruthy();
    await fireEvent.press(last.getByTestId('thumb-up'));
    expect(actions.feedback).toHaveBeenCalledWith('4', 'up');
  });
  it('stops asking once rated, once the runner writes again, and while a reply streams', async () => {
    const rows = (m: CoachMessage[]) => threadRows(m, NOW);
    expect(askingReply(rows(TWO))).toBe('4');
    expect(askingReply(rows([...TWO.slice(0, 3), { ...TWO[3], feedback: 'down' }]))).toBeNull();
    expect(askingReply(rows(TWO.slice(0, 3)))).toBeNull();
    expect(askingReply(rows([...TWO.slice(0, 3), { ...TWO[3], status: 'streaming' }]))).toBeNull();
    await draw({ messages: TWO, streaming: true, cards: {} });
    expect(screen.queryByText('Did this help?')).toBeNull();
  });
});

// Coach's planning scope (Dec 8): a plan it doesn't build is two buttons under a short reply; a one-off or a move
// shows its days before and after. Invented examples only.
describe(`The Coach's handoff and before-and-after on ${os}`, () => {
  const HANDOFF: CoachMessage[] = [
    { id: '20', role: 'user', text: 'make me a marathon plan for April', status: 'sent', at: NOW - 60_000 },
    { id: '21', role: 'assistant', text: 'Plan builds a marathon block for you. For something unusual, ask Claude or ChatGPT.', status: 'done', at: NOW - 60_000 },
    { id: '22', role: 'handoff', text: '', status: 'shown', at: NOW - 60_000, handoff: {
      reason: 'race', has_plan: false, prefill: { dist: 'marathon', km: 42.2, name: 'Marathon', month: '2027-04' },
      primary: { target: 'plan_builder', label: 'Build it in Plan', replace: false },
      secondary: { target: 'llm', label: 'Ask Claude or ChatGPT', connected: false, assistant: null, url: 'https://daash.run/',
        note: 'For a custom or unusual block: connect Daash to Claude or ChatGPT, then ask there.' } } },
  ];

  it('two buttons, Build it in Plan first, each telling the screen which was tapped; the note under them', async () => {
    const { actions } = await draw({ messages: HANDOFF, cards: {} });
    expect(screen.getByTestId('handoff-plan')).toBeTruthy();
    expect(within(screen.getByTestId('handoff-22')).getByText('Build it in Plan')).toBeTruthy();
    expect(within(screen.getByTestId('handoff-22')).getByText('Ask Claude or ChatGPT')).toBeTruthy();
    expect(screen.getByTestId('handoff-note-22')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('handoff-plan'));
    await fireEvent.press(screen.getByTestId('handoff-llm'));
    expect((actions.handoff as jest.Mock).mock.calls.map(([m, t]) => [(m as CoachMessage).id, t])).toEqual([['22', 'plan_builder'], ['22', 'llm']]);
  });

  it('a one-off shows its day as it is and as it will be, until it is settled', async () => {
    const oneoff: CoachMessage = { id: '30', role: 'action', text: 'Create the workout “6 × 800 m” and put it on Thursday 10 Dec.', status: 'pending', at: NOW,
      tool: 'create_workout', diff: [{ date: '2026-12-10', label: 'Thursday 10 Dec', before: ['Easy 8 km'], after: ['Easy 8 km', '6 × 800 m'] }] };
    await draw({ messages: [oneoff], cards: { 30: { proposal: null, canReview: false, batch: null } } });
    expect(within(screen.getByTestId('proposal-diff-30')).getByLabelText('Thursday 10 Dec: Easy 8 km, becomes Easy 8 km, 6 × 800 m')).toBeTruthy();
    await draw({ messages: [{ ...oneoff, status: 'declined' }], cards: { 30: { proposal: null, canReview: false, batch: null } } });
    expect(screen.queryByTestId('proposal-diff-30')).toBeNull();
  });

  it('a quick reschedule already made has Undo and no Review; undone, neither (Dec 22)', async () => {
    const made: CoachMessage = { id: '41', role: 'action', status: 'done', at: NOW, tool: 'move_session', text: 'Moved “Tempo” from Tuesday 8 Dec to Thursday 10 Dec', direct: true, undo: true };
    const { actions } = await draw({ messages: [made] });
    expect(screen.getByTestId('made-status-41')).toHaveTextContent('Change made');
    expect(screen.queryByTestId('button-Review the change')).toBeNull();
    await fireEvent.press(screen.getByTestId('made-undo-41'));
    expect(actions.undo as jest.Mock).toHaveBeenCalledWith('41');
    await draw({ messages: [{ ...made, id: '42', status: 'declined', undo: false, undone: true }, { ...made, id: '43', status: 'running', undo: false }] });
    expect(screen.getByTestId('made-status-42')).toHaveTextContent('Undone');
    expect(screen.getByTestId('made-status-43')).toHaveTextContent('Making the change');
    expect(screen.queryByTestId('made-undo-42')).toBeNull();
  });

  it('several changes are one card that opens the shared review, never a Confirm of its own; a half-made list says so', async () => {
    const list: CoachMessage = { id: '31', role: 'action', status: 'pending', at: NOW, tool: 'change_several',
      text: 'Make 2 changes:\n1. Move “Tempo” from Tuesday 8 Dec to Thursday 10 Dec\n2. Move “Easy 8 km” from Thursday 10 Dec to Tuesday 8 Dec',
      diff: [{ date: '2026-12-08', label: 'Tuesday 8 Dec', before: ['Tempo'], after: ['Easy 8 km'] }, { date: '2026-12-10', label: 'Thursday 10 Dec', before: ['Easy 8 km'], after: ['Tempo'] }] };
    // The server described it (native.changes_view): Review opens the diff, then the watch confirm.
    const { actions } = await draw({ messages: [list], cards: { 31: { proposal: null, canReview: true, batch: null } } });
    expect(within(screen.getByTestId('proposal-diff-31')).getByLabelText('Tuesday 8 Dec: Tempo, becomes Easy 8 km')).toBeTruthy();
    expect(screen.queryByTestId('button-Confirm')).toBeNull();
    await fireEvent.press(screen.getByTestId('button-Review the change'));
    expect(actions.review as jest.Mock).toHaveBeenCalledTimes(1);
    // One with a workout to add or delete has no such description: it is finished in Plan.
    const cards = { 31: { proposal: null, canReview: false, batch: null } };
    await draw({ messages: [list], cards });
    expect(screen.getByTestId('button-Do it in Plan')).toBeTruthy();
    await draw({ messages: [{ ...list, status: 'done', partial: true, text: '1 of 2 changes made:\n1. Move “Tempo”: done\n2. Move “Easy 8 km”: didn’t go through' }], cards });
    expect(screen.getByTestId('proposal-status-31').props.children).toBe('Partly done');
    expect(screen.queryByTestId('button-Confirm')).toBeNull();
  });

  it('the box says what Coach is for', async () => {
    await draw({ messages: [], cards: {} });
    expect(screen.getByTestId('composer').props.placeholder).toBe('Move a session, add a one-off, or check your data');
  });
});

// Milestone 14: the suggestion chips wrap (and scroll past three rows over a conversation); none is cut off mid-word.
describe(`The Coach's suggestion chips on ${os}`, () => {
  const style = (id: string) => StyleSheet.flatten(screen.getByTestId(id).props.style) ?? {};
  const inside = (id: string) => nodes(screen.toJSON()).filter((n) => n.props?.testID === id).flatMap((n) => nodes(n));

  it('wrap onto lines instead of running off the side: not a horizontal scroller', async () => {
    await draw({ starters: SERVER_STARTERS, messages: [], cards: {} });
    const chips = screen.getByTestId('coach-chips');
    expect(chips.props.horizontal).toBeFalsy();
    const content = StyleSheet.flatten(chips.props.contentContainerStyle);
    expect([content.flexDirection, content.flexWrap]).toEqual(['row', 'wrap']);
    for (const s of SERVER_STARTERS) expect(screen.getByTestId(`chip-${s}`)).toBeTruthy();
  });

  it('a chip is never wider than the row, and its words wrap inside it: no line limit, no ellipsis', async () => {
    await draw({ starters: SERVER_STARTERS, messages: [], cards: {} });
    for (const s of SERVER_STARTERS) expect(style(`chip-${s}`).maxWidth).toBe('100%');
    const texts = inside('coach-chips').filter((n) => n.type === 'Text');
    expect(texts.length).toBe(SERVER_STARTERS.length);
    for (const t of texts) {
      expect([t.props.numberOfLines, t.props.ellipsizeMode]).toEqual([undefined, undefined]);
      expect(StyleSheet.flatten(t.props.style).flexShrink).toBe(1);
    }
    // Each chip is still a full-height target.
    for (const s of SERVER_STARTERS) expect(style(`chip-${s}`).minHeight).toBe(MIN_TOUCH);
  });

  it('show on an empty conversation only (design N08): over a thread there are none', async () => {
    await draw({ starters: SERVER_STARTERS, messages: THREAD });
    expect(screen.queryByTestId('coach-chips')).toBeNull();
    await draw({ starters: SERVER_STARTERS, messages: [], cards: {} });
    expect(screen.getAllByTestId('coach-chips').at(-1)!.props.style).toEqual(expect.objectContaining({ flexGrow: 0 }));
  });

  it('step aside while the keyboard is up or there are words in the composer, and come back', async () => {
    await draw({ starters: SERVER_STARTERS, messages: [], cards: {} });
    await fireEvent.changeText(screen.getByTestId('composer'), 'How');
    expect(screen.queryByTestId('coach-chips')).toBeNull();
    await fireEvent.changeText(screen.getByTestId('composer'), '');
    expect(screen.getByTestId('coach-chips')).toBeTruthy();
    await act(async () => { setKeyboardForTests({ visible: true, height: 336, screenY: 508 }); });
    expect(screen.queryByTestId('coach-chips')).toBeNull();
    await act(async () => { setKeyboardForTests(null); });
    expect(screen.getByTestId('coach-chips')).toBeTruthy();
  });

  it('pressing one sends it as a starter', async () => {
    const { actions } = await draw({ starters: SERVER_STARTERS, messages: [], cards: {} });
    await fireEvent.press(screen.getByTestId('chip-Am I recovered enough for a hard session today?'));
    expect(actions.send).toHaveBeenCalledWith('Am I recovered enough for a hard session today?', true);
  });
});

describe(`The Coach's states on ${os}`, () => {
  it('opens on the latest message: a long thread is drawn whole, and only scrolling up stops it following the end', async () => {
    const long: CoachMessage[] = Array.from({ length: 60 }, (_, i) => ({ id: `${i + 1}`, role: i % 2 ? 'assistant' : 'user', text: `Message ${i + 1}`,
      status: i % 2 ? 'done' : 'sent', at: NOW - (60 - i) * H }));
    const end = jest.spyOn(FlatList.prototype, 'scrollToEnd').mockImplementation(() => {});
    try {
      await draw({ messages: long, cards: {} });
      expect(screen.getByText('Message 1')).toBeTruthy();
      expect(screen.getByText('Message 60')).toBeTruthy();
      const list = screen.getByTestId('coach-thread');
      const at = (y: number, height: number) => fireEvent.scroll(list, { nativeEvent: { contentOffset: { x: 0, y }, contentSize: { width: 390, height }, layoutMeasurement: { width: 390, height: 600 } } });
      const grows = async (height: number) => { end.mockClear(); await fireEvent(list, 'contentSizeChange', 390, height); return end.mock.calls.length > 0; };
      await at(1000, 1600);
      await at(1000, 5000);   // the thread grew under it: not the runner
      expect(await grows(5000)).toBe(true);
      await at(4400, 5000);
      await at(2000, 5000);   // the runner scrolls up to read
      expect(await grows(5100)).toBe(false);
      await at(4500, 5100);   // and back to the end
      expect(await grows(5200)).toBe(true);
    } finally { end.mockRestore(); }
  });
  it('a long reply is read from the question: the end is not followed past it, and never back up to it', async () => {
    const end = jest.spyOn(FlatList.prototype, 'scrollToEnd').mockImplementation(() => {});
    const to = jest.spyOn(FlatList.prototype, 'scrollToOffset').mockImplementation(() => {});
    try {
      await draw();
      const list = screen.getByTestId('coach-thread');
      const at = (y: number, height: number) => fireEvent.scroll(list, { nativeEvent: { contentOffset: { x: 0, y }, contentSize: { width: 390, height }, layoutMeasurement: { width: 390, height: 600 } } });
      const grows = async (height: number) => { end.mockClear(); to.mockClear(); await fireEvent(list, 'contentSizeChange', 390, height); return [end.mock.calls.length, to.mock.calls.map((c) => c[0].offset)]; };
      await fireEvent(list, 'layout', { nativeEvent: { layout: { x: 0, y: 0, width: 390, height: 600 } } });
      await grows(1016);
      await at(416, 1016);
      await fireEvent.changeText(screen.getByTestId('composer'), 'Make Sunday 10k');
      await fireEvent.press(screen.getByTestId('coach-send'));
      expect(await grows(1200)).toEqual([1, []]);        // a short reply: the end
      await at(600, 1200);
      expect(await grows(1900)).toEqual([0, [1000]]);    // the reply and its card are taller than the screen: the question on top
      await at(1000, 1900);
      expect(await grows(2000)).toEqual([0, []]);        // and it stays there
      await at(1100, 2000);                              // on to the card
      expect(await grows(2050)).toEqual([0, []]);
      await at(1450, 2050);                              // to the end: followed again
      expect(await grows(2100)).toEqual([1, []]);
    } finally { end.mockRestore(); to.mockRestore(); }
  });
  it('send: disabled while empty, enabled with words, sends them and empties the field', async () => {
    const { actions } = await draw();
    expect(screen.getByTestId('coach-send').props.accessibilityState).toEqual({ disabled: true });
    await fireEvent.changeText(screen.getByTestId('composer'), 'How’s my week?');
    expect(screen.getByTestId('coach-send').props.accessibilityState).toEqual({ disabled: false });
    await fireEvent.press(screen.getByTestId('coach-send'));
    expect(actions.send).toHaveBeenCalledWith('How’s my week?', false);
    expect(screen.getByTestId('composer').props.value).toBe('');
    expect(screen.queryByTestId('coach-remaining')).toBeNull();
  });
  it('composer grows with each wrapped line up to its cap, then scrolls inside, and shrinks back once sent', async () => {
    await draw();
    const box = () => StyleSheet.flatten(screen.getByTestId('composer').props.style);
    const min = MIN_TOUCH + 4;
    expect(box().height).toBe(min);
    await fireEvent.changeText(screen.getByTestId('composer'), 'A long question that wraps');
    await fireEvent(screen.getByTestId('composer'), 'contentSizeChange', { nativeEvent: { contentSize: { width: 300, height: 86 } } });
    expect(box().height).toBe(86);
    expect(screen.getByTestId('composer').props.scrollEnabled).toBe(false);
    await fireEvent(screen.getByTestId('composer'), 'contentSizeChange', { nativeEvent: { contentSize: { width: 300, height: 400 } } });
    expect(box().height).toBe(140);
    expect(screen.getByTestId('composer').props.scrollEnabled).toBe(true);
    await fireEvent.press(screen.getByTestId('coach-send'));
    expect(box().height).toBe(min);
  });
  it('empty, the box is as tall as its placeholder where it wraps, so its second line is not cut off', async () => {
    await draw();
    const box = () => StyleSheet.flatten(screen.getByTestId('composer').props.style);
    const min = MIN_TOUCH + 4;
    const measure = screen.getByTestId('composer-placeholder-measure', { includeHiddenElements: true });
    expect(measure.props.children).toBe(screen.getByTestId('composer').props.placeholder);
    // One line on a wide phone: the box stays at its minimum.
    await fireEvent(measure, 'layout', { nativeEvent: { layout: { x: 0, y: 0, width: 320, height: 46 } } });
    expect(box().height).toBe(min);
    // Two lines on a narrow one: the box grows to show both.
    await fireEvent(measure, 'layout', { nativeEvent: { layout: { x: 0, y: 0, width: 240, height: 66 } } });
    expect(box().height).toBe(66);
    // Typing measures the text instead.
    await fireEvent.changeText(screen.getByTestId('composer'), 'Hi');
    await fireEvent(screen.getByTestId('composer'), 'contentSizeChange', { nativeEvent: { contentSize: { width: 240, height: 44 } } });
    expect(box().height).toBe(min);
  });
  it('streaming: the reply so far, what the coach is reading, no links or thumbs yet, Stop (the inverse pill) in place of Send', async () => {
    const { actions } = await draw({ streaming: true, messages: [...THREAD, { id: 'local:0:reply', role: 'assistant', text: 'HRV has been under your range', status: 'streaming', at: NOW, working: 'Checking readiness' }] });
    expect(screen.getByTestId('streaming').props.accessibilityLabel).toBe('Checking readiness');
    expect(screen.queryByTestId('reply-links-local:0:reply')).toBeNull();
    expect(screen.queryByTestId('coach-send')).toBeNull();
    expect(StyleSheet.flatten(screen.getByTestId('coach-stop').props.style).backgroundColor).toBe(colors.text);
    await fireEvent.press(screen.getByTestId('coach-stop'));
    expect(actions.stop).toHaveBeenCalled();
  });
  it('there is no message limit: no banner, no count under the composer, and chips stay while nothing is typed', async () => {
    await draw({ messages: [], cards: {} });
    expect(screen.queryByTestId('coach-limit')).toBeNull();
    expect(screen.queryByTestId('coach-remaining')).toBeNull();
    expect(screen.getByTestId('coach-chips')).toBeTruthy();
    expect(screen.getByTestId('composer').props.editable).not.toBe(false);
  });
  it('offline: the banner says what still works; sending is off', async () => {
    await draw({ offline: true });
    expect(screen.getByTestId('coach-offline')).toHaveTextContent(/Offline · the coach needs a connection\. Your plan and runs still work\./);
    await fireEvent.changeText(screen.getByTestId('composer'), 'Hello');
    expect(screen.getByTestId('coach-send').props.accessibilityState).toEqual({ disabled: true });
  });
  it('after the confirm, the card follows the watch: Not sent with Resend and Do it in Plan', async () => {
    const { actions } = await draw({ cards: { 6: { proposal: EASIER, canReview: true, batch: { state: 'failed', at: null, error: 'Not sent. Garmin didn’t answer.', opId: 'op1' } } } });
    expect(screen.queryByTestId('button-Not now')).toBeNull();
    await fireEvent.press(screen.getByTestId('button-Resend'));
    expect(actions.resend).toHaveBeenCalledWith('op1');
    expect(screen.getByText('Nothing changed on your watch.')).toBeTruthy();
    // Send keeps the screen's one fill: Resend is a text link.
    expect(StyleSheet.flatten(screen.getByTestId('button-Resend').props.style).backgroundColor).toBeUndefined();
  });
  it('the empty thread says what the Coach reads, and the medical line', async () => {
    await draw({ messages: [], cards: {} });
    expect(screen.getByTestId('coach-empty')).toHaveTextContent(/Daash doesn't give medical advice/);
    expect(screen.getByTestId('coach-chips')).toBeTruthy();
  });
  it('no "AI" anywhere in the thread’s own words', async () => {
    const { toJSON } = await draw();
    const words = nodes(toJSON()).flatMap((n) => (n.children ?? []).filter((c): c is string => typeof c === 'string'));
    expect(words.join(' ')).not.toMatch(/\bAI\b/);
  });
  it('signed out over a cached thread: the sign-in banner, the thread still there, no Send again, sending off', async () => {
    const unsent: CoachMessage = { id: 'local:0', role: 'user', text: 'And Sunday?', status: 'not_sent', at: NOW - 60_000, error: '' };
    await draw({ authFailure: 'signedOut', messages: [...THREAD, unsent] });
    expect(screen.getByTestId('failure-banner')).toHaveTextContent(/You’re signed out/);
    expect(screen.getByTestId('question-5')).toBeTruthy();
    expect(screen.queryByTestId('button-Send again')).toBeNull();
    await fireEvent.changeText(screen.getByTestId('composer'), 'Hello');
    expect(screen.getByTestId('coach-send').props.accessibilityState).toEqual({ disabled: true });
  });
  it('“Saved to memory” has an Edit at least MIN_TOUCH square', async () => {
    await draw({ messages: [...THREAD, { id: 'memory:m1', role: 'memory', text: 'Travelling 1 to 3 Dec', status: 'done', at: NOW - 30_000, memoryId: 'm1' }] });
    const edit = screen.getByLabelText('Edit memory: Travelling 1 to 3 Dec');
    const style = StyleSheet.flatten(edit.props.style) as { minWidth?: number; minHeight?: number };
    expect(style.minWidth).toBeGreaterThanOrEqual(MIN_TOUCH);
    expect(style.minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
  });
});

describe('where the notes are (Dec 22)', () => {
  it('a reply that names What the coach knows, and a settled note, link to it; other replies don’t', async () => {
    const { actions } = await draw({ messages: [
      { id: '40', role: 'assistant', text: 'They are in You, under What the coach knows.', status: 'done', at: NOW - H },
      { id: '41', role: 'assistant', text: 'Easy 8 km tomorrow.', status: 'done', at: NOW - H },
      { id: '42', role: 'action', text: 'Save to what the coach knows: “Right knee”', status: 'done', tool: 'update_coach_notes', at: NOW - H }] });
    expect(screen.queryByTestId('knows-link-41')).toBeNull();
    expect(screen.getByTestId('knows-link-42')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('knows-link-40'));
    expect(actions.editMemory).toHaveBeenCalledWith('40');
  });
});

describe('a reply is words only', () => {
  it('draws no chart, even when an old message still carries one', async () => {
    const old = { ...THREAD[3], chart: { kind: 'line', values: [1, 2] } } as unknown as CoachMessage;
    await draw({ messages: [old] });
    expect(nodes(screen.getByTestId('coach-reply-4')).some((n) => ['RNSVGPolyline', 'RNSVGRect', 'RNSVGSvgView'].includes(String(n.type)))).toBe(false);
    expect(screen.queryByTestId('chart-4')).toBeNull();
  });
});

describe('memory', () => {
  const at = (n: number) => NOW + n;
  const phone = (): MemoryItem[] => [
    { id: 'p1', kind: 'travel', text: 'Away 1 to 3 Dec', source: 'you', createdAt: at(1), updatedAt: at(1) },
    { id: 'p2', kind: 'note', text: 'Parkrun Saturdays', source: 'chat', createdAt: at(2), updatedAt: at(2) },
  ];
  function mount(fake: FakeCoach, items: MemoryItem[] = []) {
    let ctx: MemoryContext | null = null;
    function Probe() { ctx = useMemory(); return <RNText>{String(ctx.lines?.length ?? '-')}</RNText>; }
    const store = memoryItemsStore(items);
    render(<CoachApiContext.Provider value={fake}><MemoryProvider store={store}><Probe /></MemoryProvider></CoachApiContext.Provider>);
    return { get: () => ctx!, store };
  }

  it('on launch, the phone’s older items move up to the server’s list and leave the phone', async () => {
    const fake = new FakeCoach({ known: [{ id: 'k1', text: 'Half pace 1:21', kind: null }] });
    const { get, store } = mount(fake, phone());
    await waitFor(() => expect(get().lines?.map((l) => l.text)).toEqual(['Half pace 1:21', 'Away 1 to 3 Dec', 'Parkrun Saturdays']));
    expect(get().lines?.map((l) => l.kind)).toEqual([null, 'travel', 'note']);
    expect(await store.list()).toEqual([]);
    expect(get().left).toEqual([]);
  });

  it('what doesn’t fit stays on the phone as left over, and Forget there removes it from the phone', async () => {
    const fake = new FakeCoach({ known: Array.from({ length: 12 }, (_, i) => ({ id: `k${i}`, text: `Line ${i}`, kind: null })) });
    const { get, store } = mount(fake, phone());
    await waitFor(() => expect(get().left.map((l) => [l.item.id, l.reason])).toEqual([['p1', 'full'], ['p2', 'full']]));
    await act(async () => { await get().forgetLeft('p1'); });
    expect(get().left.map((l) => l.item.id)).toEqual(['p2']);
    expect((await store.list()).map((i) => i.id)).toEqual(['p2']);
  });

  it('offline: nothing moves, the list is the failure (never an empty list), and the items wait on the phone', async () => {
    const fake = new FakeCoach({ memoryOffline: true });
    const { get, store } = mount(fake, phone());
    await waitFor(() => expect(get().failed).toBe(true));
    expect(get().lines).toBeNull();
    expect((await store.list()).map((i) => i.id)).toEqual(['p1', 'p2']);
    expect(get().left).toEqual([]);
  });

  it('adds a line by hand with its kind; a refusal says the server’s words; Clear memory clears it all', async () => {
    const fake = new FakeCoach();
    const { get } = mount(fake);
    await waitFor(() => expect(get().lines).toEqual([]));
    let said: unknown;
    await act(async () => { said = await get().add('injury', '  Left   achilles '); });
    expect(said).toEqual({ ok: true });
    expect(get().lines).toEqual([expect.objectContaining({ text: 'Left achilles', kind: 'injury' })]);
    await act(async () => { said = await get().add('note', 'left achilles'); });
    expect(said).toEqual({ ok: false, message: 'That line is already kept.', code: 'duplicate' });
    // Edited (Dec 22): new words, its kind kept unless another is picked; a line that says the same as another is refused.
    const id = get().lines![0].id;
    await act(async () => { said = await get().change(id, null, 'Left achilles, better now'); });
    expect(said).toEqual({ ok: true });
    expect(get().lines).toMatchObject([{ id, text: 'Left achilles, better now', kind: 'injury' }]);
    await act(async () => { await get().add('note', 'Mornings'); said = await get().change(id, 'note', 'mornings'); });
    expect(said).toEqual({ ok: false, message: 'That line is already kept.', code: 'duplicate' });
    await act(async () => { await get().clear(); });
    expect(get().lines).toEqual([]);
    expect(fake.known).toEqual([]);
  });

  it('draws headings by kind, Forget on every line (each named for its line), and the left-over group muted', async () => {
    const known = [{ id: 'k1', text: 'London · 3:15', kind: 'goal' as const }, { id: 'k2', text: 'Short answers', kind: 'tone' as const },
      { id: 'k3', text: 'Strides on Tuesdays', kind: null }];
    const left = [{ item: phone()[0], reason: 'full' as const }];
    const actions = { openPlan: jest.fn(), keep: jest.fn(), example: jest.fn(), edit: jest.fn(), forget: jest.fn(), forgetLeft: jest.fn(), add: jest.fn(), clear: jest.fn() };
    const { rerender } = await render(<ThemeProvider><MemoryView lines={known} failed={false} left={left} coach actions={actions} /></ThemeProvider>);
    expect(screen.getByTestId('memory-group-goal')).toHaveTextContent(/Goal/i);
    expect(screen.getByTestId('memory-group-none')).toHaveTextContent(/From your conversations/i);
    expect(screen.getByTestId('memory-left-full')).toHaveTextContent(/Not saved yet: over the 12-line limit/i);
    await fireEvent.press(screen.getByLabelText('Forget Goal: London · 3:15'));
    await fireEvent.press(screen.getByLabelText('Forget Travel, not saved yet: Away 1 to 3 Dec'));
    await fireEvent.press(screen.getByLabelText('Edit Goal: London · 3:15'));
    expect(actions.edit).toHaveBeenCalledWith('k1');
    expect(screen.queryByLabelText(/^Edit Travel, not saved yet/)).toBeNull();
    expect(actions.forget).toHaveBeenCalledWith('k1');
    expect(actions.forgetLeft).toHaveBeenCalledWith('p1');
    // From the plan (Dec 22): read only, changed in Plan; no plan and a failed read say so. An old injury line asks.
    expect(screen.getByTestId('memory-plan')).toHaveTextContent(/Reading your plan/);
    const old = [{ id: 'k4', text: 'Left knee', kind: 'injury' as const, savedAt: new Date(Number(localToday().slice(0, 4)), 0, 2, 12).getTime() / 1000, check: true }];
    const view = (plan: PlanKnown, these: KnownLine[]) => <ThemeProvider><MemoryView lines={these} failed={false} left={[]} plan={plan} coach actions={actions} /></ThemeProvider>;
    await rerender(view({ failed: false, rows: [{ key: 'goal', label: 'Goal', text: 'Spring half, Sun 28 Mar, no target set' }] }, old));
    expect(screen.getByLabelText('Goal: Spring half, Sun 28 Mar, no target set')).toBeTruthy();
    await fireEvent.press(screen.getByText('Change it in Plan'));
    expect(actions.openPlan).toHaveBeenCalled();
    expect(screen.getByText('Saved 2 Jan. Still the case?')).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('Yes, keep Injuries you mentioned: Left knee'));
    expect(actions.keep).toHaveBeenCalledWith(old[0]);
    await rerender(view({ failed: false, rows: [] }, []));
    expect(screen.getByTestId('memory-plan')).toHaveTextContent(/No plan yet.*Open Plan/);
    await fireEvent.press(screen.getByText('I can’t run on Fridays'));
    expect(actions.example).toHaveBeenCalledWith('days', 'I can’t run on Fridays');
    await rerender(view({ failed: true, rows: [] }, []));
    expect(screen.getByTestId('memory-plan')).toHaveTextContent(/Couldn’t read your plan just now/);
    // Coach off: Training preferences' words, no tone, no Clear memory; the plan's facts all the same.
    await rerender(<ThemeProvider><MemoryView lines={known} failed={false} left={left} coach={false} actions={actions} /></ThemeProvider>);
    expect(screen.queryByTestId('memory-group-tone')).toBeNull();
    expect(screen.getByTestId('memory-plan')).toBeTruthy();
    expect(screen.getByText('What you’ve added')).toBeTruthy();
    expect(screen.queryByTestId('memory-clear')).toBeNull();
    // The server unreachable: the failure, not an empty list.
    await rerender(<ThemeProvider><MemoryView lines={null} failed left={[]} coach actions={actions} /></ThemeProvider>);
    expect(screen.getByTestId('memory-failed')).toHaveTextContent(/Couldn’t load this just now/);
    expect(screen.queryByTestId('memory-empty')).toBeNull();
  });
});

describe(`Follow-up chips and the run's feel under the latest reply (Dec 18) on ${os}`, () => {
  const REVIEW: CoachMessage[] = [
    { id: '1', role: 'user', text: 'How did my run go?', status: 'sent', at: NOW - H, context: { kind: 'run', id: '42', label: 'About · Thu 26 · Easy 8 km' } },
    { id: '2', role: 'assistant', text: 'Easy 8 km at 5:31, heart rate 141, in your easy range.', status: 'done', at: NOW - H,
      followups: [{ kind: 'tomorrow', text: 'What should I do tomorrow?' }, { kind: 'next_key', text: 'What’s my next key session?' }, { kind: 'compare_week', text: 'Compare with last week' }],
      feelFor: { activity_id: 42, level: null, note: null } },
  ];
  it('chips and How did that feel? are drawn after the latest reply, as secondary pills, each a full target', async () => {
    const { toJSON } = await draw({ messages: REVIEW, latest: latestChips(REVIEW), cards: {} });
    expect(screen.getAllByTestId(/^followup-/).map((c) => c.props.testID)).toEqual(['followup-tomorrow', 'followup-next_key', 'followup-compare_week']);
    expect(screen.getByTestId('coach-feel')).toBeTruthy();
    expect(primaryFills(toJSON(), 'dark')).toBe(1); // Send stays the one main action
    for (const c of screen.getAllByTestId(/^followup-/)) expect(StyleSheet.flatten(c.props.style).minHeight).toBe(MIN_TOUCH);
    expect(toJSON()).toMatchSnapshot(`coach-followups-${os}`);
  });
  it('pressing a chip hands it to the screen with its kind', async () => {
    const { actions } = await draw({ messages: REVIEW, latest: latestChips(REVIEW), cards: {} });
    await fireEvent.press(screen.getByTestId('followup-next_key'));
    expect(actions.followup).toHaveBeenCalledWith({ kind: 'next_key', text: 'What’s my next key session?' });
  });
  it('only the latest reply has them: once the runner writes again, or while a reply streams, there are none', async () => {
    const after: CoachMessage[] = [...REVIEW, { id: '3', role: 'user', text: 'Thanks', status: 'sent', at: NOW }];
    expect(latestChips(after)).toBeNull();
    expect(latestChips([...REVIEW, { id: '9', role: 'action', text: 'Move it', status: 'pending', at: NOW }])?.id).toBe('2');
    await draw({ messages: REVIEW, latest: latestChips(REVIEW), streaming: true, cards: {} });
    expect(screen.queryByTestId('coach-followups')).toBeNull();
  });
});
