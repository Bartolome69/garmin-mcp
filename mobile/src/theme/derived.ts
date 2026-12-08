// Values derived from the tokens, computed here so no colour literal exists outside tokens.ts.
// Only theme/ may call withAlpha; components read useTheme().derived.
import { colors, tones, type ToneName } from './calm';

/** A token at an opacity, as rgba(). Only hex tokens can be faded. */
export function withAlpha(hex: string, alpha: number): string {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) throw new Error(`withAlpha needs a #rrggbb token, got ${hex}`);
  const n = parseInt(m[1], 16);
  const a = Math.round(Math.min(1, Math.max(0, alpha)) * 1000) / 1000;
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

/** HR zones Z1 to Z5: text at 20 / 35 / 55 / 75 / 100% opacity. Always labelled; never session colours. */
export const ZONE_OPACITY = [0.2, 0.35, 0.55, 0.75, 1] as const;

export function derived() {
  return {
    zones: ZONE_OPACITY.map((a) => withAlpha(colors.text, a)),
    /** A pressed row or tile: text at 8%. */
    pressed: withAlpha(colors.text, 0.08),
    /** A quiet fill on a card or the screen (a chip, a nested box, the current week): text at 10%. */
    band: withAlpha(colors.text, 0.1),
    /** Behind sheets: bg at 60%. */
    scrim: withAlpha(colors.bg, 0.6),
    /** A token at 18%. */
    tint: (token: ToneName) => withAlpha(tones[token], 0.18),
  };
}

export type Derived = ReturnType<typeof derived>;
