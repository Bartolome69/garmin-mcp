// The shared image's words (milestone 15): the golden examples shared with the web build, in
// both unit systems, with paces on and off, and the cases that aren't shared at all.
import { describe, expect, it } from '@jest/globals';

import { addDays, dayDate } from '../../domain/format';
import { PINNED_TODAY as TODAY } from '../../testing/sample';
import type { PlanSession, SessionDetail, StepItem, StepRow } from '../plan/model';
import { dateLineOf, hasTargetsIn, noun, shareCardOf, timeOf, titleOf, tomorrowOf } from './model';
import { distanceWords, mi, milesAmount, milesText, paceRange } from './units';

const TOMORROW = addDays(TODAY, 1);
const LATER = addDays(TODAY, 5);

const pace = (a: number, b: number): StepRow['target'] => ({ kind: 'pace', zone: null, range: [a, b] });
const row = (kind: StepRow['kind'], name: string, detail: string, target: StepRow['target'] = { kind: 'none' }): StepRow => ({ kind, name, detail, target });
const warm = (min: number) => row('warmup', 'Warm-up', `${min} min easy`, { kind: 'pace', zone: 'easy', range: [330, 345] });
const cool = (min: number) => row('cooldown', 'Cool-down', `${min} min easy`, { kind: 'pace', zone: 'easy', range: [330, 345] });

function session(o: Partial<PlanSession> & { steps?: StepItem[]; meta?: string }): PlanSession {
  const { steps, meta, ...rest } = o;
  const detail: SessionDetail | null = steps || meta ? { meta: meta ?? '', structure: [], legend: [], steps: steps ?? [], adjustable: true } : null;
  return { id: 's', date: TOMORROW, type: 'easy', typeLabel: 'Easy', title: 'Easy run', sub: '', distanceKm: 8, done: false, watch: null, detail, ...rest };
}

/** 1. Intervals: 11 km, 56 min, 5 × 1 km at 4:05–4:15 with 2 min jogs. */
const intervals = () => session({
  type: 'intervals', typeLabel: 'Intervals', title: 'Intervals 5 × 1 km', distanceKm: 11,
  meta: `${dayDate(TOMORROW)} · 11 km · about 56 min`,
  steps: [warm(15), { kind: 'repeat', times: 5, steps: [row('work', '1 km', 'Hard, controlled', pace(245, 255)), row('recovery', '2 min jog', 'Recover', { kind: 'easy' })] }, cool(10)],
});
/** 2. Tempo, 11.8 km, 62 min, 3 × 2 km at 4:27–4:47. */
const tempo = () => session({
  type: 'tempo', typeLabel: 'Tempo', title: 'Marathon pace 3 × 2 km', date: addDays(TODAY, 5), distanceKm: 11.8,
  meta: `${dayDate(addDays(TODAY, 5))} · 11.8 km · about 62 min`,
  steps: [warm(15), { kind: 'repeat', times: 3, steps: [row('work', '2 km', 'Marathon pace', pace(267, 287)), row('recovery', '3 min jog', 'Recover', { kind: 'easy' })] }, cool(10)],
});
/** 3. Easy 8 km today. */
const easy = () => session({
  date: TODAY, distanceKm: 8, meta: `${dayDate(TODAY)} · 8 km · about 44 min`,
  steps: [row('work', '8 km', 'Easy, conversational', pace(310, 320))],
});

const opts = (o: Partial<{ today: string; units: 'km' | 'mi'; targets: boolean }> = {}) => ({ today: TODAY, units: 'km' as const, targets: false, ...o });
const texts = (s: PlanSession, o = opts()) => shareCardOf(s, o).lines.map((l) => l.text);

describe('the date line', () => {
  it('says today and tomorrow, and a later day by its weekday and date', () => {
    expect(dateLineOf(TODAY, TODAY)).toBe(`TODAY · ${dayDate(TODAY).toUpperCase()}`);
    expect(dateLineOf(TOMORROW, TODAY)).toBe(`TOMORROW · ${dayDate(TOMORROW).toUpperCase()}`);
    expect(dateLineOf(LATER, TODAY)).toBe(dayDate(LATER).toUpperCase());
    expect(dateLineOf(TOMORROW, TODAY)).toMatch(/^TOMORROW · [A-Z]{3} \d{1,2} [A-Z]{3}$/);
  });
  it('is the same on a Sunday: tomorrow is next week\'s Monday', () => {
    const sunday = addDays(TODAY, 2);
    expect(dateLineOf(addDays(sunday, 1), sunday)).toMatch(/^TOMORROW · MON /);
  });
});

