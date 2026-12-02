// A switch row (milestone 14): the platform's own switch is drawn in it, in the platform's
// colours from the tokens, and only shows the state. The row is the control: the touch
// target, the switch role, the name and the on/off state. Drawn through You's own Coach rows (CoachRows), the
// switch the runner sees. Runs once per platform.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { Platform, StyleSheet } from 'react-native';

import { CoachRows } from '../features/connections/YouView';
import { all, type Node } from '../testing/a11y';
import { ThemeProvider } from '../theme/ThemeProvider';
import { colors } from '../theme/calm';
import { MIN_TOUCH } from './Button';
import { SwitchRow } from './List';
import { switchColors } from './NativeSwitch';

const os = Platform.OS;
const draw = (ui: React.ReactElement, _scheme: 'dark' | 'light' = 'dark') => render(<ThemeProvider>{ui}</ThemeProvider>);
const drawn = () => screen.getByTestId('coach-switch', { includeHiddenElements: true });

describe(`You's Coach toggle (CoachRows) on ${os}`, () => {
  it('the row is the switch: its role, its name, its state, a full-height target', async () => {
    await draw(<CoachRows available coach onToggle={() => {}} onOpen={() => {}} />);
    const row = screen.getByTestId('coach-switch-row');
    expect([row.props.accessibilityRole, row.props.accessibilityLabel, row.props.accessibilityState.checked]).toEqual(['switch', 'Coach', true]);
    expect(StyleSheet.flatten(row.props.style).minHeight).toBeGreaterThanOrEqual(Math.max(56, MIN_TOUCH));
  });

  it('pressing the row toggles once, each way', async () => {
    const onToggle = jest.fn();
    const view = await draw(<CoachRows available coach onToggle={onToggle} onOpen={() => {}} />);
    await fireEvent.press(screen.getByTestId('coach-switch-row'));
    expect(onToggle.mock.calls).toEqual([[false]]);
    await view.rerender(<ThemeProvider><CoachRows available coach={false} onToggle={onToggle} onOpen={() => {}} /></ThemeProvider>);
    await fireEvent.press(screen.getByTestId('coach-switch-row'));
    expect(onToggle.mock.calls).toEqual([[false], [true]]);
  });

  it('the platform’s own switch is drawn in the row and shows its state', async () => {
    const view = await draw(<CoachRows available coach onToggle={() => {}} onOpen={() => {}} />);
    // React Native's Switch: UISwitch on iOS, the Android switch widget on Android.
    expect((drawn() as unknown as Node).type).toBe(os === 'ios' ? 'RCTSwitch' : 'AndroidSwitch');
    expect(drawn().props.value ?? drawn().props.on).toBe(true);
    await view.rerender(<ThemeProvider><CoachRows available coach={false} onToggle={() => {}} onOpen={() => {}} /></ThemeProvider>);
    expect(drawn().props.value ?? drawn().props.on).toBe(false);
  });

  it('the drawn switch takes no touches and is hidden from screen readers: the row is the one control', async () => {
    const onToggle = jest.fn();
    const view = await draw(<CoachRows available coach onToggle={onToggle} onOpen={() => {}} />);
    const wrap = all(view.toJSON()).find((n) => (n.children ?? []).some((c) => typeof c !== 'string' && c.props?.testID === 'coach-switch'))!;
    expect(wrap.props.pointerEvents).toBe('none');
    expect([wrap.props.importantForAccessibility, wrap.props.accessibilityElementsHidden]).toEqual(['no-hide-descendants', true]);
    // Nothing of ours listens to the switch itself: a change reported by it reaches no handler.
    await fireEvent(drawn(), 'valueChange', false);
    expect(onToggle).not.toHaveBeenCalled();
  });

  it('a disabled row can’t be toggled, and says so', async () => {
    const onChange = jest.fn();
    await draw(<SwitchRow testID="coach-switch" title="Coach" value={false} onChange={onChange} disabled />);
    await fireEvent.press(screen.getByTestId('coach-switch-row'));
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByTestId('coach-switch-row').props.accessibilityState).toEqual({ checked: false, disabled: true });
  });
});

describe('a switch’s colours', () => {
  it.each(['dark'] as const)('Android, %s: Material 3’s roles from the tokens, and no red or green', (_scheme) => {
    const c = colors;
    expect(switchColors(c, true, 'android')).toEqual({ trackColor: { false: c.muted, true: c.text }, thumbColor: c.bg });
    expect(switchColors(c, false, 'android')).toEqual({ trackColor: { false: c.muted, true: c.text }, thumbColor: c.surface });
    const used = JSON.stringify([switchColors(c, true, 'android'), switchColors(c, false, 'android')]);
    for (const not of [c.dangerFill, c.danger, c.good]) expect(used).not.toContain(not);
  });

  it.each(['dark'] as const)('iOS, %s: the system green when on, and no red', (_scheme) => {
    const c = colors;
    expect(switchColors(c, true, 'ios')).toEqual({ trackColor: { false: c.muted, true: c.good }, ios_backgroundColor: c.muted, thumbColor: c.surface });
    expect(JSON.stringify(switchColors(c, true, 'ios'))).not.toContain(c.dangerFill);
  });

  it(`the drawn switch has this platform’s colours (${os})`, async () => {
    await draw(<SwitchRow testID="coach-switch" title="Coach" value onChange={() => {}} />);
    const want = switchColors(colors, true, os);
    const p = drawn().props;
    // React Native hands the native switch its track and thumb colours under platform-specific names.
    const got = JSON.stringify(p);
    expect(got).toContain(os === 'ios' ? want.trackColor.true : colors.text);
    expect(got).toContain(want.thumbColor);
  });
});
