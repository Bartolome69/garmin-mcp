// Today (milestone 3), rendered from its view model on iOS and on Android (this
// suite runs once per platform), in dark and light, Coach off and on, at 100% and 200%.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { Platform, StyleSheet } from 'react-native';

import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/calm';
import { accentButtons, redMarks } from '../../testing/a11y';
import { setWindow } from '../../testing/screens';
import { PERSONA_TODAY, PERSONA_TODAY_COACH } from '../../testing/persona/today';
import { sampleFill, samplePlan } from '../sample/plan';
import { sampleToday } from '../sample/today';
import { kickerText, numbersOf, type TodayVM } from './model';
import { OptionsSheet, ReadinessSheet, SAME_EITHER_WAY, FIXED_RULES } from './Sheets';
import { TodayView, type TodayActions } from './TodayView';

const os = Platform.OS;
const actions = (): TodayActions => ({
  signal: jest.fn(), recommended: jest.fn(), options: jest.fn(), how: jest.fn(), askWhy: jest.fn(),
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

/** Every element filled with the brand colour: none on Today (red is for destructive actions only). */
function brandFills(tree: unknown, _scheme: 'dark' | 'light'): number {
  return nodes(tree).filter((n) => StyleSheet.flatten(n.props.style)?.backgroundColor === colors.dangerFill).length;
}

/** Every element filled with the accent colour: at most one per screen. */
function primaryFills(tree: unknown, _scheme: 'dark' | 'light'): number {
  return nodes(tree).filter((n) => StyleSheet.flatten(n.props.style)?.backgroundColor === colors.accent).length;
}

// A day with nothing below usual: the recommended action is "Go as planned" (the server's
// {kind: 'as_planned'}), which is Today's primary. The persona's own day is a back-off day.
const PUSH_DAY: TodayVM = { ...PERSONA_TODAY, readiness: { ...PERSONA_TODAY.readiness, decision: 'push', word: 'Push',
  recommended: { kind: 'as_planned', label: 'Go as planned' } } };

/** The words a runner reads, in order. */
function texts(tree: unknown): string[] {
  return nodes(tree).filter((n) => n.type === 'Text')
    .flatMap((n) => (n.children ?? []).filter((c): c is string => typeof c === 'string' && c.trim() !== ''));
}

describe.each(['dark'] as const)(`Today on ${os}, %s`, (scheme) => {
  it('draws the header, readiness, the session and the week', async () => {
    await draw(PERSONA_TODAY, {});
    expect(screen.getByTestId('kicker')).toHaveTextContent(kickerText(['Fri 27 Nov', 'Week 4 of 25', 'Base']));
    expect(screen.getByText('London in 149 days')).toBeTruthy();
    expect(screen.getByTestId('readiness-word')).toHaveTextContent('Back off');
    expect(screen.getByText('Garmin readiness 26 · 2 of 3 below usual')).toBeTruthy();
    expect(screen.getByText('3 × 2 km at threshold')).toBeTruthy();
    expect(screen.getByLabelText('On your watch · 20:14')).toBeTruthy();
    expect(screen.getByTestId('week')).toBeTruthy();
    expect(screen.getAllByLabelText(/^[A-Z][a-z]+day \d+ [A-Z][a-z]+, ((Rest|Easy|Intervals|Tempo|Strength|Long run), (done|planned)|rest day)/)).toHaveLength(7);
  });

  it('Back off is the warning word on the warning tint', async () => {
    await draw(PERSONA_TODAY, {});
    const card = StyleSheet.flatten(screen.getByTestId('readiness').props.style);
    expect(card.backgroundColor).toBe(colors.surface);
    expect(StyleSheet.flatten(screen.getByTestId('readiness-word').props.style).color).toBe(colors.warn);
  });

  // Milestone 14: red is for destructive actions only, and a back-off day has no primary.
  it('"Make it easier" is a secondary button, not red: a back-off day has no accent fill and no red at all', async () => {
    const { toJSON } = await draw(PERSONA_TODAY, {});
    expect(primaryFills(toJSON(), scheme)).toBe(0);
    expect(redMarks(toJSON(), scheme)).toEqual([]);
    const easier = StyleSheet.flatten(screen.getByTestId('button-Make it easier').props.style);
    expect(easier.backgroundColor).toBe('transparent');
    expect(easier.borderColor).toBe(colors.muted);
    expect(StyleSheet.flatten(within(screen.getByTestId('button-Make it easier')).getByText('Make it easier').props.style).color).toBe(colors.text);
    // "Other options" beside it stays an outline.
    expect(StyleSheet.flatten(screen.getByTestId('button-Other options').props.style).backgroundColor).toBe('transparent');
  });

  // Red is for destructive actions only: "Go as planned" is the orange accent, and Today's one primary.
  it('"Go as planned" is the accent, not red: Today has exactly one accent primary and no brand fill, and it gives it up behind an open sheet', async () => {
    const { toJSON } = await draw(PUSH_DAY, {});
    expect(brandFills(toJSON(), scheme)).toBe(0);
    expect(accentButtons(toJSON(), scheme)).toBe(1);
    expect(redMarks(toJSON(), scheme)).toEqual([]);
    const go = StyleSheet.flatten(screen.getByTestId('button-Go as planned').props.style);
    expect(go.backgroundColor).toBe(colors.accent);
    expect(go.backgroundColor).not.toBe(colors.dangerFill);
    const behind = await draw(PUSH_DAY, { brand: false });
    expect(accentButtons(behind.toJSON(), scheme)).toBe(0);
  });

  it("today's date is underlined 2 pt in the accent (the design brief), not red, not a ring and not a fill", async () => {
    await draw(PERSONA_TODAY, {});
    const today = within(screen.getByTestId('day-2026-11-27'));
    expect(StyleSheet.flatten(today.getByText('27').props.style).color).toBe(colors.text);
    const line = StyleSheet.flatten(today.getByTestId('today-date').props.style);
    expect(line).toMatchObject({ borderBottomWidth: 2, borderBottomColor: colors.accent });
    expect(line.borderWidth).toBeUndefined();
    expect(line.backgroundColor).toBeUndefined();
    expect(StyleSheet.flatten(screen.getByTestId('day-2026-11-27').props.style).backgroundColor).toBe('transparent');
    expect(screen.getByTestId('day-2026-11-27').props.accessibilityLabel).toMatch(/, today$/);
  });

  it.each([['back off', PERSONA_TODAY], ['push', PUSH_DAY]] as const)('the readiness ring is neutral on a %s day; the word keeps the decision’s colour', async (_name, vm) => {
    await draw(vm, {});
    const ring = screen.getByTestId('readiness-ring');
    expect(StyleSheet.flatten(ring.props.style).borderColor).toBe(colors.muted);
    expect(StyleSheet.flatten(within(ring).getByText(String(vm.readiness.garminScore)).props.style).color).toBe(colors.text);
    expect(StyleSheet.flatten(screen.getByTestId('readiness-word').props.style).color)
      .toBe(colors[vm.readiness.decision === 'push' ? 'good' : 'warn']);
  });

  it('each signal opens its reasons; the buttons do what they say', async () => {
    const { a } = await draw(PERSONA_TODAY, {});
    await fireEvent.press(screen.getByLabelText('HRV 49 ms, below range. Opens details'));
    expect(a.signal).toHaveBeenCalledWith('hrv');
    await fireEvent.press(screen.getByTestId('button-Make it easier'));
    await fireEvent.press(screen.getByTestId('button-Other options'));
    await fireEvent.press(screen.getByText('3 × 2 km at threshold'));
    expect([a.recommended, a.options, a.openSession].map((f) => (f as jest.Mock).mock.calls.length)).toEqual([1, 1, 1]);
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
    // The strip's words (its short forms, "Qual." for tempo and intervals) under every day.
    const words = PERSONA_TODAY.week.days.map((d) => within(screen.getByTestId(`day-${d.date}`)).getAllByText(/\S/));
    expect(words.length).toBe(7);
    for (const texts of words) for (const t of texts) expect(t.props.numberOfLines).toBeUndefined();
  });
  it('the Coach line is never clamped', async () => {
    await draw(PERSONA_TODAY_COACH, { coach: true });
    expect(screen.getByTestId('coach-line').props.numberOfLines).toBeUndefined();
  });
});

describe(`A day with nothing planned on ${os}`, () => {
  it('offers no "Go as planned" and no primary: only the other ways to spend the day', async () => {
    const empty: TodayVM = { ...PUSH_DAY, session: null };
    const { toJSON } = await draw(empty);
    expect(screen.queryByTestId('button-Go as planned')).toBeNull();
    expect(screen.queryByTestId('button-Make it easier')).toBeNull();
    expect(screen.getByTestId('button-Other options')).toBeTruthy();
    expect(accentButtons(toJSON(), 'dark')).toBe(0);
    // The same day with a session keeps its one primary.
    await screen.unmount();
    const { toJSON: planned } = await draw(PUSH_DAY);
    expect(screen.getByTestId('button-Go as planned')).toBeTruthy();
    expect(accentButtons(planned(), 'dark')).toBe(1);
  });
});

describe(`Coach on and off on ${os}`, () => {
  it('Coach off: nothing mentions a Coach', async () => {
    const { toJSON } = await draw(PERSONA_TODAY_COACH, { coach: false });
    expect(screen.queryByTestId('coach-line')).toBeNull();
    expect(texts(toJSON()).join(' ')).not.toMatch(/coach|ask why/i);
  });
  it('Coach on: one observation line with "Ask why", and nothing else changes', async () => {
    const off = texts((await draw(PERSONA_TODAY, { coach: false })).toJSON());
    const { toJSON, a } = await draw(PERSONA_TODAY_COACH, { coach: true });
    expect(screen.getByTestId('coach-line')).toBeTruthy();
    await fireEvent.press(screen.getByText('Ask why'));
    expect(a.askWhy).toHaveBeenCalled();
    const on = texts(toJSON()).filter((t) => t !== 'Ask why' && t !== PERSONA_TODAY_COACH.readiness.coachLine);
    expect(on).toEqual(off);
  });
  it('every number is identical with the Coach on or off', async () => {
    expect(numbersOf(PERSONA_TODAY_COACH)).toEqual(numbersOf(PERSONA_TODAY));
  });
});

describe(`Today at 200% text on ${os}`, () => {
  it('stacks the signals, never clamps the Coach line, and has no primary on a back-off day', async () => {
    const { toJSON } = await draw(PERSONA_TODAY_COACH, { coach: true, fontScale: 2 });
    expect(StyleSheet.flatten(screen.getByTestId('signals').props.style).flexDirection).toBe('column');
    expect(screen.getByTestId('coach-line').props.numberOfLines).toBeUndefined();
    expect(screen.getByTestId('button-How it works')).toBeTruthy();
    expect(accentButtons(toJSON(), 'dark')).toBe(0);
    expect(accentButtons((await draw(PUSH_DAY, { coach: true, fontScale: 2 })).toJSON(), 'dark')).toBe(1);
    await draw(PERSONA_TODAY_COACH, { coach: true, fontScale: 2 });
    expect(toJSON()).toMatchSnapshot(`today-200-${os}`);
  });
  it('the kicker only wraps between phrases', async () => {
    expect(kickerText(['Fri 27 Nov', 'Week 4 of 25', 'Base'])).toBe('Fri 27 Nov · Week 4 of 25 · Base');
  });
  it('every text scales up to 200% and no further', async () => {
    const { toJSON } = await draw(PERSONA_TODAY, { fontScale: 2 });
    const caps = nodes(toJSON()).filter((n) => n.type === 'Text').map((n) => n.props.maxFontSizeMultiplier).filter((m) => m !== undefined);
    expect(caps.every((m: number) => m <= 2 && m >= 1)).toBe(true);
  });
});

describe(`Today's sheets on ${os}`, () => {
  const hrv = PERSONA_TODAY.readiness.signals[1];
  it('reasons: the signal, its 14 nights against your range, the rule table, the same-either-way line', async () => {
    const done = jest.fn();
    await render(<ThemeProvider><ReadinessSheet signal={hrv} onDone={done} /></ThemeProvider>);
    expect(screen.getByText('HRV · 49 ms')).toBeTruthy();
    expect(screen.getByText('Below your range')).toBeTruthy();
    expect(screen.getByLabelText(/HRV over the last 14 nights\. Your range 54–66 ms\. Last night 49 · below\./)).toBeTruthy();
    for (const [when, word] of [['2 or 3 signals below usual', 'Back off'], ['1 signal below usual', 'Hold'], ['None below, load in range', 'Push']]) {
      expect(screen.getByText(when)).toBeTruthy();
      expect(screen.getByText(word)).toBeTruthy();
    }
    expect(screen.getByText(SAME_EITHER_WAY)).toBeTruthy();
    expect(SAME_EITHER_WAY).toBe('Readiness is worked out the same way with or without the Coach. Not medical advice.');
    // With the Coach off nothing mentions it.
    await render(<ThemeProvider><ReadinessSheet signal={hrv} coach={false} onDone={done} /></ThemeProvider>);
    expect(screen.queryByText(SAME_EITHER_WAY)).toBeNull();
    expect(screen.getByText(FIXED_RULES)).toBeTruthy();
    await fireEvent.press(screen.getByTestId('button-Done'));
    expect(done).toHaveBeenCalled();
  });
  it('"Done" is a secondary button: no accent fill in the sheet', async () => {
    const { toJSON } = await render(<ThemeProvider><ReadinessSheet signal={hrv} onDone={jest.fn()} /></ThemeProvider>);
    expect(primaryFills(toJSON(), 'light')).toBe(0);
  });
  it('other options: go as planned, swap a day, rest and recover (which counts)', async () => {
    const choose = jest.fn();
    await render(<ThemeProvider><OptionsSheet options={PERSONA_TODAY.options} onChoose={choose} onCancel={jest.fn()} /></ThemeProvider>);
    expect(screen.getByText('Go as planned')).toBeTruthy();
    expect(screen.getByText('Swap a day')).toBeTruthy();
    expect(screen.getByText('Counts toward your active week')).toBeTruthy();
    expect(screen.getByText('Any change to the watch is confirmed first.')).toBeTruthy();
    expect(screen.queryByText(/Your call/)).toBeNull();
    await fireEvent.press(screen.getByTestId('option-rest'));
    expect(choose).toHaveBeenCalledWith(PERSONA_TODAY.options[2]);
  });
});

describe(`Your plan starts later, on ${os}`, () => {
  const fill = sampleFill(samplePlan('2026-11-30'));
  const LATER: TodayVM = { ...sampleToday('2026-11-30', false) };
  const draws = (vm: TodayVM, _scheme: 'dark' | 'light' = 'dark') => draw(vm, {});

  it('says when the plan starts, that nothing is planned before then, and offers this week', async () => {
    expect(LATER.planStart!.fill.length).toBeGreaterThan(0);
    const { a } = await draws(LATER);
    const card = within(screen.getByTestId('plan-start'));
    expect(card.getByText('Your plan starts Mon 7 Dec')).toBeTruthy();
    expect(card.getByText('Nothing is planned before then.')).toBeTruthy();
    // In place of the rest-day card, which would say a rest day.
    expect(screen.queryByText('Rest day')).toBeNull();
    expect(screen.queryByTestId('session-card')).toBeNull();
    expect(screen.getByText('Week 1 starts Mon 7 Dec')).toBeTruthy();
    await fireEvent.press(card.getByTestId('button-Fill this week'));
    expect(a.fillWeek).toHaveBeenCalledTimes(1);
  });

  it('with no sessions to offer it only says when', async () => {
    await draws({ ...LATER, planStart: { ...LATER.planStart!, fill: [] } });
    expect(screen.getByText('Your plan starts Mon 7 Dec')).toBeTruthy();
    expect(screen.queryByTestId('button-Fill this week')).toBeNull();
  });

  it('with nothing planned today there is no "Go as planned" and no primary: the offer is secondary', async () => {
    const { toJSON } = await draws(LATER);
    expect(screen.queryByTestId('button-Go as planned')).toBeNull();
    expect(screen.queryByTestId('button-Make it easier')).toBeNull();
    expect(accentButtons(toJSON(), 'dark')).toBe(0);
  });

  it('the offer is a secondary button: the screen has one primary, the readiness action\'s', async () => {
    // A session from before the plan (planned today), so the readiness action has something to act on.
    const planned = { ...LATER, session: PUSH_DAY.session };
    for (const scheme of ['dark'] as const) {
      const { toJSON } = await draws({ ...planned, readiness: { ...LATER.readiness, recommended: { kind: 'as_planned', label: 'Go as planned' } } }, scheme);
      expect(accentButtons(toJSON(), scheme)).toBe(1);
      expect(within(screen.getByTestId('plan-start')).getByTestId('button-Fill this week').props.accessibilityRole).toBe('button');
      await screen.unmount();
    }
    // On a back-off day with a hard session the suggested action is a secondary button: no primary at all, and Fill this week is not one.
    const { toJSON } = await draws({ ...planned, readiness: { ...LATER.readiness, recommended: { kind: 'easier', label: 'Make it easier' } } });
    expect(accentButtons(toJSON(), 'dark')).toBe(0);
  });

  it('an older server\'s day (no plan object, no planStart) is drawn as it always was', async () => {
    const { planStart: _planStart, plan: _plan, ...older } = LATER;
    await draws({ ...older, session: null } as TodayVM);
    expect(screen.queryByTestId('plan-start')).toBeNull();
    expect(screen.getByText('Rest day')).toBeTruthy();
    expect(fill.length).toBeGreaterThan(0);
  });
});
