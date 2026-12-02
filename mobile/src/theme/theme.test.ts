import { describe, expect, it } from '@jest/globals';

import { colors } from './calm';
import { derived, withAlpha, ZONE_OPACITY } from './derived';
import { MAX_FONT_SCALE, TABULAR, typeStyle, type TypeVariant } from './typography';

// eslint-disable-next-line @typescript-eslint/no-require-imports
const fs = require('fs') as typeof import('fs');
// eslint-disable-next-line @typescript-eslint/no-require-imports
const path = require('path') as typeof import('path');
const SRC = path.join(__dirname, '..');
const sources = (dir: string = SRC): string[] => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
  const p = path.join(dir, e.name);
  if (e.isDirectory()) return e.name === '__matrix__' || e.name === '__snapshots__' ? [] : sources(p);
  return /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [p] : [];
});
const rel = (p: string) => path.relative(SRC, p).split(path.sep).join('/');

describe('derived values', () => {
  it('fade a token without a new literal', () => {
    expect(withAlpha('#161614', 0.7)).toBe('rgba(22, 22, 20, 0.7)');
    expect(() => withAlpha('rgba(1, 2, 3, 0.5)', 0.5)).toThrow();
  });
  it('pressed is text at 8%, a quiet fill is text at 10%, the scrim is bg at 60%', () => {
    const d = derived();
    expect(d.pressed).toBe(withAlpha(colors.text, 0.08));
    expect(d.band).toBe(withAlpha(colors.text, 0.1));
    expect(d.scrim).toBe(withAlpha(colors.bg, 0.6));
  });
  it('HR zones are text at 20/35/55/75/100%', () => {
    expect(ZONE_OPACITY).toEqual([0.2, 0.35, 0.55, 0.75, 1]);
    expect(derived().zones).toEqual(ZONE_OPACITY.map((a) => withAlpha(colors.text, a)));
  });
  it('badge tints are a token at 18%, for colours and session types alike', () => {
    expect(derived().tint('quality')).toBe(withAlpha('#F2A35E', 0.18));
    expect(derived().tint('good')).toBe(withAlpha(colors.good, 0.18));
  });
});

describe('type', () => {
  const VARIANTS: TypeVariant[] = ['t28', 't20', 't15', 't12', 'label'];

  it('is four sizes and the caps label', () => {
    expect(VARIANTS.map((v) => typeStyle(v).fontSize)).toEqual([28, 20, 15, 12, 12]);
  });

  it('every variant is the system sans: no font family is set but by the chart labels', () => {
    for (const v of VARIANTS) expect(typeStyle(v).fontFamily).toBeUndefined();
    const setters = sources().filter((f) => /fontFamily/.test(fs.readFileSync(f, 'utf8'))).map(rel);
    expect(setters).toEqual(['ui/SvgText.tsx']);
  });

  it('the label is 12 pt caps with tracking; a number is set in tabular figures', () => {
    expect(typeStyle('label')).toMatchObject({ fontSize: 12, textTransform: 'uppercase', letterSpacing: 1 });
    expect(TABULAR.fontVariant).toEqual(['tabular-nums']);
  });

  it('the app loads no font file (no serif, no extra face)', () => {
    const layout = fs.readFileSync(path.join(SRC, 'app', '_layout.tsx'), 'utf8');
    expect(/useFonts|expo-google-fonts/.test(layout)).toBe(false);
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const deps = Object.keys((require('../../package.json') as { dependencies: Record<string, string> }).dependencies);
    expect(deps.filter((d) => d.startsWith('@expo-google-fonts/'))).toEqual([]);
  });

  it('scales to 200%', () => {
    expect(MAX_FONT_SCALE).toBe(2);
  });
});

describe('dark only', () => {
  it('nothing in the app follows the system appearance or offers a light mode', () => {
    for (const f of sources()) {
      if (rel(f).startsWith('theme/')) continue;
      const text = fs.readFileSync(f, 'utf8');
      expect([rel(f), /useColorScheme|resolveScheme|setAppearance|colors\.light\b/.test(text)]).toEqual([rel(f), false]);
    }
    const app = JSON.parse(fs.readFileSync(path.join(SRC, '..', 'app.json'), 'utf8')) as { expo: { userInterfaceStyle?: string } };
    expect(app.expo.userInterfaceStyle).toBe('dark');
  });
});