describe('golden 1: intervals', () => {
  it('paces off: the plain words, no numbers but amounts', () => {
    const m = shareCardOf(intervals(), opts());
    expect(m.dateLine).toBe(`TOMORROW · ${dayDate(TOMORROW).toUpperCase()}`);
    expect(m.title).toBe('Intervals 5 × 1 km');
    expect(m.chip).toEqual({ type: 'intervals', label: 'Intervals' });
    expect(m.distance).toBe('11 km');
    expect(m.time).toBe('about 56 min');
    expect(m.lines.map((l) => l.text)).toEqual(['Warm-up 15 min easy', '5 × 1 km hard', '2 min jog between', 'Cool-down 10 min easy']);
    expect(m.lines.map((l) => l.role)).toEqual(['easy', 'work', 'rec', 'easy']);
    expect(m.hasTargets).toBe(true);
    expect(m.shareable).toBe(true);
  });
  it('paces on: the work line carries its own target, nothing else does', () => {
    expect(texts(intervals(), opts({ targets: true }))).toEqual(['Warm-up 15 min easy', '5 × 1 km hard · 4:05–4:15 /km', '2 min jog between', 'Cool-down 10 min easy']);
  });
  it('miles: amounts in km and paces per km are converted', () => {
    const m = shareCardOf(intervals(), opts({ units: 'mi', targets: true }));
    expect(m.distance).toBe('6.8 mi');
    expect(m.lines[1].text).toBe('5 × 0.6 mi hard · 6:34–6:50 /mi');
    expect(texts(intervals(), opts({ units: 'mi' }))[1]).toBe('5 × 0.6 mi hard');
  });
  it('the alt text says what the image shows', () => {
    expect(shareCardOf(intervals(), opts()).alt).toBe(
      `Tomorrow, ${dayDate(TOMORROW)}. Intervals 5 × 1 km. Intervals. 11 km. About 56 min. Warm-up 15 min easy. 5 × 1 km hard. 2 min jog between. Cool-down 10 min easy.`);
  });
  it('the shape bar comes from the structure, with at least two parts', () => {
    const s = intervals();
    s.detail!.structure = [{ part: 'wu', weight: 15 }, { part: 'work', weight: 25 }, { part: 'rec', weight: 6 }, { part: 'cd', weight: 10 }];
    expect(shareCardOf(s, opts()).bar).toEqual([{ role: 'easy', weight: 15 }, { role: 'work', weight: 25 }, { role: 'rec', weight: 6 }, { role: 'easy', weight: 10 }]);
    s.detail!.structure = [{ part: 'easy', weight: 1 }];
    expect(shareCardOf(s, opts()).bar).toEqual([]);
  });
});

describe('golden 2: tempo', () => {
  it('has no effort word on the work line, and a later day is just its date', () => {
    const m = shareCardOf(tempo(), opts());
    expect(m.dateLine).toBe(dayDate(addDays(TODAY, 5)).toUpperCase());
    expect(m.lines.map((l) => l.text)).toEqual(['Warm-up 15 min easy', '3 × 2 km', '3 min jog between', 'Cool-down 10 min easy']);
    expect(m.chip.label).toBe('Tempo');
  });
  it('paces on adds the target to the second line', () => {
    expect(texts(tempo(), opts({ targets: true }))[1]).toBe('3 × 2 km · 4:27–4:47 /km');
  });
});

describe('golden 3 and 4: easy and long', () => {
  it('an easy run says easy, and a pace when paces are on', () => {
    expect(shareCardOf(easy(), opts()).dateLine).toMatch(/^TODAY · /);
    expect(texts(easy())).toEqual(['8 km easy']);
    expect(texts(easy(), opts({ targets: true }))).toEqual(['8 km easy · 5:10–5:20 /km']);
  });
  it('a long run that is one plain step has no panel and no bar', () => {
    const long = session({ type: 'long', typeLabel: 'Long run', title: 'Long run 17 km', distanceKm: 17, meta: 'x · 17 km · about 1 h 35 min',
      steps: [row('work', '17 km', 'Easy, conversational')] });
    const m = shareCardOf(long, opts());
    expect(m.lines).toEqual([]);
    expect(m.bar).toEqual([]);
    expect(m.distance).toBe('17 km');
    expect(m.time).toBe('about 1 h 35 min');
  });
});

