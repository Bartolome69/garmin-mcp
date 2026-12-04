// Today (design brief, N01 and N02), rendered from its view model on iOS and on Android (this suite runs once per
// platform), dark only, Coach off and on, at 100% and 200%.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { Platform, StyleSheet } from 'react-native';

import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/calm';
import { accentButtons, redMarks, smallTargets } from '../../testing/a11y';
import { setWindow } from '../../testing/screens';
import { PERSONA_TODAY, PERSONA_TODAY_COACH, PERSONA_TODAY_FULL, PERSONA_TODAY_OFF } from '../../testing/persona/today';
import { sampleFill, samplePlan } from '../sample/plan';
import { sampleToday, weekSummary } from '../sample/today';
import { columnSignals, kickerText, nextLabel, numbersOf, type TodayVM } from './model';
import { OptionsSheet, optionsFor, ReadinessSheet, SAME_EITHER_WAY, FIXED_RULES } from './Sheets';
import { TodayView, type TodayActions } from './TodayView';

const os = Platform.OS;
const actions = (): TodayActions => ({
  signal: jest.fn(), options: jest.fn(), how: jest.fn(), move: jest.fn(),
  openSession: jest.fn(), refresh: jest.fn(), fillWeek: jest.fn(), share: jest.fn(), openRun: jest.fn(), openPlanned: jest.fn(),
});

async function draw(vm: TodayVM, { coach = false, brand = true, fontScale = 1, a = actions() } = {}) {
  const utils = await render(
    <ThemeProvider>
      <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: coach }}>
        <TodayView vm={vm} coach={coach} brand={brand} fontScale={fontScale} fresh={{ stale: false, label: '07:02' }}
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

/** Every element filled with the danger colour: none on Today (red is for destructive actions only). */
const dangerFills = (tree: unknown) => nodes(tree).filter((n) => StyleSheet.flatten(n.props.style)?.backgroundColor === colors.dangerFill).length;
/** Every element filled with the accent colour: at most one per screen. */
const accentFills = (tree: unknown) => nodes(tree).filter((n) => StyleSheet.flatten(n.props.style)?.backgroundColor === colors.accent).length;

// A day with nothing below usual: the server recommends {kind: 'as_planned'}. The persona's own day is a back-off day.
const PUSH_DAY: TodayVM = { ...PERSONA_TODAY, readiness: { ...PERSONA_TODAY.readiness, decision: 'push', word: 'Push',
  recommended: { kind: 'as_planned', label: 'Go as planned' } } };

/** The words a runner reads, in order. */
function texts(tree: unknown): string[] {
  return nodes(tree).filter((n) => n.type === 'Text')
    .flatMap((n) => (n.children ?? []).filter((c): c is string => typeof c === 'string' && c.trim() !== ''));
}
const order = (tree: unknown) => nodes(tree).map((n) => n.props?.testID).filter(Boolean) as string[];

