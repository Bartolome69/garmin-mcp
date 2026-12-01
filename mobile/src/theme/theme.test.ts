import { describe, expect, it } from '@jest/globals';
import { Platform } from 'react-native';

import { derived, withAlpha, ZONE_OPACITY } from './derived';
import { resolveScheme } from './ThemeProvider';
import { colors } from './tokens';
import { FONT_FILES, MAX_FONT_SCALE, TABULAR, typeStyle, type TypeVariant } from './typography';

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

const APPROVED = ['bg', 'surface', 'sunken', 'hairline', 'button', 'text', 'text2', 'muted', 'brand', 'brandText',
  'onBrand', 'accent', 'onAccent', 'success', 'warning', 'warningTint', 'cEasy', 'cTempo', 'cInt', 'cLong', 'cStr', 'cRest', 'race',
  'raceTint', 'band'];

describe('tokens', () => {
  it('are exactly the approved set in both modes', () => {
    expect(Object.keys(colors.dark)).toEqual(APPROVED);
    expect(Object.keys(colors.light)).toEqual(APPROVED);
  });
  it('race is brand-text', () => {
    expect(colors.dark.race).toBe(colors.dark.brandText);
    expect(colors.light.race).toBe(colors.light.brandText);
  });
});

describe('derived values', () => {
  it('fade a token without a new literal', () => {
    expect(withAlpha('#161614', 0.7)).toBe('rgba(22, 22, 20, 0.7)');
    expect(() => withAlpha('rgba(1, 2, 3, 0.5)', 0.5)).toThrow();
  });
  it('scrim is bg at 70% in dark and text at 35% in light', () => {
    expect(derived('dark').scrim).toBe(withAlpha(colors.dark.bg, 0.7));
    expect(derived('light').scrim).toBe(withAlpha(colors.light.text, 0.35));
  });
  it('HR zones are text at 20/35/55/75/100%', () => {
    expect(ZONE_OPACITY).toEqual([0.2, 0.35, 0.55, 0.75, 1]);
    expect(derived('dark').zones).toEqual(ZONE_OPACITY.map((a) => withAlpha(colors.dark.text, a)));
  });
  it('badge tints are a token at 18%', () => {
    expect(derived('light').tint('cInt')).toBe(withAlpha(colors.light.cInt, 0.18));
  });
});

describe('appearance', () => {
  it('follows the system unless overridden', () => {
    expect(resolveScheme('system', 'light')).toBe('light');
    expect(resolveScheme('system', 'dark')).toBe('dark');
    expect(resolveScheme('system', null)).toBe('dark');
    expect(resolveScheme('light', 'dark')).toBe('light');
    expect(resolveScheme('dark', 'light')).toBe('dark');
  });
});

describe('type', () => {
  const VARIANTS: TypeVariant[] = ['largeTitle', 'title', 'headline', 'body', 'callout', 'subhead', 'footnote', 'caption', 'kicker', 'stepTarget', 'coach'];

  // Milestone 14: the serif only for the Coach's words; everything else is the system sans.
  it.each(['ios', 'android'])('on %s every variant is the system sans except coach, the serif', (platform) => {
    for (const v of VARIANTS) {
      expect([v, typeStyle(v, platform).fontFamily]).toEqual([v, v === 'coach' ? 'SourceSerif4_400Regular' : undefined]);
    }
    expect(FONT_FILES).toEqual({ serif: 'SourceSerif4_400Regular' });
  });

  it('kickers and step targets keep their look without a face of their own: caps and weight, tabular figures', () => {
    for (const platform of ['ios', 'android']) {
      expect(typeStyle('kicker', platform)).toMatchObject({ textTransform: 'uppercase', fontWeight: '600', letterSpacing: 0.6 });
      expect(typeStyle('stepTarget', platform).fontVariant).toEqual(['tabular-nums']);
    }
  });

  it('the app loads one font file, the serif', () => {
    const layout = fs.readFileSync(path.join(SRC, 'app', '_layout.tsx'), 'utf8');
    expect([...layout.matchAll(/@expo-google-fonts\/([a-z0-9-]+)\/(\w+)/g)].map((m) => `${m[1]}/${m[2]}`)).toEqual(['source-serif-4/400Regular']);
    expect(/useFonts\(\{ SourceSerif4_400Regular \}\)/.test(layout)).toBe(true);
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const deps = Object.keys((require('../../package.json') as { dependencies: Record<string, string> }).dependencies);
    expect(deps.filter((d) => d.startsWith('@expo-google-fonts/'))).toEqual(['@expo-google-fonts/source-serif-4']);
  });

  it('no file sets a font family but the type scale and the chart labels (which name the sans, never the serif)', () => {
    const setters = sources().filter((f) => /fontFamily/.test(fs.readFileSync(f, 'utf8'))).map(rel);
    expect(setters).toEqual(['theme/typography.ts', 'ui/SvgText.tsx']);
    expect(/FONT_FILES|SourceSerif/.test(fs.readFileSync(path.join(SRC, 'ui', 'SvgText.tsx'), 'utf8'))).toBe(false);
  });

  // Where the Coach's own words are drawn. Anything else in the serif is a mistake: app copy
  // about the Coach (its empty-state intro, its settings) is the system sans.
  const COACH_WORDS: Record<string, string[]> = {
    'features/coach/CoachView.tsx': ['reply-text-'],          // a reply in the thread
    'features/today/ReadinessStrip.tsx': ['coach-line'],      // Today's coach line
    'features/plan/SessionDetailView.tsx': ['coachNote'],     // a session's note
    'features/watch/DiffView.tsx': ['coachNote'],             // a proposal's note
    'features/onboarding/views.tsx': ['coachNote'],           // the reveal's note
    'features/run/RunView.tsx': ['debrief-text'],             // a run's debrief
  };
  it('the serif is only where the Coach’s own words are drawn', () => {
    const used: Record<string, string[]> = {};
    for (const f of sources()) {
      const lines = fs.readFileSync(f, 'utf8').split('\n').filter((l) => /variant=["']coach["']|variant: 'coach'/.test(l));
      if (lines.length) used[rel(f)] = lines;
    }
    expect(Object.keys(used).sort()).toEqual(Object.keys(COACH_WORDS).sort());
    for (const [file, lines] of Object.entries(used)) {
      expect([file, lines.length]).toEqual([file, 1]);
      expect(COACH_WORDS[file].some((mark) => lines[0].includes(mark))).toBe(true);
    }
  });
  it(`follows the platform's scale (${Platform.OS})`, () => {
    expect(typeStyle('largeTitle').fontSize).toBe(Platform.OS === 'ios' ? 34 : 28);
  });
  it('scales to 200% and has tabular numbers', () => {
    expect(MAX_FONT_SCALE).toBe(2);
    expect(TABULAR.fontVariant).toEqual(['tabular-nums']);
  });
});