describe('golden 5 to 8', () => {
  it('a race is shared as the race, with no panel', () => {
    const race = session({ type: 'race', typeLabel: 'Race', title: 'Race: London Marathon', distanceKm: 42.2, date: addDays(TODAY, 90), meta: 'x · 42.2 km · about 3 h 25 min' });
    const m = shareCardOf(race, opts());
    expect(m.title).toBe('London Marathon');
    expect(m.dateLine).toBe(dayDate(addDays(TODAY, 90)).toUpperCase());
    expect(m.chip).toEqual({ type: 'race', label: 'Race' });
    expect(m.distance).toBe('42.2 km');
    expect(m.time).toBe('about 3 h 25 min');
    expect(m.lines).toEqual([]);
    expect(m.bar).toEqual([]);
    expect(m.shareable).toBe(true);
  });
  it('strength: the time only, exercise lines, no bar, no targets', () => {
    const s = session({ type: 'strength', typeLabel: 'Strength', title: 'Strength 40 min', distanceKm: null, meta: 'x · about 40 min',
      steps: [row('work', 'Goblet squat', '3 × 10', pace(300, 310)), row('work', 'Plank', 'Plank')] });
    const m = shareCardOf(s, opts({ targets: true }));
    expect(m.distance).toBeNull();
    expect(m.time).toBe('about 40 min');
    expect(m.lines.map((l) => l.text)).toEqual(['Goblet squat · 3 × 10', 'Plank']);
    expect(m.bar).toEqual([]);
    expect(m.hasTargets).toBe(false);
    expect(noun('strength')).toBe('session');
    expect(noun('long')).toBe('run');
  });
  it('a title with a pace loses it when paces are off, and keeps it when on', () => {
    expect(titleOf('Easy 8 km @ 5:30', false)).toBe('Easy 8 km');
    expect(titleOf('Easy 8 km @ 5:30', true)).toBe('Easy 8 km @ 5:30');
    expect(titleOf('Tempo 20 min at 4:20–4:30 /km', false)).toBe('Tempo 20 min');
    expect(titleOf('Steady 40 min · 142–155 bpm', false)).toBe('Steady 40 min');
    expect(titleOf('Bike 45 min @ 210–230 W', false)).toBe('Bike 45 min');
    expect(titleOf('Intervals 5 × 1 km', false)).toBe('Intervals 5 × 1 km');
  });
  it('ten lines show five and say how many more', () => {
    const many = Array.from({ length: 10 }, (_, i) => row('work', `${i + 1} km`, 'Steady'));
    const m = shareCardOf(session({ type: 'tempo', typeLabel: 'Tempo', title: 'Many', distanceKm: 55, meta: 'x · about 5 h', steps: many }), opts());
    expect(m.lines).toHaveLength(6);
    expect(m.lines.slice(0, 5).map((l) => l.text)).toEqual(['1 km', '2 km', '3 km', '4 km', '5 km']);
    expect(m.lines[5]).toEqual({ text: '+ 5 more steps', role: 'more' });
    expect(m.more).toBe(5);
    // exactly six lines is shown whole
    expect(shareCardOf(session({ type: 'tempo', distanceKm: 55, steps: many.slice(0, 6) }), opts()).lines).toHaveLength(6);
    expect(shareCardOf(session({ type: 'tempo', distanceKm: 55, steps: many.slice(0, 6) }), opts()).more).toBe(0);
  });
});