describe(`Today on ${os}`, () => {
  it('draws the header, the next session, readiness and the week, in that order', async () => {
    const { toJSON } = await draw(PERSONA_TODAY_FULL);
    expect(screen.getByTestId('kicker')).toHaveTextContent(kickerText(['Sat 28 Nov', 'Week 4 of 25', 'Base']));
    expect(screen.getByText('London in 148 days')).toBeTruthy();
    expect(screen.getByTestId('watch-name')).toHaveTextContent('Garmin Forerunner 265');
    expect(screen.getByTestId('next-label')).toHaveTextContent('Next · Tomorrow');
    expect(screen.getByText('Long run 24 km')).toBeTruthy();
    expect(screen.getByLabelText('On your watch · 20:14')).toBeTruthy();
    expect(screen.getByTestId('readiness-heading')).toHaveTextContent('Readiness');
    expect(screen.getByText('from Garmin')).toBeTruthy();
    expect(screen.getByTestId('week-heading')).toHaveTextContent('This week');
    const ids = order(toJSON());
    const at = (id: string) => ids.indexOf(id);
    expect([at('today-header'), at('done-today'), at('session-card'), at('readiness'), at('week')].every((v, i, a) => v >= 0 && (i === 0 || v > a[i - 1]))).toBe(true);
  });

  it('the watch name is left out when the server doesn\'t name the watch, never invented', async () => {
    await draw(PERSONA_TODAY);
    expect(screen.queryByTestId('watch-name')).toBeNull();
  });

  it('"See the session" is the one primary (the accent, never red), and gives up its fill behind an open sheet', async () => {
    for (const vm of [PERSONA_TODAY, PUSH_DAY, PERSONA_TODAY_FULL]) {
      const { toJSON } = await draw(vm);
      expect(accentButtons(toJSON())).toBe(1);
      expect(accentFills(toJSON())).toBe(1);
      expect(dangerFills(toJSON())).toBe(0);
      expect(redMarks(toJSON())).toEqual([]);
      expect(StyleSheet.flatten(screen.getByTestId('button-See the session').props.style).backgroundColor).toBe(colors.accent);
      // "Go as planned" and "Make it easier" moved to the Not feeling 100% sheet.
      expect(screen.queryByTestId('button-Go as planned')).toBeNull();
      expect(screen.queryByTestId('button-Make it easier')).toBeNull();
      await screen.unmount();
    }
    const behind = await draw(PUSH_DAY, { brand: false });
    expect(accentButtons(behind.toJSON())).toBe(0);
  });

  it('"Not feeling 100%" and "Move" are secondary outlines, side by side', async () => {
    const quiet = { ...PERSONA_TODAY, session: { ...PERSONA_TODAY.session!, not100: { prominent: false } } };
    await draw(quiet);
    for (const label of ['Not feeling 100%', 'Move']) {
      const s = StyleSheet.flatten(screen.getByTestId(`button-${label}`).props.style);
      expect(s.backgroundColor).toBe('transparent');
      expect(s.borderColor).toBe(colors.muted);
    }
  });

  // The web app's Not feeling 100% (ported): only when the server offers it; it stands out on a back-off day (the warning
  // colour and its icon, never a fill), and a change Garmin refused stays on the card with Retry and Dismiss.
  it('"Not feeling 100%" stands out on a back-off day without a fill, and is absent when the server does not offer it', async () => {
    await draw(PERSONA_TODAY);
    const b = screen.getByTestId('button-Not feeling 100%');
    expect(StyleSheet.flatten(b.props.style).borderColor).toBe(colors.warn);
    expect(StyleSheet.flatten(b.props.style).backgroundColor).toBe('transparent');
    expect(b.props.accessibilityHint).toBe('Readiness says back off today');
    await screen.unmount();
    await draw({ ...PERSONA_TODAY, session: { ...PERSONA_TODAY.session!, not100: null } });
    expect(screen.queryByTestId('button-Not feeling 100%')).toBeNull();
    expect(screen.getByTestId('button-Move')).toBeTruthy();
  });

  it('a change Garmin refused: "Couldn’t update your watch" on the card, with Retry and Dismiss', async () => {
    const retry = jest.fn();
    const dismiss = jest.fn();
    await render(<ThemeProvider><TodayView vm={PERSONA_TODAY} brand fontScale={1} fresh={null} refreshing={false} error={null}
      not100Failed={{ label: 'Lighter run' }}
      actions={{ signal: jest.fn(), options: jest.fn(), how: jest.fn(), openSession: jest.fn(), refresh: jest.fn(), retryNot100: retry, dismissNot100: dismiss }} /></ThemeProvider>);
    const line = within(screen.getByTestId('not100-failed'));
    expect(line.getByText('Couldn’t update your watch')).toBeTruthy();
    expect(line.getByText('Lighter run didn’t reach Garmin, so nothing changed yet.')).toBeTruthy();
    await fireEvent.press(line.getByTestId('button-Retry'));
    await fireEvent.press(line.getByTestId('button-Dismiss'));
    expect([retry.mock.calls.length, dismiss.mock.calls.length]).toEqual([1, 1]);
  });

  it('each control does what it says: the title and See the session open it, Not feeling 100% the options, Move the move sheet', async () => {
    const { a } = await draw(PERSONA_TODAY);
    await fireEvent.press(screen.getByTestId('session-open'));
    await fireEvent.press(screen.getByTestId('button-See the session'));
    await fireEvent.press(screen.getByTestId('button-Not feeling 100%'));
    await fireEvent.press(screen.getByTestId('button-Move'));
    expect([a.openSession, a.options, a.move].map((f) => (f as jest.Mock).mock.calls.length)).toEqual([2, 1, 1]);
  });

  it('the title is 28 with a chevron and a 44 pt target', async () => {
    const { toJSON } = await draw(PERSONA_TODAY);
    const title = within(screen.getByTestId('session-open')).getByText('3 × 2 km at threshold');
    expect(StyleSheet.flatten(title.props.style).fontSize).toBe(28);
    expect(smallTargets(toJSON()).filter((s) => /session-open|See the session|Not feeling|Move/.test(s))).toEqual([]);
  });

  it("today's date is underlined 2 pt in the accent (the design brief), not red, not a ring and not a fill", async () => {
    await draw(PERSONA_TODAY);
    const today = within(screen.getByTestId('day-2026-11-27'));
    expect(StyleSheet.flatten(today.getByText('27').props.style).color).toBe(colors.text);
    const line = StyleSheet.flatten(today.getByTestId('today-date').props.style);
    expect(line).toMatchObject({ borderBottomWidth: 2, borderBottomColor: colors.accent });
    expect(line.borderWidth).toBeUndefined();
    expect(line.backgroundColor).toBeUndefined();
    expect(screen.getByTestId('day-2026-11-27').props.accessibilityLabel).toMatch(/, today$/);
  });
});

