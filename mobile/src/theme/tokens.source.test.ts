// The design tokens against their source, read independently of the generator:
// every colour the app uses is exactly app.css's, in both modes. And every pair of
// colours the screens put text or controls on meets WCAG contrast: 4.5:1 for text,
// 3:1 for large text and UI (outlines, bars, icons).
import { describe, expect, it } from '@jest/globals';

import { colors } from './tokens';

// eslint-disable-next-line @typescript-eslint/no-require-imports
const fs = require('fs') as typeof import('fs');
// eslint-disable-next-line @typescript-eslint/no-require-imports
const path = require('path') as typeof import('path');

const CSS = fs.readFileSync(path.join(__dirname, '..', '..', '..', 'garmin_mcp', 'app', 'app.css'), 'utf8');

// The prompt's names for app.css's variables (scripts/build_tokens.py APPROVED).
const SOURCE: Record<keyof typeof colors.dark, string> = {
  bg: 'ground', surface: 'surface', sunken: 'sunken', hairline: 'hairline', button: 'button', text: 'ink', text2: 'ink-2',
  muted: 'muted', brand: 'red', brandText: 'red-text', onBrand: 'on-brand', accent: 'accent', onAccent: 'on-accent', success: 'easy', warning: 'amber',
  warningTint: 'amber-soft', cEasy: 'easy', cTempo: 'hard', cInt: 'intervals', cLong: 'long', cStr: 'strength', cRest: 'dash',
  race: 'red-text', raceTint: 'tint-race', band: 'band-easy',
};

function block(selector: RegExp): Record<string, string> {
  const m = selector.exec(CSS);
  if (!m) throw new Error(`no block for ${selector}`);
  const out: Record<string, string> = {};
  for (const d of m[1].replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/--([a-z0-9-]+)\s*:\s*([^;]+);/g)) out[d[1]] = d[2].trim().replace(/\s+/g, ' ');
  return out;
}

const dark = block(/(?:^|\n)\s*:root\s*\{([^{}]*)\}/);
const light = block(/(?:^|\n)\s*:root\[data-theme="light"\]\s*\{([^{}]*)\}/);
const lightMedia = block(/@media \(prefers-color-scheme: light\)\s*\{\s*:root:not\(\[data-theme="dark"\]\)\s*\{([^{}]*)\}/);

describe('tokens are app.css, exactly', () => {
  it.each(Object.entries(SOURCE))('%s is --%s in dark and light', (token, variable) => {
    expect(colors.dark[token as keyof typeof colors.dark].toLowerCase()).toBe(dark[variable].toLowerCase());
    expect(colors.light[token as keyof typeof colors.light].toLowerCase()).toBe(light[variable].toLowerCase());
  });
  it('the system light theme and the chosen light theme are the same colours', () => {
    expect(lightMedia).toEqual(light);
  });
  it('the app has no token app.css doesn\'t define', () => {
    expect(Object.keys(colors.dark).sort()).toEqual(Object.keys(SOURCE).sort());
    expect(Object.keys(colors.light).sort()).toEqual(Object.keys(SOURCE).sort());
  });
});

// -- contrast -------------------------------------------------------------------------------

type Mode = 'dark' | 'light';
function rgb(c: string, over?: [number, number, number]): [number, number, number] {
  const hex = /^#([0-9a-f]{6})$/i.exec(c);
  if (hex) return [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16)) as [number, number, number];
  const m = /^rgba?\(([^)]+)\)$/.exec(c);
  if (!m) throw new Error(`not a colour: ${c}`);
  const [r, g, b, a = 1] = m[1].split(',').map((x) => parseFloat(x));
  const base = over ?? [0, 0, 0];
  return [r, g, b].map((v, i) => v * a + base[i] * (1 - a)) as [number, number, number];
}
const lum = ([r, g, b]: [number, number, number]) => {
  const f = (v: number) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
};
export function contrast(mode: Mode, fg: keyof typeof colors.dark, bg: keyof typeof colors.dark): number {
  const c = colors[mode];
  const base = rgb(c.bg);
  const back = rgb(c[bg], base);
  const front = rgb(c[fg], back);
  const [a, b] = [lum(front), lum(back)].sort((x, y) => y - x);
  return (a + 0.05) / (b + 0.05);
}