describe('paces off hides every pace, heart-rate and power number', () => {
  it('no m:ss, bpm or W anywhere in the lines, title or alt text', () => {
    const s = intervals();
    s.title = 'Intervals 5 × 1 km @ 4:10';
    s.detail!.steps = [warm(15), { kind: 'repeat', times: 5, steps: [row('work', '1 km', 'Hard', { kind: 'hr', range: [165, 175] }), row('recovery', '2 min jog', 'Recover')] }, cool(10)];
    for (const targets of [false]) {
      const m = shareCardOf(s, opts({ targets }));
      const everything = [m.title, m.alt, ...m.lines.map((l) => l.text)].join(' | ');
      expect(everything).not.toMatch(/\d:\d\d|bpm|\bW\b/);
    }
    expect(shareCardOf(s, opts({ targets: true })).lines[1].text).toBe('5 × 1 km hard · 165–175 bpm');
  });
  it('a session with no targets reports none, and "paces on" changes nothing', () => {
    const plain = session({ type: 'long', steps: [row('work', '17 km', 'Easy'), row('cooldown', 'Cool-down', '5 min easy')] });
    expect(hasTargetsIn(plain)).toBe(false);
    expect(shareCardOf(plain, opts({ targets: true })).alt).toBe(shareCardOf(plain, opts({ targets: false })).alt);
  });
  it('warm-up, cool-down and jogs never carry a target, even with paces on', () => {
    const l = texts(intervals(), opts({ targets: true }));
    expect(l[0]).not.toMatch(/·/);
    expect(l[2]).not.toMatch(/·/);
    expect(l[3]).not.toMatch(/·/);
  });
});

describe('who gets a share, and who does not', () => {
  it('a rest day, a recorded run and a day that has passed are not shareable', () => {
    expect(shareCardOf(session({ type: 'rest', typeLabel: 'Rest', title: 'Rest day', distanceKm: null }), opts()).shareable).toBe(false);
    expect(shareCardOf(session({ done: true }), opts()).shareable).toBe(false);
    expect(shareCardOf(session({ date: addDays(TODAY, -1) }), opts()).shareable).toBe(false);
    expect(shareCardOf(session({ date: TODAY }), opts()).shareable).toBe(true);
  });
  it('a session with no detail still shares its title, chip and distance', () => {
    const m = shareCardOf(session({ detail: null }), opts());
    expect(m.lines).toEqual([]);
    expect(m.time).toBeNull();
    expect(m.distance).toBe('8 km');
    expect(m.alt).toMatch(/^Tomorrow, .*\. Easy run\. Easy\. 8 km\.$/);
  });
  it('time is read from the session\'s own "about" words', () => {
    expect(timeOf(session({ meta: 'Wed 2 Dec · 9.5 km · about 48 min' }))).toBe('about 48 min');
    expect(timeOf(session({ meta: 'Wed 2 Dec · 9.5 km' }))).toBeNull();
    expect(timeOf(session({ detail: null }))).toBeNull();
  });
});

describe('tomorrow from Today\'s week', () => {
  const day = (date: string, status: 'planned' | 'rest' | 'done', type: 'easy' | 'rest' = 'easy') =>
    ({ date, letter: 'M', day: 1, type, label: 'x', status, today: false });
  const vm = (days: ReturnType<typeof day>[]) => ({ date: TODAY, week: { days } }) as never;
  it('is tomorrow\'s day when it is planned', () => {
    expect(tomorrowOf(vm([day(TOMORROW, 'planned')]))?.date).toBe(TOMORROW);
  });
  it('is nothing for a rest day, a done day, or a day that is not in the week (a Sunday)', () => {
    expect(tomorrowOf(vm([day(TOMORROW, 'rest', 'rest')]))).toBeNull();
    expect(tomorrowOf(vm([day(TOMORROW, 'done')]))).toBeNull();
    expect(tomorrowOf(vm([day(TODAY, 'planned')]))).toBeNull();
  });
});

describe('units', () => {
  it('converts as the share page does', () => {
    expect(mi(11)).toBe(6.8);
    expect(mi(42.2)).toBe(26.2);
    expect(mi(1)).toBe(0.6);
    expect(distanceWords(9.5, 'km')).toBe('9.5 km');
    expect(distanceWords(11, 'km')).toBe('11 km');
    expect(distanceWords(10, 'mi')).toBe('6.2 mi');
    expect(paceRange([245, 255], 'km')).toBe('4:05–4:15 /km');
    expect(paceRange([245, 255], 'mi')).toBe('6:34–6:50 /mi');
  });
  it('leaves metres and minutes alone, and converts written lines', () => {
    expect(milesAmount('400 m')).toBe('400 m');
    expect(milesAmount('15 min')).toBe('15 min');
    expect(milesAmount('2 km')).toBe('1.2 mi');
    expect(milesText('5 × 1 km hard · 4:05–4:15 /km')).toBe('5 × 0.6 mi hard · 6:34–6:50 /mi');
  });
});
