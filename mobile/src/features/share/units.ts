// Distances and paces for the shared image (milestone 15): kilometres, one decimal with a
// trailing ".0" dropped, and a pace as a range. The distance total stays km here (the
// screen's text turns "11 km" into miles). A pace is rounded once in the runner's unit,
// so a stored 10:30 /mi is not shown as 10:29.
import { mmss } from '../../domain/format';
import { paceSeconds, paceUnit } from '../../domain/units';

const trim = (x: number): number => +x.toFixed(1);

/** "11 km", "9.5 km". */
export const distanceWords = (km: number): string => `${trim(km)} km`;

/** "4:05–4:15 /km", or "10:30–11:15 /mi" when the runner's Garmin is set to miles. */
export function paceRange(range: [number, number]): string {
  return `${mmss(paceSeconds(range[0]))}–${mmss(paceSeconds(range[1]))} ${paceUnit()}`;
}
