// Whether the runner reads miles (Dec 5). One switch for the whole app: the server says it on every answer
// (X-Daash-Units: mi or km, api/client.ts), and everything a person reads is turned at the edge, here, the way
// the web app's D() and U() do. Distances stay km underneath (a session's distanceKm, a week's plannedKm, the
// plan the server stores): only what is drawn changes, never what is decided.
//
//   isMiles() / unitName()   the unit now (ui/useUnits.ts is the hook that redraws a screen when it changes)
//   distance(km)             a km figure as a number in the unit, one decimal
//   distanceText(km)         "6.2 mi" / "10 km", with a whole number's ".0" dropped
//   unitText(text)           a sentence written in km, in the unit (the same words as the server's miles_text)
//   paceSeconds(secPerKm)    a pace per km as seconds per unit, for mmss()
//
// Text (ui/Text.tsx) runs every string it draws through unitText, so a view model that writes "6 km easy" says
// "3.7 mi easy" for a miles runner without each screen knowing. A runner's own words (a session's title, a
// run's name) are drawn with `own` and left as written.
export const KM_PER_MI = 1.609344;
export const MILE_M = 1609.344;

export type Unit = 'km' | 'mi';

let current: Unit = 'km';
const listeners = new Set<() => void>();

export const isMiles = (): boolean => current === 'mi';
export const unitName = (): Unit => current;
/** "/km" or "/mi": the suffix of a pace. */
export const paceUnit = (): string => (current === 'mi' ? '/mi' : '/km');
/** "km" or "miles", for a heading ("Weekly km", "Weekly miles"). */
export const unitWord = (): string => (current === 'mi' ? 'miles' : 'km');

/** Sets the unit; anything but 'mi' or 'km' (a server that says nothing) changes nothing. Returns whether it changed. */
export function setUnits(unit: string | null | undefined): boolean {
  if ((unit !== 'mi' && unit !== 'km') || unit === current) return false;
  current = unit;
  for (const cb of [...listeners]) cb();
  return true;
}

const subscribe = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };

/** For ui/useUnits.ts: the hook that redraws a screen when the unit changes (kept out of here, which imports no UI). */
export { subscribe as subscribeUnits };

const one = (x: number): string => {
  const s = x.toFixed(1);
  return s.endsWith('.0') ? s.slice(0, -2) : s;
};

/** A km figure as a number in the runner's unit, to one decimal. */
export const distance = (km: number): number => (current === 'mi' ? Math.round((km / KM_PER_MI) * 10) / 10 : km);

/** "6.2 mi", "10 km": a km figure with its unit, a whole number's ".0" dropped. */
export const distanceText = (km: number): string => `${one(distance(km))} ${current}`;

/** What a km figure is divided by to be drawn in the runner's unit: 1 for km, 1.609344 for miles (a chart's bars and gridlines). */
export const perUnit = (): number => (current === 'mi' ? KM_PER_MI : 1);

/** Seconds per km as seconds per unit. */
export const paceSeconds = (secPerKm: number): number => (current === 'mi' ? secPerKm * KM_PER_MI : secPerKm);

// The same patterns as the server's miles_text (share.py); tests/units_test.py holds the two together.
const NUM = '(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?';
const START = '(?<![\\w/])(?<!\\d[.,:])'; // not inside a word, a decimal or a clock
const KM_UNIT = '(km|kilometres?)(/week\\b)?(?![\\w/])';
const S_PER_KM = '( ?(?:s|secs?|seconds))(/km| per km)\\b';
const CLOCK = '\\d{1,2}:\\d{2}';
const mi = (v: string): string => {
  const miles = one(Number(v.replace(/,/g, '')) / KM_PER_MI);
  return v.includes(',') ? miles.replace(/\B(?=(?:\d{3})+(?:\.|$))/g, ',') : miles;
};
const clock = (c: string): string => {
  const [m, s] = c.split(':');
  const secs = Math.round((Number(m) * 60 + Number(s)) * KM_PER_MI);
  return `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`;
};

