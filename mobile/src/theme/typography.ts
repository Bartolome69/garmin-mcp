// Type: four sizes, 28 / 20 / 15 / 12, in the system sans (SF Pro on iOS, Roboto on Android),
// plus the caps label (12, uppercase, muted, letter-spaced). Tabular numerals for every pace,
// distance, time and heart rate. Scales to 200%.
import { type TextStyle } from 'react-native';

import { type as scale } from './calm';

/** Every number a runner reads (pace, distance, time, HR) uses tabular figures. */
export const TABULAR: TextStyle = { fontVariant: ['tabular-nums'] };

/** Largest font scale every screen must survive without clipping. */
export const MAX_FONT_SCALE = 2;

export type TypeVariant = 't28' | 't20' | 't15' | 't12' | 'label';

const STYLES: Record<TypeVariant, TextStyle> = {
  t28: scale.t28,
  t20: scale.t20,
  t15: scale.t15,
  t12: scale.t12,
  // The section label: 12, caps, tracked out (the colour comes from the Text tone: muted).
  label: { ...scale.t12, letterSpacing: 1, textTransform: 'uppercase' },
};

/** The 600 weight a 15 pt row title, button or link takes. */
export const SEMIBOLD: TextStyle = { fontWeight: '600' };

export function typeStyle(variant: TypeVariant): TextStyle {
  return STYLES[variant];
}
