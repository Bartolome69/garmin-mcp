// Run Detail's only text-making: a value the run doesn't have is "—", never "NaN", "undefined"
// or a made-up "0:00". The words themselves are the server's.

/** A value as drawn: "—" for none (null, undefined, NaN, an empty or blank string). */
export function shown(v: string | number | null | undefined): string {
  if (v == null) return '—';
  if (typeof v === 'number') return Number.isFinite(v) ? String(v) : '—';
  return v.trim() ? v : '—';
}

/** A heart rate cell: the number, or "—". */
export const bpm = (hr: number | null | undefined): string => shown(hr);

/** "/km" said aloud: "per km". */
export const perUnit = (paceUnit: string | undefined): string => `per ${(paceUnit ?? '/km').replace('/', '')}`;