describe(`The next session's numbers on ${os}`, () => {
  it('shows the distance and time the server sends, with the bar\'s caption', async () => {
    await draw(PERSONA_TODAY_FULL);
    expect(screen.getByTestId('session-km')).toHaveTextContent(/^24 kmTotal$/);
    expect(screen.getByTestId('session-km').props.accessibilityLabel).toBe('Total 24 kilometres');
    expect(screen.getByTestId('session-minutes')).toHaveTextContent(/^~126 minTime$/);
    expect(screen.getByTestId('session-minutes').props.accessibilityLabel).toBe('Time about 126 minutes');
    expect(within(screen.getByTestId('workout-bar')).getByText('24 km')).toBeTruthy();
    expect(screen.queryByTestId('session-meta')).toBeNull();
  });
  it('an older server (no distance or time): its line of numbers, as sent, never parsed', async () => {
    await draw(PERSONA_TODAY);
    expect(screen.queryByTestId('session-stats')).toBeNull();
    expect(screen.getByTestId('session-meta')).toHaveTextContent(PERSONA_TODAY.session!.meta);
  });
  it('the label says Today, Tomorrow or the weekday', () => {
    expect(nextLabel({ date: '2026-11-27' }, '2026-11-27')).toBe('Next · Today');
    expect(nextLabel({ date: '2026-11-28' }, '2026-11-27')).toBe('Next · Tomorrow');
    expect(nextLabel({ date: '2026-12-01' }, '2026-11-27')).toBe('Next · Tue');
    expect(nextLabel({ date: '2027-01-01' }, '2026-12-31')).toBe('Next · Tomorrow');
  });
});

describe(`Done today on ${os}`, () => {
  it('on target: a row card with a green check, the time, the run and its numbers; it opens the run', async () => {
    const { a } = await draw(PERSONA_TODAY_FULL);
    const card = screen.getByTestId('done-today');
    expect(card.props.accessibilityRole).toBe('button');
    expect(card.props.accessibilityLabel).toBe('Done today, 07:15. Easy 6 km, 6.1 km at 5:31 /km. on target');
    expect(within(card).getByText('Done today · 07:15')).toBeTruthy();
    expect(within(card).getByText('Easy 6 km · 6.1 km at 5:31 /km')).toBeTruthy();
    expect(StyleSheet.flatten(within(card).getByTestId('done-mark-on', { includeHiddenElements: true }).props.style).backgroundColor).toBe(colors.good);
    expect(within(card).queryByTestId('done-note')).toBeNull();
    await fireEvent.press(card);
    expect(a.openRun).toHaveBeenCalledWith('2026-11-28-easy');
  });
  it('slightly off: an amber up arrow and an amber line that starts with its word', async () => {
    const { toJSON } = await draw(PERSONA_TODAY_OFF);
    const card = screen.getByTestId('done-today');
    expect(StyleSheet.flatten(within(card).getByTestId('done-mark-off', { includeHiddenElements: true }).props.style).backgroundColor).toBe(colors.warn);
    const note = within(card).getByTestId('done-note');
    expect(note).toHaveTextContent('Slightly off · quicker than easy, HR above the easy range');
    expect(StyleSheet.flatten(note.props.style).color).toBe(colors.warn);
    expect(card.props.accessibilityLabel).toMatch(/slightly off, quicker than easy, HR above the easy range$/);
    expect(smallTargets(toJSON()).filter((s) => s.startsWith('done-today'))).toEqual([]);
  });
  it('is not there when the server sends no run for today', async () => {
    await draw(PERSONA_TODAY);
    expect(screen.queryByTestId('done-today')).toBeNull();
  });
});

