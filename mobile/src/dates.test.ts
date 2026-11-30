// No frozen dates in what ships. The sample is dated from the device (features/sample/), so
// no source file holds a calendar date of its own, and no file says the London Marathon is on
// a Saturday: its weekday is printed from the race's date. Tests, the frozen persona the tests
// use (testing/) and the engines' own fixtures (written by scripts/domain_fixtures.py, with an
// anchor to move them by) may.
import { describe, expect, it } from '@jest/globals';
import fs from 'fs';
import path from 'path';

const SRC = __dirname;
// The one table of real dates: the London Marathon, by year (features/sample/race.ts).
const ALLOWED = new Set([path.join('features', 'sample', 'race.ts')]);

function sources(dir = SRC): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) return e.name === 'testing' || e.name === '__matrix__' ? [] : sources(p);
    return /\.tsx?$/.test(e.name) && !/\.test\./.test(e.name) ? [p] : [];
  });
}

describe('what ships holds no frozen date', () => {
  const files = sources();
  it('no calendar date is written into a source file (the sample moves with the device\'s day)', () => {
    expect(files.length).toBeGreaterThan(100);
    const found = files.filter((f) => !ALLOWED.has(path.relative(SRC, f)))
      .flatMap((f) => (fs.readFileSync(f, 'utf8').match(/\b20\d\d-\d\d-\d\d\b/g) ?? []).map((d) => `${path.relative(SRC, f)}: ${d}`));
    expect(found).toEqual([]);
  });
  it('no source file says the London Marathon is on a Saturday (it is a Sunday, and said from its own date)', () => {
    const found = files.filter((f) => /Sat(urday)? 24 Apr/.test(fs.readFileSync(f, 'utf8'))).map((f) => path.relative(SRC, f));
    expect(found).toEqual([]);
  });
  it('the persona the tests use has the race on its Sunday too', () => {
    for (const f of ['plan.ts', 'today.ts']) expect(fs.readFileSync(path.join(SRC, 'testing', 'persona', f), 'utf8')).not.toMatch(/Sat 24 Apr/);
  });
});
