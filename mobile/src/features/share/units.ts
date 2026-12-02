// Distances and paces for the shared image (milestone 15): kilometres, one decimal with a
// trailing ".0" dropped, and a pace as a range per km. Nothing here converts to another unit.
import { mmss } from '../../domain/format';

const trim = (x: number): number => +x.toFixed(1);

/** "11 km", "9.5 km". */
export const distanceWords = (km: number): string => `${trim(km)} km`;

/** "4:05–4:15 /km". */
export function paceRange(range: [number, number]): string {
  return `${mmss(range[0])}–${mmss(range[1])} /km`;
}
