import { describe, expect, it } from '@jest/globals';

import { colors } from './calm';
import { derived, withAlpha, ZONE_OPACITY } from './derived';
import { FONT_FILES, fontFace, MAX_FONT_SCALE, TABULAR, typeStyle, withFace, type TypeVariant } from './typography';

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
    expect(derived().tint('quality')).toBe(withAlpha('#E8A15F', 0.18));
    expect(derived().tint('good')).toBe(withAlpha(colors.good, 0.18));
  });
});

describe('type', () => {
  const VARIANTS: TypeVariant[] = ['t34', 't28', 't20', 't15', 't12', 'label'];

  it('is the scale and the kicker label', () => {
    expect(VARIANTS.map((v) => typeStyle(v).fontSize)).toEqual([34, 28, 20, 15, 12, 12]);
  });

  it('is Geist: the face follows the weight, and the weight is reset so Android draws no fake bold', () => {
    expect(fontFace('sans', '400')).toBe('Geist-Regular');
    expect(fontFace('sans', '600')).toBe('Geist-SemiBold');
    expect(fontFace('sans', '700')).toBe('Geist-Bold');
    expect(fontFace('sans', 'bold')).toBe('Geist-Bold');
    expect(fontFace('mono')).toBe('GeistMono-Regular');
    expect(withFace({ fontSize: 15, fontWeight: '600' })).toEqual({ fontSize: 15, fontFamily: 'Geist-SemiBold', fontWeight: 'normal' });
    // Only the theme names a family, the inputs (BODY_FONT) and the chart labels.
    const setters = sources().filter((f) => /fontFamily/.test(fs.readFileSync(f, 'utf8'))).map(rel);
    for (const f of setters) {
      const text = fs.readFileSync(path.join(SRC, f), 'utf8');
      expect([f, f.startsWith('theme/') || f === 'ui/SvgText.tsx' || /fontFamily: BODY_FONT/.test(text)]).toEqual([f, true]);
    }
  });

  it('the label is the kicker: 12 pt Geist Mono caps, tracked 0.06em; a number is set in tabular figures', () => {
    expect(typeStyle('label')).toMatchObject({ fontSize: 12, textTransform: 'uppercase', letterSpacing: 0.72 });
    expect(TABULAR.fontVariant).toEqual(['tabular-nums']);
  });

  it('loads Geist and Geist Mono from the app’s own assets, nothing else (no serif, no Google Fonts)', () => {
    const layout = fs.readFileSync(path.join(SRC, 'app', '_layout.tsx'), 'utf8');
    expect(/useFonts\(FONT_FILES\)/.test(layout)).toBe(true);
    expect(Object.keys(FONT_FILES).every((k) => /^Geist(Mono)?-/.test(k))).toBe(true);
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
