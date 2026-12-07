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

const NUM = '\\d+(?:\\.\\d+)?';
const KM_WORD = '(?:km|kilometres)';
const mi = (v: string): string => one(Number(v) / KM_PER_MI);
const clock = (m: string, s: string): string => {
  const secs = Math.round((Number(m) * 60 + Number(s)) * KM_PER_MI);
  return `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`;
};
const word = (w: string): string => (w === 'km' ? 'mi' : 'miles');

const OF = new RegExp(`(?<![\\w/])(${NUM}) of (${NUM}) ${KM_WORD}(?![\\w/])`, 'g');
const TO = new RegExp(`(?<![\\w/])(${NUM}) to (${NUM}) (${KM_WORD})(?![\\w/])`, 'g');
const RANGE = new RegExp(`(?<![\\w/])(${NUM})([\\u2013-])(${NUM}) (${KM_WORD})(?![\\w/])`, 'g');
const TO_WEEK = new RegExp(`(?<![\\w/])(${NUM}) to (${NUM}) km/week\\b`, 'g');
const WEEK = new RegExp(`(?<![\\w/])(${NUM}) km/week\\b`, 'g');
const KM = new RegExp(`(?<![\\w/])(${NUM}) (${KM_WORD})(?![\\w/])`, 'g');
const SECS = new RegExp(`(?<![\\w/])(${NUM}) s/km\\b`, 'g');
const PACE_RANGE = /\b(\d{1,2}):(\d{2})([–-])(\d{1,2}):(\d{2}) ?\/km\b/g;
const PACE = /\b(\d{1,2}):(\d{2}) ?\/km\b/g;
const PACE_PER = /\b(\d{1,2}):(\d{2}) per km\b/g;

/**
 * A sentence written in km, in miles: "6.9 km easy" is "4.3 mi easy", "20 to 32 km a week" is "12.4 to 19.9 mi a week",
 * "4:05–4:15 /km" is "6:34–6:50 /mi", "24 s/km" is "39 s/mi", and "per km" and "kilometres" are "per mile" and
 * "miles", and a lone "/km" is "/mi". The server's miles_text (share.py), for the strings this app writes itself. Anything it doesn't
 * recognise, and km/h, is left alone.
 */
export function milesText(text: string): string {
  if (!/km|kilomet/.test(text)) return text;
  // Block glues a number to "km" with a non-breaking space so the line doesn't break there. Treat that
  // space as a normal one while converting, then glue the miles figure back the same way.
  const tied = text.includes('\u00a0');
  let out = tied ? text.replace(/\u00a0/g, ' ') : text;
  out = out.replace(OF, (_m, a: string, b: string) => `${mi(a)} of ${mi(b)} ${/kilomet/.test(_m) ? 'miles' : 'mi'}`);
  out = out.replace(TO_WEEK, (_m, a: string, b: string) => `${mi(a)} to ${mi(b)} mi/week`);
  out = out.replace(WEEK, (_m, a: string) => `${mi(a)} mi/week`);
  out = out.replace(TO, (_m, a: string, b: string, w: string) => `${mi(a)} to ${mi(b)} ${word(w)}`);
  out = out.replace(RANGE, (_m, a: string, dash: string, b: string, w: string) => `${mi(a)}${dash}${mi(b)} ${word(w)}`);
  out = out.replace(KM, (_m, a: string, w: string) => `${mi(a)} ${word(w)}`);
  out = out.replace(SECS, (_m, a: string) => `${Math.round(Number(a) * KM_PER_MI)} s/mi`);
  out = out.replace(PACE_RANGE, (_m, m1: string, s1: string, dash: string, m2: string, s2: string) => `${clock(m1, s1)}${dash}${clock(m2, s2)} /mi`);
  out = out.replace(PACE_PER, (_m, m1: string, s1: string) => `${clock(m1, s1)} per mile`);
  out = out.replace(PACE, (_m, m1: string, s1: string) => `${clock(m1, s1)} /mi`);
  out = out.replace(/\bper (?:km|kilometre)\b/g, 'per mile').replace(/\b(planned|Weekly|weekly) km\b/g, (_m, w: string) => `${w} miles`).replace(/\/km\b/g, '/mi');  // a pace unit on its own ("Rep pace /km")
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
