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

const REPO = path.join(SRC, '..', '..');
const MONTH = '(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)';
// A calendar date in words ("Fri 27 Nov", "27 Nov") or digits; the old Saturday; a count of days to the race.
const FROZEN: [string, RegExp][] = [
  ['an ISO date', /\b20\d\d-\d\d-\d\d\b/],
  ['a weekday and a date in words', new RegExp(`\\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]* \\d{1,2} ${MONTH}\\b`)],
  ['a day and month (said without the year)', new RegExp(`(^|[^\\w])\\d{1,2} ${MONTH}\\b`)],
  ['London on a Saturday', /Sat(urday)? \d{1,2} Apr|Sat(urday)?\b.{0,30}London|London.{0,30}\bSat(urday)?\b/],
  ['a count of days to the race', /in \d+ days/],
];

describe('the device flows and the walkthroughs hold no frozen date either', () => {
  // The Maestro flows (e2e/) and the screen reader walkthroughs read the sample from the device's day.
  const files = [
    ...fs.readdirSync(path.join(SRC, '..', 'e2e')).filter((f) => /\.ya?ml$/.test(f)).map((f) => path.join('mobile', 'e2e', f)),
    path.join('docs', 'native-app', 'WALKTHROUGHS.md'),
  ];
  it('there are flows and a walkthrough to read', () => {
    expect(files.length).toBeGreaterThanOrEqual(6);
  });
  it.each(FROZEN.map(([what, re]) => [what, re] as const))('none says %s', (_what, re) => {
    const found = files.flatMap((f) => fs.readFileSync(path.join(REPO, f), 'utf8').split('\n')
      // Lines that are comments in a flow say what they replaced; the assertions and taps are what run.
      .filter((line) => !/^\s*#/.test(line))
      .filter((line) => re.test(line)).map((line) => `${f}: ${line.trim()}`));
    expect(found).toEqual([]);
  });
});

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

// A race's date is the day on the calendar. These are the ways a date goes through a time zone and
// comes out a day out in zones ahead of or behind UTC (a date string read as UTC midnight and printed
// in local time; a local midnight written as UTC; a date written by the platform's locale), so no
// shipped source holds them. The one zone-free way to add days (UTC arithmetic in domain/format.ts)
// is the only place a date is turned back into a string. Clock times (a timestamp's hour) are the
// phone's own and are not calendar dates; they are built from a number of milliseconds, which these
// patterns do not match.
describe('what ships does not read a calendar date through a time zone', () => {
  const files = sources();
  const PATTERNS: { what: string; re: RegExp; allowed?: string[] }[] = [
    { what: 'new Date(<a date string or a date held in a variable>): read as UTC midnight, then in local time', re: /new Date\(\s*(['"`]\d{4}-\d{2}-\d{2}|(iso|date|day|monday|start|starts|end|ends|raceDate)\s*\))/ },
    { what: 'toISOString().slice: a local date written as UTC (only domain/format.ts, over Date.UTC, does it)', re: /toISOString\(\)\s*\.slice/, allowed: [path.join('domain', 'format.ts')] },
    { what: 'a date written by the platform (toLocaleDateString, toLocaleTimeString, Intl.DateTimeFormat)', re: /toLocale(Date|Time)String|Intl\.DateTimeFormat/ },
  ];
  it.each(PATTERNS.map((p) => [p.what, p] as const))('no source has %s', (_what, p) => {
    const found = files.filter((f) => !(p.allowed ?? []).includes(path.relative(SRC, f)))
      .flatMap((f) => fs.readFileSync(f, 'utf8').split('\n').map((line, i) => ({ line, i, f }))
        .filter((l) => !/^\s*(\/\/|\*)/.test(l.line) && p.re.test(l.line)).map((l) => `${path.relative(SRC, l.f)}:${l.i + 1}: ${l.line.trim()}`));
    expect(found).toEqual([]);
  });
  it('the patterns catch what they are for', () => {
    expect(PATTERNS[0].re.test("new Date('2027-04-25')")).toBe(true);
    expect(PATTERNS[0].re.test('new Date(iso)')).toBe(true);
    expect(PATTERNS[0].re.test('new Date(ms)')).toBe(false);
    expect(PATTERNS[1].re.test('d.toISOString().slice(0, 10)')).toBe(true);
    expect(PATTERNS[2].re.test('d.toLocaleDateString()')).toBe(true);
  });
});
