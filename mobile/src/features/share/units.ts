// Units for the shared image (milestone 15). The app is km-only until the profile
// carries the runner's Garmin setting, so the one place that says which units the image
// uses is `shareUnits()`; the converters below are ready for it and are the twin of the
// server's miles_text (garmin_mcp/share.py): km / 1.609344 to one decimal with a
// trailing ".0" dropped, and a pace per km to a pace per mile by
// round((m * 60 + s) * 1.609344).
import { mmss } from '../../domain/format';

export type Units = 'km' | 'mi';

export const KM_PER_MI = 1.609344;

// TODO(miles): a miles setting is later; today every distance is km.
/**
 * The runner's units for the image. TODO(server): read the profile's distance unit
 * (Units and zones is still a sketch); until then every runner gets km. When the profile
 * has it, this is the only line that changes.
 */
export function shareUnits(): Units {
  return 'km';
}

const trim = (x: number): number => +x.toFixed(1);

/** Kilometres as miles, one decimal, a trailing ".0" dropped: 11 km is 6.8. */
export const mi = (km: number): number => trim(km / KM_PER_MI);

/** "11 km", "9.5 km", "6.8 mi". */
export const distanceWords = (km: number, units: Units): string => (units === 'mi' ? `${mi(km)} mi` : `${trim(km)} km`);

/** A pace in seconds per km as seconds per mile, whole seconds. */
export const perMile = (secondsPerKm: number): number => Math.round(secondsPerKm * KM_PER_MI);

/** "4:05–4:15 /km" or, in miles, "6:34–6:50 /mi". */
export function paceRange(range: [number, number], units: Units): string {
  const f = units === 'mi' ? perMile : (s: number) => s;
  return `${mmss(f(range[0]))}–${mmss(f(range[1]))} /${units}`;
}

/** "1 km" as "0.6 mi" (an amount in km is converted; metres and time are not). */
export function milesAmount(amount: string): string {
  return amount.replace(/(\d+(?:\.\d+)?) km\b/g, (_m, n: string) => `${mi(parseFloat(n))} mi`);
}

/** The server's miles_text for a written line: distances in km and paces per km become miles. */
export function milesText(s: string): string {
  return milesAmount(s).replace(/(\d{1,2}):(\d{2})(?:(–|-)(\d{1,2}):(\d{2}))? \/km/g,
    (_m, m1: string, s1: string, dash: string | undefined, m2: string | undefined, s2: string | undefined) => {
      const t = (m: string, sec: string) => mmss(perMile(parseInt(m, 10) * 60 + parseInt(sec, 10)));
      return `${t(m1, s1)}${dash && m2 ? `${dash}${t(m2, s2 as string)}` : ''} /mi`;
    });
}