describe(`Readiness on ${os}`, () => {
  it('three columns: Garmin\'s number with the decision word, Sleep with its score, Resting HR when sent', async () => {
    await draw(PERSONA_TODAY_FULL);
    const col = (k: string) => within(screen.getByTestId(`signal-${k}`));
    expect(col('readiness').getByText('26')).toBeTruthy();
    expect(StyleSheet.flatten(col('readiness').getByText('Back off').props.style).color).toBe(colors.warn);
    expect(col('sleep').getByText('Score 58')).toBeTruthy();
    expect(col('rhr').getByText('Resting HR')).toBeTruthy();
    expect(col('rhr').getByText('Steady this week')).toBeTruthy();
    expect(screen.queryByTestId('signal-hrv')).toBeNull();
    expect(screen.getByTestId('signal-readiness').props.accessibilityLabel).toBe('Garmin readiness 26, Back off. 2 of 3 below usual');
  });
  it('without Resting HR or a sleep score: HRV and the sleep note, never an invented number', async () => {
    await draw(PERSONA_TODAY);
    expect(within(screen.getByTestId('signal-sleep')).getByText('2h under')).toBeTruthy();
    expect(within(screen.getByTestId('signal-hrv')).getByText('below range')).toBeTruthy();
    expect(screen.queryByTestId('signal-rhr')).toBeNull();
    expect(columnSignals({ ...PERSONA_TODAY.readiness, signals: PERSONA_TODAY.readiness.signals.filter((s) => s.key !== 'hrv') }).third?.key).toBe('load');
  });
  it('each column is a 44 pt button: the readiness column opens how it works, a signal its own reasons', async () => {
    const { a, toJSON } = await draw(PERSONA_TODAY);
    await fireEvent.press(screen.getByTestId('signal-readiness'));
    await fireEvent.press(screen.getByTestId('signal-hrv'));
    expect(a.how).toHaveBeenCalledTimes(1);
    expect(a.signal).toHaveBeenCalledWith('hrv');
    expect(smallTargets(toJSON()).filter((s) => s.startsWith('signal-'))).toEqual([]);
  });
});

describe(`This week on ${os}`, () => {
  it('"This week" in 20, the km done of planned, and the server\'s line under the strip', async () => {
    await draw(PERSONA_TODAY_FULL);
    expect(StyleSheet.flatten(screen.getByTestId('week-heading').props.style).fontSize).toBe(20);
    expect(screen.getByTestId('week-km')).toHaveTextContent('34 of 54 km');
    expect(screen.getByTestId('today-week-summary')).toHaveTextContent('Two hard days and a long run on Sunday. Rest on Monday.');
  });
  it('no line when the server sends none; "active weeks" is gone', async () => {
    await draw(PERSONA_TODAY);
    expect(screen.queryByTestId('today-week-summary')).toBeNull();
    expect(screen.queryByText(/active weeks/)).toBeNull();
  });
  it('the sample\'s line is said from its days', () => {
    const d = PERSONA_TODAY.week.days;
    expect(weekSummary(d)).toBe('Two hard days and a long run on Sunday. Rest on Monday.');
  });
});

