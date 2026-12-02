// The primary button and the accent FAB ("New workout"): the one primary, the accent fill with its own
// label, never the danger red (red is for destruction), 48 high with radius 12, a pressed state that keeps
// its label at 4.5:1, and no fill behind a sheet or a waiting move. Every primary action in the app is
// kind="primary"; kind="danger" is the red fill, for a destructive confirm (Clear conversation, Clear memory,
// Remove from watch). Secondary is a 1 px muted outline, radius 12.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import { ThemeProvider } from '../theme/ThemeProvider';
import { colors } from '../theme/calm';
import { derived as makeDerived } from '../theme/derived';
import { BUTTON_HEIGHT, BUTTON_RADIUS, Button, PRESSED_SCALE } from './Button';
import { Fab } from './Fab';

const derived = makeDerived();
const hex = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const lum = (rgb: number[]) => { const f = (v: number) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2]); };
const ratio = (a: number[], b: number[]) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
const over = (fg: number[], bg: number[], alpha: number) => fg.map((v, i) => v * alpha + bg[i] * (1 - alpha));
const flat = (el: { props: Record<string, any> }) => StyleSheet.flatten(el.props.style) as Record<string, any>;
/** The style while a finger is down on it. */
async function whilePressed(id: string) {
  await fireEvent(screen.getByTestId(id), 'responderGrant', { nativeEvent: { touches: [], changedTouches: [] }, persist: () => {}, currentTarget: { measure: (cb: (...a: number[]) => void) => cb(0, 0, 100, 48, 0, 0), measureInWindow: (cb: (...a: number[]) => void) => cb(0, 0, 100, 48) } });
  return flat(screen.getByTestId(id));
}
const draw = (el: React.ReactNode, _scheme?: 'dark') => render(<ThemeProvider>{el}</ThemeProvider>);