// The unit is often said once, after the last figure ("49 of 66 km", "14, 16 and 18 km"): every figure it covers is
// converted. A bare "and" isn't enough ("week 3 and 5 km").
const KM = new RegExp(`${START}(${NUM}(?:(?:, ${NUM})+,? (?:and|or) ${NUM}|(?: to | or | of |[\\u2013-])${NUM})?) ${KM_UNIT}`, 'g');
const KM_BETWEEN = new RegExp(`\\b(between ${NUM} and ${NUM}) ${KM_UNIT}`, 'g');
const SECS = new RegExp(`${START}(${NUM}(?:(?: to | or |[\\u2013-])${NUM})?)${S_PER_KM}`, 'g');
const SECS_LIST = new RegExp(`\\b((?:by|between) ${NUM}(?:, ${NUM})* and ${NUM})${S_PER_KM}`, 'g');
const PACE = new RegExp(`(?<![\\w:])((?:between ${CLOCK} and |${CLOCK}(?: to | or |[\\u2013-]))?${CLOCK}) ?(/km|per km)\\b`, 'g');
const NUMS = new RegExp(NUM, 'g');
const CLOCKS = new RegExp(CLOCK, 'g');

const kmOut = (_m: string, figures: string, unit: string, week?: string): string =>
  `${figures.replace(NUMS, mi)} ${unit === 'km' ? 'mi' : 'miles'}${week ?? ''}`;
const secsOut = (_m: string, figures: string, unit: string, per: string): string =>
  `${figures.replace(NUMS, (n) => String(Math.round(Number(n.replace(/,/g, '')) * KM_PER_MI)))}${unit}${per === '/km' ? '/mi' : ' per mile'}`;
const paceOut = (_m: string, clocks: string, per: string): string =>
  `${clocks.replace(CLOCKS, clock)} ${per === '/km' ? '/mi' : 'per mile'}`;

/**
 * A sentence written in km, in miles: "6.9 km easy" is "4.3 mi easy", "20 to 32 km a week" is "12.4 to 19.9 mi a week",
 * "4:05–4:15 /km" is "6:34–6:50 /mi", "24 s/km" is "39 s/mi", and "per km" and "kilometres" are "per mile" and
 * "miles", and a lone "/km" is "/mi". The server's miles_text (share.py), for the strings this app writes itself. Anything it doesn't
 * recognise, km/h, and a figure per kg per km (running economy) are left alone.
 */
export function milesText(text: string): string {
  if (!/km|kilomet/.test(text)) return text;
  // Block glues a number to "km" with a non-breaking space so the line doesn't break there. Treat that
  // space as a normal one while converting, then glue the miles figure back the same way.
  const tied = text.includes('\u00a0');
  let out = tied ? text.replace(/\u00a0/g, ' ') : text;
  out = out.replace(KM_BETWEEN, kmOut).replace(KM, kmOut);
  out = out.replace(SECS_LIST, secsOut).replace(SECS, secsOut);
  out = out.replace(PACE, paceOut);
  out = out.replace(/(?<!kg )\bper (?:km|kilometre)\b/g, 'per mile').replace(/\b(planned|Weekly|weekly) km\b/g, (_m, w: string) => `${w} miles`).replace(/(?<!kg)\/km\b/g, '/mi');  // a pace unit on its own ("Rep pace /km")
  // Put the glue back on whatever unit the figure ended on, including a km figure this left alone (km/h).
  return tied ? out.replace(/ (?=(?:mi|miles|km|kilometres)\b)/g, '\u00a0').replace(/\bof (?=\d)/g, 'of\u00a0') : out;
}

/** A sentence in the runner's unit: as written for km, in miles for miles. */
export const unitText = (text: string): string => (current === 'mi' ? milesText(text) : text);

/**
 * A step's distance in the runner's unit. `kmText` and `metresText` are the kilometre
 * wording (kept exactly, including "800 m" under a kilometre). A miles runner reads every
 * step in miles, including a cool-down under a kilometre: 805 m is 0.5 mi, not 805 m.
 * From a mile up that is one decimal, as milesText turns "12 km" into "7.5 mi".
 * Under a mile it is two decimals, so 400 m is 0.25 mi.
 */
export function stepDistance(metres: number, kmText: string, metresText: string): string {
  if (!isMiles()) return metres >= 1000 ? kmText : metresText;
  const miles = metres / MILE_M;
  const text = (miles >= 1 ? miles.toFixed(1) : miles.toFixed(2)).replace(/0+$/, '').replace(/\.$/, '');
  return `${text} mi`;
}