describe(`Large text on ${os}`, () => {
  afterEach(() => { setWindow(); });
  const basis = () => PERSONA_TODAY.week.days.map((d) => StyleSheet.flatten(screen.getByTestId(`day-${d.date}`).props.style).flexBasis);
  it('the week strip is seven in a row, and four and three when the text is large (a word like "Tempo" must fit its day)', async () => {
    await draw(PERSONA_TODAY);
    expect(basis()).toEqual(Array(7).fill(44));
    await screen.unmount();
    setWindow({ fontScale: 2 });
    await draw(PERSONA_TODAY, { fontScale: 2 });
    expect(basis()).toEqual(Array(7).fill('24%'));
  });
  it('no day label is cut to one line', async () => {
    await draw(PERSONA_TODAY);
    const words = PERSONA_TODAY.week.days.map((d) => within(screen.getByTestId(`day-${d.date}`)).getAllByText(/\S/));
    expect(words.length).toBe(7);
    for (const t of words.flat()) expect(t.props.numberOfLines).toBeUndefined();
  });
});

describe(`A day with nothing planned on ${os}`, () => {
  it('no session card buttons and no primary: the rest-day card instead', async () => {
    const { toJSON } = await draw({ ...PUSH_DAY, session: null });
    expect(screen.queryByTestId('button-See the session')).toBeNull();
    expect(screen.queryByTestId('button-Not feeling 100%')).toBeNull();
    expect(screen.getByText('Rest day')).toBeTruthy();
    expect(accentButtons(toJSON())).toBe(0);
  });
});

describe(`Coach on and off on ${os}`, () => {
  it('Today reads the same with the Coach on or off: its line and "Ask why" are in the readiness sheet', async () => {
    const off = texts((await draw(PERSONA_TODAY_COACH, { coach: false })).toJSON());
    const on = texts((await draw(PERSONA_TODAY_COACH, { coach: true })).toJSON());
    expect(on).toEqual(off);
    expect(off.join(' ')).not.toMatch(/coach|ask why/i);
  });
  it('every number is identical with the Coach on or off', async () => {
    expect(numbersOf(PERSONA_TODAY_COACH)).toEqual(numbersOf(PERSONA_TODAY));
  });
});

describe(`Today at 200% text on ${os}`, () => {
  it('stacks the readiness columns and the session\'s secondary buttons, keeps one primary', async () => {
    const { toJSON } = await draw(PERSONA_TODAY_FULL, { coach: true, fontScale: 2 });
    expect(StyleSheet.flatten(screen.getByTestId('signals').props.style).flexDirection).toBe('column');
    expect(accentButtons(toJSON())).toBe(1);
    expect(toJSON()).toMatchSnapshot(`today-200-${os}`);
  });
  it('the kicker only wraps between phrases', async () => {
    expect(kickerText(['Fri 27 Nov', 'Week 4 of 25', 'Base']).replace(/\u00a0/g, ' ')).toBe('Fri 27 Nov · Week 4 of 25 · Base');
    expect(kickerText(['Week 4 of 25'])).not.toContain(' ');
  });
  it('every text scales up to 200% and no further', async () => {
    const { toJSON } = await draw(PERSONA_TODAY_FULL, { fontScale: 2 });
    const caps = nodes(toJSON()).filter((n) => n.type === 'Text').map((n) => n.props.maxFontSizeMultiplier).filter((m) => m !== undefined);
    expect(caps.every((m: number) => m <= 2 && m >= 1)).toBe(true);
    for (const n of nodes(toJSON()).filter((x) => x.type === 'Text')) expect(n.props.numberOfLines).toBeUndefined();
  });
});