describe.each(['dark'] as const)('Button kind="primary", %s', (scheme) => {
  const c = colors;

  it('is the accent token, not the brand red, with the accent\'s label and icon, 48 high with radius 12', async () => {
    await draw(<Button label="New workout" kind="primary" icon="add" full onPress={jest.fn()} />, scheme);
    const button = screen.getByTestId('button-New workout');
    expect(flat(button)).toMatchObject({ backgroundColor: c.accent, borderColor: c.accent, borderRadius: BUTTON_RADIUS, minHeight: BUTTON_HEIGHT });
    expect(flat(button).backgroundColor).not.toBe(c.dangerFill);
    expect(flat(button).backgroundColor).not.toBe(c.danger);
    expect(BUTTON_HEIGHT).toBe(48);
    expect(BUTTON_RADIUS).toBe(12);
    expect(flat(within(button).getByText('New workout'))).toMatchObject({ color: c.onAccent, fontWeight: '600' });
    expect(button.props.accessibilityRole).toBe('button');
  });

  it('keeps its label at 4.5:1 on its fill, at rest and pressed, and its edge at 3:1 on the card and the page', async () => {
    await draw(<Button label="New workout" kind="primary" onPress={jest.fn()} />, scheme);
    const button = screen.getByTestId('button-New workout');
    const rest = flat(button), pressed = await whilePressed('button-New workout');
    // Pressed is a small shrink, not a fade: nothing blends the label into the fill.
    expect(rest.opacity).toBe(1);
    expect(pressed.opacity).toBe(1);
    expect(pressed.transform).toEqual([{ scale: PRESSED_SCALE }]);
    expect(rest.transform).toBeUndefined();
    // The real number: 7.73 (#161614 on #FF8A3D).
    const label = ratio(hex(c.onAccent), hex(c.accent));
    expect(label).toBeGreaterThanOrEqual(4.5);
    expect(Math.abs(label - 7.73)).toBeLessThan(0.01);
    for (const back of [c.bg, c.surface]) {
      // Drawn at the opacity it is pressed at, over what is behind it.
      const fill = over(hex(c.accent), hex(back), pressed.opacity), label = over(hex(c.onAccent), hex(back), pressed.opacity);
      expect(ratio(label, fill)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(hex(c.accent), hex(back))).toBeGreaterThanOrEqual(3);
    }
  });

  it('has no fill behind a sheet or while a move waits (brand={false}), and a disabled one is dimmed with no fill', async () => {
    await draw(<Button label="New workout" kind="primary" brand={false} onPress={jest.fn()} />, scheme);
    expect(flat(screen.getByTestId('button-New workout'))).toMatchObject({ backgroundColor: 'transparent', borderColor: c.muted });
    expect(flat(within(screen.getByTestId('button-New workout')).getByText('New workout')).color).toBe(c.text);
    await screen.unmount();
    await draw(<Button label="New workout" kind="primary" disabled onPress={jest.fn()} />, scheme);
    expect(flat(screen.getByTestId('button-New workout'))).toMatchObject({ backgroundColor: 'transparent', opacity: 0.4 });
  });

  it('a danger button has no fill behind a sheet and is dimmed when disabled, like the accent; the accent is never red', async () => {
    await draw(<><Button label="Behind" kind="danger" brand={false} /><Button label="Off" kind="danger" disabled /><Button label="Go" kind="primary" /></>, scheme);
    expect(flat(screen.getByTestId('button-Behind'))).toMatchObject({ backgroundColor: 'transparent', borderColor: c.muted });
    expect(flat(screen.getByTestId('button-Off'))).toMatchObject({ backgroundColor: 'transparent', opacity: 0.4 });
    for (const bad of [c.dangerFill, c.danger]) expect(flat(screen.getByTestId('button-Go')).backgroundColor).not.toBe(bad);
  });

  it('presses', async () => {
    const onPress = jest.fn();
    await draw(<Button label="New workout" kind="primary" onPress={onPress} />, scheme);
    await fireEvent.press(screen.getByTestId('button-New workout'));
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  it('danger is the one red fill: the only red a button has; secondary is a 1 px muted outline; every button has radius 12 and is 48 high', async () => {
    await draw(<><Button label="One" kind="danger" /><Button label="Two" /><Button label="Three" /></>, scheme);
    expect(flat(screen.getByTestId('button-One'))).toMatchObject({ backgroundColor: c.dangerFill, borderRadius: BUTTON_RADIUS, minHeight: BUTTON_HEIGHT });
    expect(flat(within(screen.getByTestId('button-One')).getByText('One'))).toMatchObject({ color: c.onDanger });
    expect(flat(screen.getByTestId('button-Two'))).toMatchObject({ backgroundColor: 'transparent', borderColor: c.muted, borderWidth: 1, borderRadius: BUTTON_RADIUS });
    expect(flat(screen.getByTestId('button-Three'))).toMatchObject({ backgroundColor: 'transparent', borderRadius: BUTTON_RADIUS });
  });
});

describe.each(['dark'] as const)('Fab, %s', (scheme) => {
  const c = colors;
  it('is the accent with the accent\'s label and icon, and a quiet fill with no accent behind a sheet', async () => {
    await draw(<Fab label="New workout" icon="add" onPress={jest.fn()} />, scheme);
    const fab = screen.getByTestId('fab-New workout');
    expect(flat(fab)).toMatchObject({ backgroundColor: c.accent, minHeight: 56, borderRadius: 16 });
    expect(flat(fab).backgroundColor).not.toBe(c.dangerFill);
    expect(flat(within(fab).getByText('New workout')).color).toBe(c.onAccent);
    expect((await whilePressed('fab-New workout')).transform).toEqual([{ scale: PRESSED_SCALE }]);
    await screen.unmount();
    await draw(<Fab label="New workout" icon="add" brand={false} onPress={jest.fn()} />, scheme);
    expect(flat(screen.getByTestId('fab-New workout')).backgroundColor).toBe(derived.band);
  });
});
