// The workout editor (milestone 14), rendered on iOS and on Android (this suite runs once per
// platform), in dark and light, Coach off and on.
import { describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen, within } from '@testing-library/react-native';
import { Platform, StyleSheet } from 'react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/tokens';
import { PERSONA_PLAN } from '../../testing/persona/plan';
import { MIN_TOUCH } from '../../ui/Button';
import { EditorView } from './EditorView';
import { useEditor, type Editor } from './useEditor';
import type { TemplateKey } from './editor';

const os = Platform.OS;
const has = (s: string) => new RegExp(s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));

let current: Editor | null = null;

async function draw({ start = 'intervals' as TemplateKey | null, coach = false, scheme = 'dark' as 'dark' | 'light', brand = true, vm = null as typeof PERSONA_PLAN | null, trying = false } = {}) {
  const onSave = jest.fn();
  const onAskCoach = jest.fn();
  function Harness() {
    const ed = useEditor({ vm, today: '2026-11-27', start, trying, now: Date.parse('2026-11-27T08:00:00Z') });
    current = ed;
    return <EditorView ed={ed} coach={coach} onAskCoach={onAskCoach} onSave={() => { ed.save(); onSave(); }} brand={brand} />;
  }
  const utils = await render(<ThemeProvider initial={scheme}><Harness /></ThemeProvider>);
  return { ...utils, onSave, onAskCoach };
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
const primaryFills = (tree: unknown, scheme: 'dark' | 'light') =>
  nodes(tree).filter((n) => StyleSheet.flatten(n.props.style)?.backgroundColor === colors[scheme].accent).length;
const texts = (tree: unknown) => nodes(tree).filter((n) => n.type === 'Text')
  .flatMap((n) => (n.children ?? []).filter((c): c is string => typeof c === 'string' && c.trim() !== ''));

describe.each(['dark', 'light'] as const)(`Editor on ${os}, %s`, (scheme) => {
  it('opens on a template: the type, totals, steps as chips and the day', async () => {
    await draw({ scheme });
    expect(screen.getByText('5 × 1 km at threshold')).toBeTruthy();
    expect(screen.getByTestId('estimate')).toHaveTextContent(has('9.9 km · about 53 min'));
    const steps = within(screen.getByTestId('editor-steps'));
    expect(steps.getByTestId('chip-reps')).toHaveTextContent(has('5 ×'));
    expect(steps.getByTestId('chip-rep.length')).toHaveTextContent(has('1 km'));
    expect(steps.getByTestId('chip-rep.target')).toHaveTextContent(has('Threshold'));
    expect(steps.getByTestId('chip-rep.target')).toHaveTextContent(has('4:32–4:37 /km'));   // the word, the pace under it
    expect(steps.getByTestId('chip-recovery.length')).toHaveTextContent(has('2 min jog'));
    expect(steps.getByTestId('chip-warmup.length')).toHaveTextContent(has('10 min'));
    expect(steps.getByTestId('chip-cooldown.length')).toHaveTextContent(has('10 min'));
    expect(screen.getByText('Day')).toBeTruthy();
    expect(screen.getByTestId('day-pick')).toHaveTextContent(has('Pick'));
  });

  it('"Save and send" is the one accent fill, and gives it up under a sheet', async () => {
    const { toJSON } = await draw({ scheme });
    expect(primaryFills(toJSON(), scheme)).toBe(1);
    expect(StyleSheet.flatten(screen.getByTestId('button-Save and send').props.style).backgroundColor).toBe(colors[scheme].accent);
    const behind = await draw({ scheme, brand: false });
    expect(primaryFills(behind.toJSON(), scheme)).toBe(0);
  });

  it('a chip is a pill in a neutral fill; the open one and the chosen day are text fills, never brand', async () => {
    await draw({ scheme });
    await fireEvent.press(screen.getByTestId('chip-reps'));
    const { toJSON } = screen;
    expect(primaryFills(toJSON(), scheme)).toBe(1);
    const chosen = screen.getAllByRole('radio', { selected: true }).map((c) => c.props.testID);
    expect(chosen.some((id: string) => id?.startsWith('day-'))).toBe(true);
  });
});

describe(`Editor on ${os}: the chips`, () => {
  it('tap reps: one picker opens, and the totals follow live as reps go from 5 to 6', async () => {
    await draw();
    expect(screen.queryByTestId('picker-reps')).toBeNull();
    await fireEvent.press(screen.getByTestId('chip-reps'));
    expect(screen.getByTestId('picker-reps')).toBeTruthy();
    expect(screen.getByTestId('chip-reps').props.accessibilityState).toMatchObject({ expanded: true });
    await fireEvent.press(screen.getByLabelText('More reps'));
    expect(screen.getByTestId('reps-value')).toHaveTextContent(has('6 reps'));
    expect(screen.getByTestId('chip-reps')).toHaveTextContent(has('6 ×'));
    expect(screen.getByText('6 × 1 km at threshold')).toBeTruthy();
    expect(screen.getByTestId('estimate')).toHaveTextContent(has('11.2 km · about 59 min'));
  });

  it('opening another chip closes the first: one picker at a time', async () => {
    await draw();
    await fireEvent.press(screen.getByTestId('chip-reps'));
    await fireEvent.press(screen.getByTestId('chip-rep.length'));
    expect(screen.queryByTestId('picker-reps')).toBeNull();
    expect(screen.getByTestId('picker-rep-length')).toBeTruthy();
  });

  it('reps stop at 1 and at 20', async () => {
    await draw();
    await fireEvent.press(screen.getByTestId('chip-reps'));
    for (let i = 0; i < 25; i++) if (!screen.getByLabelText('Fewer reps').props.accessibilityState?.disabled) await fireEvent.press(screen.getByLabelText('Fewer reps'));
    expect(screen.getByTestId('reps-value')).toHaveTextContent(has('1 rep'));
    expect(screen.getByLabelText('Fewer reps').props.accessibilityState).toMatchObject({ disabled: true });
    for (let i = 0; i < 25; i++) if (!screen.getByLabelText('More reps').props.accessibilityState?.disabled) await fireEvent.press(screen.getByLabelText('More reps'));
    expect(screen.getByTestId('reps-value')).toHaveTextContent(has('20 reps'));
  });

  it('rep length: distance or time with a toggle', async () => {
    await draw();
    await fireEvent.press(screen.getByTestId('chip-rep.length'));
    await fireEvent.press(screen.getByLabelText('Longer rep'));
    expect(screen.getByTestId('chip-rep.length')).toHaveTextContent(has('1.1 km'));
    await fireEvent.press(screen.getByTestId('rep-length-by-time'));
    expect(screen.getByTestId('chip-rep.length')).toHaveTextContent(/min/);
    await fireEvent.press(screen.getByTestId('rep-length-by-distance'));
    expect(screen.getByTestId('chip-rep.length')).toHaveTextContent(/km|m$/);
  });

  it('target: the five efforts with the pace under each, then heart rate, custom pace and by feel', async () => {
    await draw();
    await fireEvent.press(screen.getByTestId('chip-rep.target'));
    const picker = within(screen.getByTestId('picker-rep-target'));
    for (const [id, word, pace] of [['easy', 'Easy', '5:39–6:23'], ['marathon', 'Marathon', '4:51–4:57'], ['threshold', 'Threshold', '4:32–4:37'],
      ['interval', 'Interval', '4:11–4:19'], ['rep', 'Rep', '4:00–4:04']] as const) {
      expect(picker.getByTestId(`rep-target-${id}`)).toHaveTextContent(has(word));
      expect(picker.getByTestId(`rep-target-${id}`)).toHaveTextContent(has(`${pace} /km`));
    }
    await fireEvent.press(picker.getByTestId('rep-target-interval'));
    expect(screen.getByTestId('chip-rep.target')).toHaveTextContent(has('Interval'));
    expect(screen.getByText('5 × 1 km at interval pace')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('rep-target-pace'));
    expect(screen.getByTestId('chip-rep.target')).toHaveTextContent(/\/km/);
    expect(screen.getByText(/Goes to the watch as 5 seconds either side/)).toBeTruthy();
    await fireEvent.press(screen.getByTestId('rep-target-feel'));
    expect(screen.getByTestId('chip-rep.target')).toHaveTextContent(has('By feel'));
    expect(screen.queryByTestId('fix')).toBeNull();                   // by feel is a target the watch accepts
  });

  it('a heart rate chosen and not set is a fix line, and nothing is saved from it; Save and send stays tappable', async () => {
    const { onSave } = await draw();
    await fireEvent.press(screen.getByTestId('chip-rep.target'));
    await fireEvent.press(screen.getByTestId('rep-target-hr'));
    expect(screen.getByTestId('chip-rep.target')).toHaveTextContent(has('Set heart rate'));
    expect(screen.getByTestId('fix')).toHaveTextContent(has('Set a heart rate for the reps.'));
    expect(screen.getByTestId('button-Save and send')).not.toBeDisabled();
    await fireEvent.press(screen.getByTestId('button-Save and send'));
    expect(onSave).toHaveBeenCalled();
    expect(current!.built).toBeNull();
    await fireEvent.press(screen.getByLabelText('Higher top heart rate'));
    expect(screen.queryByTestId('fix')).toBeNull();
    expect(current!.built).not.toBeNull();
  });

  it('tapping the fix line opens the chip to fix', async () => {
    await draw();
    await fireEvent.press(screen.getByTestId('chip-rep.target'));
    await fireEvent.press(screen.getByTestId('rep-target-hr'));
    await fireEvent.press(screen.getByTestId('chip-reps'));                  // closes the target picker
    expect(screen.queryByTestId('picker-rep-target')).toBeNull();
    await fireEvent.press(screen.getByTestId('fix'));
    expect(screen.getByTestId('picker-rep-target')).toBeTruthy();
  });

  it('recovery: time or distance, jog, walk or stand', async () => {
    await draw();
    await fireEvent.press(screen.getByTestId('chip-recovery.length'));
    await fireEvent.press(screen.getByTestId('recovery-how-walk'));
    expect(screen.getByTestId('chip-recovery.length')).toHaveTextContent(has('2 min walk'));
    await fireEvent.press(screen.getByTestId('recovery-how-stand'));
    expect(screen.getByTestId('chip-recovery.length')).toHaveTextContent(has('2 min stand'));
    expect(screen.queryByTestId('recovery-by-distance')).toBeNull();          // standing is by time only
    await fireEvent.press(screen.getByTestId('recovery-how-jog'));
    await fireEvent.press(screen.getByTestId('recovery-by-distance'));
    expect(screen.getByTestId('chip-recovery.length')).toHaveTextContent(/m jog$/);
  });

  it('warm-up and cool-down are on by default, removable and addable; the totals follow', async () => {
    await draw();
    expect(screen.getByTestId('estimate')).toHaveTextContent(has('9.9 km · about 53 min'));
    await fireEvent.press(screen.getByTestId('remove-warmup'));
    expect(screen.queryByTestId('chip-warmup.length')).toBeNull();
    expect(screen.getByTestId('estimate')).toHaveTextContent(has('8.2 km · about 43 min'));
    await fireEvent.press(screen.getByTestId('add-warmup'));
    expect(screen.getByTestId('chip-warmup.length')).toHaveTextContent(has('10 min'));
    expect(screen.getByTestId('estimate')).toHaveTextContent(has('9.9 km · about 53 min'));
  });

  it('every chip and picker control is named and at least MIN_TOUCH tall', async () => {
    await draw();
    await fireEvent.press(screen.getByTestId('chip-rep.target'));
    const controls = nodes(screen.toJSON()).filter((n) => ['button', 'radio'].includes(n.props?.accessibilityRole) && n.props?.testID);
    expect(controls.length).toBeGreaterThan(15);
    for (const c of controls) {
      expect(`${c.props.testID} ${c.props.accessibilityLabel ?? texts(c).join(' ')}`.trim()).not.toMatch(/^\S+\s*$/);
      const h = StyleSheet.flatten(c.props.style)?.minHeight;
      expect([c.props.testID, h]).toEqual([c.props.testID, expect.any(Number)]);
      expect(h).toBeGreaterThanOrEqual(MIN_TOUCH);
    }
  });

  it('switching type loads that type’s template, including the long run’s optional finish and the strides', async () => {
    await draw();
    await fireEvent.press(within(screen.getByTestId('type-chips')).getByTestId('type-long'));
    expect(screen.getByText('Long run 20 km')).toBeTruthy();
    expect(screen.queryByTestId('chip-warmup.length')).toBeNull();
    await fireEvent.press(screen.getByTestId('add-finish'));
    expect(screen.getByText('Long run 25 km, last 5 km at marathon pace')).toBeTruthy();
    await fireEvent.press(within(screen.getByTestId('type-chips')).getByTestId('type-strides'));
    expect(screen.getByText('Easy 6 km + 6 strides')).toBeTruthy();
    expect(screen.getByTestId('chip-rep.target')).toHaveTextContent(has('By feel'));
    await fireEvent.press(within(screen.getByTestId('type-chips')).getByTestId('type-hills'));
    expect(screen.getByText('8 × 1 min hills')).toBeTruthy();
  });
});

describe(`Editor on ${os}: states`, () => {
  it('before a type is picked: six types with their template, and no primary action', async () => {
    const { toJSON } = await draw({ start: null });
    for (const k of ['easy', 'tempo', 'intervals', 'long', 'strides', 'hills']) expect(screen.getByTestId(`type-${k}`)).toBeTruthy();
    expect(screen.getByTestId('type-intervals')).toHaveTextContent(has('5 × 1 km at threshold'));
    expect(screen.queryByTestId('button-Save and send')).toBeNull();
    expect(primaryFills(toJSON(), 'dark')).toBe(0);
    await fireEvent.press(screen.getByTestId('type-tempo'));
    expect(screen.getByText('20 min at threshold')).toBeTruthy();
  });

  it('Coach on: "Ask the Coach" opens the Coach; Coach off: a plain line about the connector, no button', async () => {
    const on = await draw({ start: null, coach: true });
    await fireEvent.press(screen.getByTestId('button-Ask the Coach'));
    expect(on.onAskCoach).toHaveBeenCalled();
    const off = await draw({ start: null, coach: false });
    expect(screen.queryByTestId('button-Ask the Coach')).toBeNull();
    expect(screen.getByTestId('connector-note')).toHaveTextContent(has('You can also make workouts in Claude or ChatGPT with the Daash connector.'));
    expect(off.toJSON()).toBeTruthy();
  });

  it('a day with a session already planned says so; a day after hard is the one quiet line', async () => {
    await draw({ vm: PERSONA_PLAN });
    await fireEvent.press(screen.getByTestId('day-pick'));
    await fireEvent.press(screen.getByTestId('day-2026-12-03'));
    expect(screen.getByTestId('day-planned')).toHaveTextContent(/is already planned that day\. This adds a second session\.$/);
    expect(screen.getByTestId('guardrail').props.accessibilityLabel).toBe('Two hard days in a row: Wed intervals and Thu intervals would be back to back. You can still save it.');
    expect(screen.getByTestId('button-Save and send')).not.toBeDisabled();
  });

  it('paces: from the runner’s race, or from a 10K of 45:00 and it says so', async () => {
    await draw({ vm: PERSONA_PLAN });
    expect(screen.getByTestId('paces')).toHaveTextContent(has('Paces from your 10K of 43:30'));
    const none = await draw({ vm: null });
    expect(screen.getAllByTestId('paces').at(-1)).toHaveTextContent(has('Paces from a 10K of 45:00. Yours come with your plan.'));
    expect(none.toJSON()).toBeTruthy();
    await draw({ vm: null, trying: true });
    expect(screen.getAllByTestId('paces').at(-1)).toHaveTextContent(has('Paces from a 10K of 45:00 until you connect a watch.'));
  });

  it('before a watch is connected the default paces are a 10K of 45:00', async () => {
    await draw({ vm: null });
    await fireEvent.press(screen.getAllByTestId('chip-rep.target').at(-1)!);
    expect(screen.getAllByTestId('rep-target-threshold').at(-1)).toHaveTextContent(has('4:32–4:37 /km'));
  });

  it('with nothing to compare against, a lot of one effort is said once, and never blocks', async () => {
    const { onSave } = await draw({ vm: null, start: 'tempo' });
    expect(screen.queryByTestId('guardrail')).toBeNull();
    await act(async () => { current!.setReps(2); current!.setLength('rep', { by: 'time', seconds: 3600 }); });
    expect(screen.getByTestId('guardrail').props.accessibilityLabel).toBe('A lot of threshold for one session: about 120 min');
    expect(screen.getByTestId('button-Save and send')).not.toBeDisabled();
    await fireEvent.press(screen.getByTestId('button-Save and send'));
    expect(onSave).toHaveBeenCalled();
    expect(current!.built).not.toBeNull();
  });
});

it(`Coach on and off on ${os}: the same numbers; on adds only the way into the Coach`, async () => {
  const off = await draw();
  const offTexts = texts(off.toJSON());
  const on = await draw({ coach: true });
  expect(texts(on.toJSON())).toEqual(offTexts);
});

it(`there is no text input and nothing called Easier or Harder in the editor on ${os}`, async () => {
  const { toJSON } = await draw();
  expect(nodes(toJSON()).filter((n) => n.type === 'TextInput')).toEqual([]);
  expect(screen.queryByText('Easier')).toBeNull();
  expect(screen.queryByText('Harder')).toBeNull();
  expect(screen.queryByLabelText('Easier')).toBeNull();
});

it(`snapshot: the editor on ${os}`, async () => {
  const { toJSON } = await draw();
  expect(toJSON()).toMatchSnapshot(`editor-${os}`);
});

it(`snapshot: the editor with the target picker open on ${os}`, async () => {
  const { toJSON } = await draw();
  await fireEvent.press(screen.getByTestId('chip-rep.target'));
  expect(toJSON()).toMatchSnapshot(`editor-target-${os}`);
});