describe(`Today's sheets on ${os}`, () => {
  const hrv = PERSONA_TODAY.readiness.signals[1];
  it('reasons: the signal, its 14 nights against your range, how it works, the same-either-way line', async () => {
    const done = jest.fn();
    await render(<ThemeProvider><ReadinessSheet signal={hrv} onDone={done} /></ThemeProvider>);
    expect(screen.getByText('HRV · 49 ms')).toBeTruthy();
    expect(screen.getByText('Below your range')).toBeTruthy();
    expect(screen.getByLabelText(/HRV over the last 14 nights\. Your range 54–66 ms\. Last night 49 · below\./)).toBeTruthy();
    expect(screen.getByText('How it works')).toBeTruthy();
    for (const [when, word] of [['2 or 3 signals below usual', 'Back off'], ['1 signal below usual', 'Hold'], ['None below, load in range', 'Push']]) {
      expect(screen.getByText(when)).toBeTruthy();
      expect(screen.getByText(word)).toBeTruthy();
    }
    expect(screen.getByText(SAME_EITHER_WAY)).toBeTruthy();
    await render(<ThemeProvider><ReadinessSheet signal={hrv} coach={false} onDone={done} /></ThemeProvider>);
    expect(screen.queryByText(SAME_EITHER_WAY)).toBeNull();
    expect(screen.getByText(FIXED_RULES)).toBeTruthy();
    await fireEvent.press(screen.getByTestId('button-Done'));
    expect(done).toHaveBeenCalled();
  });

  it.each([['back off', PERSONA_TODAY], ['push', PUSH_DAY]] as const)('on a %s day the ring is neutral and the word keeps the decision’s colour', async (_n, vm) => {
    await render(<ThemeProvider><ReadinessSheet signal={hrv} readiness={vm.readiness} onDone={jest.fn()} /></ThemeProvider>);
    const ring = screen.getByTestId('readiness-ring');
    expect(StyleSheet.flatten(ring.props.style).borderColor).toBe(colors.muted);
    expect(StyleSheet.flatten(within(ring).getByText(String(vm.readiness.garminScore)).props.style).color).toBe(colors.text);
    expect(StyleSheet.flatten(screen.getByTestId('readiness-word').props.style).color).toBe(colors[vm.readiness.decision === 'push' ? 'good' : 'warn']);
    expect(screen.getByText(`Garmin readiness ${vm.readiness.garminScore} · 2 of 3 below usual`)).toBeTruthy();
  });

  it('with the Coach on: its line in full (never clamped) and "Ask why"; with it off, neither', async () => {
    const ask = jest.fn();
    await render(<ThemeProvider><ReadinessSheet signal={hrv} readiness={PERSONA_TODAY_COACH.readiness} coach onAskWhy={ask} onDone={jest.fn()} /></ThemeProvider>);
    expect(screen.getByTestId('coach-line')).toHaveTextContent(PERSONA_TODAY_COACH.readiness.coachLine!);
    expect(screen.getByTestId('coach-line').props.numberOfLines).toBeUndefined();
    await fireEvent.press(screen.getByTestId('ask-why'));
    expect(ask).toHaveBeenCalled();
    await render(<ThemeProvider><ReadinessSheet signal={hrv} readiness={PERSONA_TODAY_COACH.readiness} coach={false} onAskWhy={ask} onDone={jest.fn()} /></ThemeProvider>);
    expect(screen.queryByTestId('coach-line')).toBeNull();
    expect(screen.queryByTestId('ask-why')).toBeNull();
  });

  it('"Done" is a secondary button: no accent fill in the sheet', async () => {
    const { toJSON } = await render(<ThemeProvider><ReadinessSheet signal={hrv} onDone={jest.fn()} /></ThemeProvider>);
    expect(accentFills(toJSON())).toBe(0);
  });

  it('Not feeling 100%: on a back-off day "Make it easier" is the one primary, then swap a day and rest and recover (which counts)', async () => {
    const choose = jest.fn();
    const { toJSON } = await render(<ThemeProvider><OptionsSheet options={PERSONA_TODAY.options} recommended={PERSONA_TODAY.readiness.recommended}
      onChoose={choose} onCancel={jest.fn()} /></ThemeProvider>);
    expect(screen.getByText('Not feeling 100%?')).toBeTruthy();
    expect(StyleSheet.flatten(screen.getByTestId('button-Make it easier').props.style).backgroundColor).toBe(colors.accent);
    expect(accentButtons(toJSON())).toBe(1);
    expect(screen.getByText('Go as planned')).toBeTruthy();
    expect(screen.getByText('Swap a day')).toBeTruthy();
    expect(screen.getByText('Counts toward your active week')).toBeTruthy();
    expect(screen.getByText('Any change to the watch is confirmed first.')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('button-Make it easier'));
    expect(choose).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'easier' }));
    await fireEvent.press(screen.getByTestId('option-rest'));
    expect(choose).toHaveBeenLastCalledWith(PERSONA_TODAY.options[2]);
  });

  it('on a push day "Go as planned" is the primary and nothing offers an easier day; with nothing planned, no primary', () => {
    const push = optionsFor(PUSH_DAY.options, PUSH_DAY.readiness.recommended);
    expect(push.primary?.kind).toBe('as_planned');
    expect(push.rest.map((o) => o.kind)).toEqual(['swap', 'rest']);
    const back = optionsFor(PERSONA_TODAY.options, PERSONA_TODAY.readiness.recommended);
    expect([back.primary?.kind, ...back.rest.map((o) => o.kind)]).toEqual(['easier', 'as_planned', 'swap', 'rest']);
    expect(optionsFor(PERSONA_TODAY.options, null).primary).toBeNull();
  });
});

