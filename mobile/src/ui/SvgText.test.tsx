import { describe, expect, it } from '@jest/globals';

import { chartFontFamily, SANS_STACK } from './SvgText';

// eslint-disable-next-line @typescript-eslint/no-require-imports
const fs = require('fs') as typeof import('fs');
// eslint-disable-next-line @typescript-eslint/no-require-imports
const path = require('path') as typeof import('path');
const SRC = path.join(__dirname, '..');
const sources = (dir: string = SRC): string[] => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
  const p = path.join(dir, e.name);
  if (e.isDirectory()) return e.name === '__snapshots__' ? [] : sources(p);
  return /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [p] : [];
});

describe('chart labels are the system sans', () => {
  it('the web names a sans stack (an SVG text with no family is a serif there); native uses the platform font', () => {
    expect(chartFontFamily('web')).toBe(SANS_STACK);
    expect(SANS_STACK.endsWith('sans-serif')).toBe(true);
    expect(/times|serif 4/i.test(SANS_STACK)).toBe(false);
    expect(chartFontFamily('ios')).toBeUndefined();
    expect(chartFontFamily('android')).toBeUndefined();
  });
  it('no screen draws SVG text straight from react-native-svg: they all go through ui/SvgText', () => {
    const raw = sources().filter((f) => !/ui[\\/]SvgText\.tsx$/.test(f) && /Text as \w+[^;]*from 'react-native-svg'/.test(fs.readFileSync(f, 'utf8')));
    expect(raw.map((f) => path.relative(SRC, f))).toEqual([]);
  });
});