// Text the screens draw, on the surfaces they draw it on.
const TEXT: [keyof typeof colors.dark, keyof typeof colors.dark][] = [
  ['text', 'bg'], ['text', 'surface'], ['text', 'sunken'], ['text2', 'bg'], ['text2', 'surface'], ['text2', 'sunken'],
  ['muted', 'bg'], ['muted', 'surface'], ['muted', 'sunken'], ['onBrand', 'brand'], ['onAccent', 'accent'], ['brandText', 'bg'], ['brandText', 'sunken'],
  ['success', 'bg'], ['success', 'surface'], ['warning', 'bg'], ['warning', 'surface'], ['warning', 'warningTint'],
  ['bg', 'text'], ['race', 'raceTint'],
  // A tonal button's label on its fill (ui/Button), and a problem said on a sunken tile (watch/WatchCard).
  ['text', 'button'], ['warning', 'sunken'],
];
// Controls and marks: outlines, type bars, icons, chart lines.
const UI: [keyof typeof colors.dark, keyof typeof colors.dark][] = [
  ['muted', 'bg'], ['muted', 'surface'], ['text', 'surface'], ['brand', 'bg'],
  // The accent: the Block timeline's current week on its card, and every primary button's fill (kind="accent") as a mark.
  // And every surface it sits on: the sunken card (the "Now" row's tint) and the warning banner it replaces while a move waits.
  ['accent', 'surface'], ['accent', 'bg'], ['accent', 'sunken'], ['accent', 'warningTint'],
  ['cEasy', 'surface'], ['cTempo', 'surface'], ['cInt', 'surface'], ['cLong', 'surface'], ['cStr', 'surface'],
  ['warning', 'surface'], ['success', 'surface'],
  // A switch (ui/NativeSwitch switchColors). Off, both platforms: the track on its row, the thumb on the track.
  ['muted', 'surface'], ['surface', 'muted'],
  // On, iOS: the thumb on the success track. On, Android (Material 3's roles): the text-colour track on its row, the background-colour thumb on it.
  ['surface', 'success'], ['text', 'surface'], ['bg', 'text'],
];

describe.each(['dark', 'light'] as const)('contrast, %s', (mode) => {
  it.each(TEXT)('%s text on %s is at least 4.5:1', (fg, bg) => {
    expect(contrast(mode, fg, bg)).toBeGreaterThanOrEqual(4.5);
  });
  it.each(UI)('%s marks on %s are at least 3:1', (fg, bg) => {
    expect(contrast(mode, fg, bg)).toBeGreaterThanOrEqual(3);
  });
});

// The accent, with its real numbers (WCAG 2.x). Light is #B04F0A with a #FFFFFF label, dark is #FF8A3D with a #161614 label. The
// label is text (4.5:1); the fill is a non-text mark (3:1) on every surface it sits on. The accent is never used as text itself
// (scripts/check-colours.js keeps it to the button, the FAB and the timeline), so its own 4.5:1 against a surface is not asked,
// and the one surface it would not reach it on, the light sunken card (4.40), is a mark and not text.
describe('the accent in light and dark, with the numbers', () => {
  it('is #B04F0A on white-labelled fill in light and #FF8A3D with a #161614 label in dark', () => {
    expect([colors.light.accent, colors.light.onAccent, colors.dark.accent, colors.dark.onAccent]).toEqual(['#B04F0A', '#FFFFFF', '#FF8A3D', '#161614']);
  });
  it.each([
    ['light', 'onAccent', 'accent', 5.29, 4.5],
    ['light', 'accent', 'bg', 4.81, 3],
    ['light', 'accent', 'surface', 5.29, 3],
    ['light', 'accent', 'sunken', 4.4, 3],
    ['light', 'accent', 'warningTint', 4.88, 3],
    ['dark', 'onAccent', 'accent', 7.73, 4.5],
    ['dark', 'accent', 'bg', 7.73, 3],
    ['dark', 'accent', 'surface', 6.8, 3],
    ['dark', 'accent', 'sunken', 6.04, 3],
    ['dark', 'accent', 'warningTint', 6.47, 3],
  ] as const)('%s: %s on %s is %f:1 (needs %f)', (mode, fg, bg, expected, need) => {
    const got = contrast(mode, fg, bg);
    expect(got).toBeGreaterThanOrEqual(need);
    expect(got).toBeCloseTo(expected, 1);
    expect(Math.abs(got - expected)).toBeLessThan(0.01);
  });
});