describe(`Your plan starts later, on ${os}`, () => {
  const fill = sampleFill(samplePlan('2026-11-30'));
  const LATER: TodayVM = { ...sampleToday('2026-11-30', false) };

  it('says when the plan starts, that nothing is planned before then, and offers this week', async () => {
    expect(LATER.planStart!.fill.length).toBeGreaterThan(0);
    const { a } = await draw(LATER);
    const card = within(screen.getByTestId('plan-start'));
    expect(card.getByText('Your plan starts Mon 7 Dec')).toBeTruthy();
    expect(card.getByText('Nothing is planned before then.')).toBeTruthy();
    expect(screen.queryByText('Rest day')).toBeNull();
    expect(screen.queryByTestId('session-card')).toBeNull();
    expect(screen.getByText('Week 1 starts Mon 7 Dec')).toBeTruthy();
    await fireEvent.press(card.getByTestId('button-Fill this week'));
    expect(a.fillWeek).toHaveBeenCalledTimes(1);
  });

  it('with no sessions to offer it only says when', async () => {
    await draw({ ...LATER, planStart: { ...LATER.planStart!, fill: [] } });
    expect(screen.getByText('Your plan starts Mon 7 Dec')).toBeTruthy();
    expect(screen.queryByTestId('button-Fill this week')).toBeNull();
  });

  it('with nothing planned today there is no primary: the offer is secondary', async () => {
    const { toJSON } = await draw(LATER);
    expect(screen.queryByTestId('button-See the session')).toBeNull();
    expect(accentButtons(toJSON())).toBe(0);
  });

  it('with a session from before the plan, "See the session" stays the one primary and Fill this week is not one', async () => {
    const { toJSON } = await draw({ ...LATER, session: PUSH_DAY.session });
    expect(accentButtons(toJSON())).toBe(1);
    expect(StyleSheet.flatten(within(screen.getByTestId('plan-start')).getByTestId('button-Fill this week').props.style).backgroundColor).toBe('transparent');
  });

  it('an older server\'s day (no plan object, no planStart) is drawn as it always was', async () => {
    const { planStart: _planStart, plan: _plan, ...older } = LATER;
    await draw({ ...older, session: null } as TodayVM);
    expect(screen.queryByTestId('plan-start')).toBeNull();
    expect(screen.getByText('Rest day')).toBeTruthy();
    expect(fill.length).toBeGreaterThan(0);
  });
});

describe(`The sample's morning run on ${os}`, () => {
  it('on an easy day of the plan the easy run is done this morning, on target, and the next session is the next planned day', () => {
    // Mon 18 Jan 2027: an easy day (the sample plan), Tuesday's tempo next.
    const vm = sampleToday('2027-01-18', false);
    expect(vm.done).toMatchObject({ runId: '2027-01-18-morning', status: 'on_target' });
    expect(vm.session?.date).toBe('2027-01-19');
    expect(vm.week.days.find((d) => d.date === '2027-01-18')).toMatchObject({ status: 'done', runId: '2027-01-18-morning' });
    expect(vm.watch?.name).toBeTruthy();
  });
  it('on a hard day nothing is done yet: today\'s session is the next one', () => {
    const vm = sampleToday('2027-01-22', false);
    expect(vm.done).toBeUndefined();
    expect(vm.session?.date).toBe('2027-01-22');
    expect(vm.session?.km).toBeGreaterThan(0);
  });
});
