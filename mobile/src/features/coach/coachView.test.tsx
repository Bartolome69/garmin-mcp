// The Coach tab as drawn (design N08, plus the states CoachStreaming, CoachOffline, P1-Coach-confirm):
// one thread, dark only (this suite runs once per platform): the in-content header, replies as plain
// words with plain links, the bordered question bubble, plain thumbs, Send as the one accent fill,
// proposals as words and text links, and the states.
import { describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react-native';
import { Platform, StyleSheet, Text as RNText } from 'react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/calm';
import FIXTURE from '../watch/proposals.fixture.json';
import type { Proposal } from '../watch/model';
import { CoachView, type CardState, type CoachActions } from './CoachView';
import { setKeyboardForTests } from '../../ui/keyboard';
import { memoryItemsStore, type MemoryItem } from './memory';
import { MemoryProvider, useMemory, type MemoryContext } from './MemoryProvider';
import { MemoryView } from './MemoryView';
import { FakeCoach } from './fake';
import { CoachApiContext } from './source';
import { MIN_TOUCH } from '../../ui/Button';
import { threadRows, withLinks, type CoachMessage } from './model';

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
const SERVER_STARTERS = ['How did this week go?', 'I’m short on time tomorrow, adjust', 'Move my long run to Saturday',
  'Am I recovered enough for a hard session today?', 'What’s on my plan this weekend?'];

function draw({ messages = THREAD, offline = false, streaming = false, brand = true, starters = SHORT_STARTERS,
  showEarlier = false, authFailure = null as 'signedOut' | 'reconnect' | null, cards = { 6: { proposal: EASIER, canReview: true, batch: null } } as Record<string, CardState> } = {}) {
  const actions = Object.fromEntries(['send', 'sendAgain', 'retry', 'removeContext', 'feedback', 'review', 'decline', 'inPlan', 'resend', 'showEarlier',
    'editMemory', 'retryLoad', 'endSearch', 'clearFilter', 'openLink', 'newConversation', 'more', 'stop'].map((k) => [k, jest.fn()])) as unknown as CoachActions;
  return render(
    <ThemeProvider>
      <CoachView rows={threadRows(withLinks(messages), NOW, showEarlier)} empty={!messages.length} starters={starters}
        offline={offline} streaming={streaming} context={null} searching={false} query="" onQuery={() => {}} filter={null}
        cards={cards} brand={brand} actions={actions} loadFailed={null} authFailure={authFailure} />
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
const primaryFills = (t: unknown, _scheme: 'dark' | 'light') => nodes(t).filter((n) => StyleSheet.flatten(n.props.style)?.backgroundColor === colors.accent).length;

describe.each(['dark'] as const)(`The Coach on ${os}, %s`, (scheme) => {
  it('one thread: older days collapsed, today with its tags, a reply in words, a proposal as words and links', async () => {
    const { toJSON } = await draw({});
    expect(screen.getByTestId('coach-earlier').props.accessibilityLabel).toBe('Earlier · 2 messages since Wed. Show');
    expect(screen.getAllByTestId('context-tag').map((t) => t.props.accessibilityLabel)).toEqual(['From Today · Back off']);
    expect(screen.queryByTestId('chart-4')).toBeNull();
    expect(within(screen.getByTestId('proposal-6')).getByLabelText('FRI 27: 3 × 2 km at threshold, becomes Easy 6 km')).toBeTruthy();
    expect(toJSON()).toMatchSnapshot(`coach-${scheme}-${os}`);
  });
  it('one accent fill, Send (a pill), even with nothing typed; none behind a sheet; Review is a text link, never a fill', async () => {
    const { toJSON } = await draw({});
    expect(primaryFills(toJSON(), scheme)).toBe(1);
    const send = StyleSheet.flatten(screen.getByTestId('coach-send').props.style);
    expect([send.backgroundColor, send.borderRadius]).toEqual([colors.accent, 999]);
    expect(StyleSheet.flatten(screen.getByTestId('button-Review 1 watch change').props.style).backgroundColor).toBeUndefined();
    const behind = await draw({ brand: false });
    expect(primaryFills(behind.toJSON(), scheme)).toBe(0);
  });
  it('the header: the pilot label, the 28 title, "New conversation" (a secondary pill) and More, each a full target', async () => {
    const { actions } = await draw({});
    expect(screen.getByTestId('coach-pilot')).toHaveTextContent('Your training, in plain words');
    expect(screen.getByRole('header', { name: 'Coach' })).toBeTruthy();
    const pill = StyleSheet.flatten(screen.getByTestId('coach-new').props.style);
    expect([pill.backgroundColor, pill.borderRadius, pill.minHeight >= MIN_TOUCH]).toEqual(['transparent', 999, true]);
    await fireEvent.press(screen.getByTestId('coach-new'));
    expect(actions.newConversation).toHaveBeenCalled();
    expect(screen.getByTestId('coach-more').props.accessibilityLabel).toBe('Conversation options');
    await fireEvent.press(screen.getByTestId('coach-more'));
    expect(actions.more).toHaveBeenCalled();
  });
});

describe(`Messages are words only on ${os}`, () => {
  it('a reply is plain text on the background: no card, no border, no source chips', async () => {
    await draw({ showEarlier: true });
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
    const { actions } = await draw({ showEarlier: true });
    const link = screen.getByTestId('coach-link-run-r');
    expect(within(link).getByText('See the run')).toBeTruthy();
    expect(link.props.accessibilityRole).toBe('button');
    expect(StyleSheet.flatten(link.props.style).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
    await fireEvent.press(link);
    expect(actions.openLink).toHaveBeenCalledWith({ kind: 'run', id: 'r', label: 'See the run' });
    // A reply to an untagged question has none.
    expect(screen.queryByTestId('reply-links-4')).toBeNull();
    const own: CoachMessage[] = [THREAD[0], { ...THREAD[1], links: [{ kind: 'session', id: 's1', label: 'See tomorrow’s session' }] }];
    await draw({ messages: own, showEarlier: true, cards: {} });
    expect(within(screen.getByTestId('coach-link-session-s1')).getByText('See tomorrow’s session')).toBeTruthy();
    expect(screen.queryByTestId('coach-link-run-r')).toBeNull();
  });
  it('thumbs are plain 44 pt icons, no ring', async () => {
    await draw({ showEarlier: true });
    const up = within(screen.getByTestId('coach-reply-4')).getByTestId('thumb-up');
    const s = StyleSheet.flatten(up.props.style);
    expect([s.width >= MIN_TOUCH, s.height >= MIN_TOUCH, s.borderWidth]).toEqual([true, true, undefined]);
    expect(up.props.accessibilityState).toEqual({ selected: true });
  });
});

// Dec 4: a thumbs-down offers "What was wrong?", which can be skipped; the words go with the reply's id.
describe(`A thumbs-down on ${os}`, () => {
  const reply = () => within(screen.getByTestId('coach-reply-4'));
  it('sends the thumb at once, then offers the box; there is no box before it', async () => {
    const { actions } = await draw({ showEarlier: true });
    expect(screen.queryByTestId('reason-input')).toBeNull();
    await fireEvent.press(reply().getByTestId('thumb-down'));
    expect(actions.feedback).toHaveBeenCalledWith('4', 'down');
    expect(reply().getByText('What was wrong?')).toBeTruthy();
    expect(screen.getByTestId('reason-input').props.maxLength).toBe(1000);
  });
  it('Skip closes it and sends nothing more', async () => {
    const { actions } = await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    await fireEvent.press(screen.getByTestId('reason-skip'));
    expect(screen.queryByTestId('reason-input')).toBeNull();
    expect(actions.feedback).toHaveBeenCalledTimes(1);
  });
  it('offers four reason chips, none chosen, and the note box under them', async () => {
    await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    for (const [code, label] of [['wrong', 'Wrong'], ['too_generic', 'Too generic'], ['too_long', 'Too long'], ['didnt_answer', 'Didn’t answer']]) {
      const chip = screen.getByTestId(`reason-chip-${code}`);
      expect(chip.props.accessibilityLabel).toBe(label);
      expect(chip.props.accessibilityState).toEqual({ selected: false });
      expect(StyleSheet.flatten(chip.props.style).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
    }
    expect(screen.getByTestId('reason-input').props.placeholder).toBe('Anything to add?');
  });
  it('a chip is a single choice: the next one replaces it, the same one again clears it', async () => {
    await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    const selected = () => ['wrong', 'too_generic', 'too_long', 'didnt_answer']
      .filter((c) => screen.getByTestId(`reason-chip-${c}`).props.accessibilityState.selected);
    await fireEvent.press(screen.getByTestId('reason-chip-wrong'));
    expect(selected()).toEqual(['wrong']);
    await fireEvent.press(screen.getByTestId('reason-chip-too_long'));
    expect(selected()).toEqual(['too_long']);
    await fireEvent.press(screen.getByTestId('reason-chip-too_long'));
    expect(selected()).toEqual([]);
  });
  it('Send needs a chip or some words', async () => {
    await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    const off = () => { const s = screen.getByTestId('reason-send'); return !!(s.props.accessibilityState?.disabled ?? s.props.disabled); };
    expect(off()).toBe(true);
    await fireEvent.press(screen.getByTestId('reason-chip-wrong'));
    expect(off()).toBe(false);
    await fireEvent.press(screen.getByTestId('reason-chip-wrong'));
    expect(off()).toBe(true);
    await fireEvent.changeText(screen.getByTestId('reason-input'), '   ');
    expect(off()).toBe(true);
    await fireEvent.changeText(screen.getByTestId('reason-input'), 'x');
    expect(off()).toBe(false);
  });
  it('a chip and some words go with the reply together, and it says thanks', async () => {
    const { actions } = await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    await fireEvent.press(screen.getByTestId('reason-chip-too_generic'));
    await fireEvent.changeText(screen.getByTestId('reason-input'), '  It ignored my knee  ');
    await fireEvent.press(screen.getByTestId('reason-send'));
    expect(actions.feedback).toHaveBeenLastCalledWith('4', 'down', { reason: 'too_generic', note: 'It ignored my knee' });
    expect(screen.queryByTestId('reason-input')).toBeNull();
    expect(screen.getByTestId('reason-thanks')).toBeTruthy();
  });
  it('only a chip sends just the reason', async () => {
    const { actions } = await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    await fireEvent.press(screen.getByTestId('reason-chip-didnt_answer'));
    await fireEvent.press(screen.getByTestId('reason-send'));
    expect(actions.feedback).toHaveBeenLastCalledWith('4', 'down', { reason: 'didnt_answer' });
  });
  it('only words send just the note', async () => {
    const { actions } = await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    await fireEvent.changeText(screen.getByTestId('reason-input'), 'Too much about my sleep');
    await fireEvent.press(screen.getByTestId('reason-send'));
    expect(actions.feedback).toHaveBeenLastCalledWith('4', 'down', { note: 'Too much about my sleep' });
  });
  it('Skip with a chip chosen and words typed still sends nothing, and opening again starts clean', async () => {
    const { actions } = await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    await fireEvent.press(screen.getByTestId('reason-chip-wrong'));
    await fireEvent.changeText(screen.getByTestId('reason-input'), 'half a thought');
    await fireEvent.press(screen.getByTestId('reason-skip'));
    expect(actions.feedback).toHaveBeenCalledTimes(1);
    await fireEvent.press(reply().getByTestId('thumb-down'));
    expect(screen.getByTestId('reason-chip-wrong').props.accessibilityState).toEqual({ selected: false });
    expect(screen.getByTestId('reason-input').props.value).toBe('');
  });
  it('a thumbs-up closes an open box', async () => {
    const { actions } = await draw({ showEarlier: true });
    await fireEvent.press(reply().getByTestId('thumb-down'));
    await fireEvent.press(reply().getByTestId('thumb-up'));
    expect(screen.queryByTestId('reason-input')).toBeNull();
    expect(actions.feedback).toHaveBeenLastCalledWith('4', 'up');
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
  it('Show opens the earlier days', async () => {
    const { actions } = await draw();
    await fireEvent.press(screen.getByTestId('coach-earlier'));
    expect(actions.showEarlier).toHaveBeenCalled();
    await draw({ showEarlier: true });
    expect(screen.getAllByTestId('coach-day').map((d) => d.props.children)).toEqual(['Wed 25 · 17:00', 'Today · 07:00']);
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
  it('streaming: the reply so far, what the coach is reading, no links or thumbs yet, Stop (the accent) in place of Send', async () => {
    const { actions } = await draw({ streaming: true, messages: [...THREAD, { id: 'local:0:reply', role: 'assistant', text: 'HRV has been under your range', status: 'streaming', at: NOW, working: 'Checking readiness' }] });
    expect(screen.getByTestId('streaming').props.accessibilityLabel).toBe('Checking readiness');
    expect(screen.queryByTestId('reply-links-local:0:reply')).toBeNull();
    expect(screen.queryByTestId('coach-send')).toBeNull();
    expect(StyleSheet.flatten(screen.getByTestId('coach-stop').props.style).backgroundColor).toBe(colors.accent);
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
    await act(async () => { await get().clear(); });
    expect(get().lines).toEqual([]);
    expect(fake.known).toEqual([]);
  });

  it('draws headings by kind, Forget on every line (each named for its line), and the left-over group muted', async () => {
    const known = [{ id: 'k1', text: 'London · 3:15', kind: 'goal' as const }, { id: 'k2', text: 'Short answers', kind: 'tone' as const },
      { id: 'k3', text: 'Strides on Tuesdays', kind: null }];
    const left = [{ item: phone()[0], reason: 'full' as const }];
    const actions = { forget: jest.fn(), forgetLeft: jest.fn(), add: jest.fn(), clear: jest.fn() };
    const { rerender } = await render(<ThemeProvider><MemoryView lines={known} failed={false} left={left} coach actions={actions} /></ThemeProvider>);
    expect(screen.getByTestId('memory-group-goal')).toHaveTextContent(/Goal/i);
    expect(screen.getByTestId('memory-group-none')).toHaveTextContent(/From your conversations/i);
    expect(screen.getByTestId('memory-left-full')).toHaveTextContent(/Not saved yet: over the 12-line limit/i);
    await fireEvent.press(screen.getByLabelText('Forget Goal: London · 3:15'));
    await fireEvent.press(screen.getByLabelText('Forget Travel, not saved yet: Away 1 to 3 Dec'));
    expect(actions.forget).toHaveBeenCalledWith('k1');
    expect(actions.forgetLeft).toHaveBeenCalledWith('p1');
    // Coach off: Training preferences' words, no tone, no Clear memory.
    await rerender(<ThemeProvider><MemoryView lines={known} failed={false} left={left} coach={false} actions={actions} /></ThemeProvider>);
    expect(screen.queryByTestId('memory-group-tone')).toBeNull();
    expect(screen.queryByTestId('memory-clear')).toBeNull();
    // The server unreachable: the failure, not an empty list.
    await rerender(<ThemeProvider><MemoryView lines={null} failed left={[]} coach actions={actions} /></ThemeProvider>);
    expect(screen.getByTestId('memory-failed')).toHaveTextContent(/Couldn’t load this just now/);
    expect(screen.queryByTestId('memory-empty')).toBeNull();
  });
});
