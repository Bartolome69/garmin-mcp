// Type (Daash design system): Geist everywhere, Geist Mono for kickers, day letters, chart axes and table headers.
// Sizes from the scale in calm.ts (34 title, 28, 20, 15 body, 12), plus the kicker (12 Geist Mono, uppercase,
// 0.06em). Tabular numerals for every pace, distance, time and heart rate. Scales to 200%.
//
// Each weight is its own font file (assets/fonts, loaded once in app/_layout.tsx), named by family and weight, so a
// style's fontWeight picks the face here and is then reset: Android would otherwise draw a fake bold on top.
import { StyleSheet, type TextStyle } from 'react-native';

import { type as scale } from './calm';

/** Every number a runner reads (pace, distance, time, HR) uses tabular figures. */
export const TABULAR: TextStyle = { fontVariant: ['tabular-nums'] };

/** Largest font scale every screen must survive without clipping. */
export const MAX_FONT_SCALE = 2;

/** The font files the app loads (app/_layout.tsx), by the name a style uses. */
export const FONT_FILES = {
  'Geist-Regular': require('../../assets/fonts/Geist-Regular.ttf'),
  'Geist-Medium': require('../../assets/fonts/Geist-Medium.ttf'),
  'Geist-SemiBold': require('../../assets/fonts/Geist-SemiBold.ttf'),
  'Geist-Bold': require('../../assets/fonts/Geist-Bold.ttf'),
  'GeistMono-Regular': require('../../assets/fonts/GeistMono-Regular.ttf'),
  'GeistMono-Medium': require('../../assets/fonts/GeistMono-Medium.ttf'),
  'GeistMono-SemiBold': require('../../assets/fonts/GeistMono-SemiBold.ttf'),
} as const;

export type Family = 'sans' | 'mono';

const FACES: Record<Family, Record<'400' | '500' | '600' | '700', keyof typeof FONT_FILES>> = {
  sans: { 400: 'Geist-Regular', 500: 'Geist-Medium', 600: 'Geist-SemiBold', 700: 'Geist-Bold' },
  mono: { 400: 'GeistMono-Regular', 500: 'GeistMono-Medium', 600: 'GeistMono-SemiBold', 700: 'GeistMono-SemiBold' },
};

/** The face for a family at a weight ('bold' is 700, 'normal' 400; anything heavier than 700 is 700). */
export function fontFace(family: Family, weight?: TextStyle['fontWeight']): keyof typeof FONT_FILES {
  const n = weight === 'bold' ? 700 : weight === undefined || weight === 'normal' ? 400 : Number(weight) || 400;
  const key = n >= 700 ? '700' : n >= 600 ? '600' : n >= 500 ? '500' : '400';
  return FACES[family][key];
}

/** A flattened text style with its weight turned into the matching face (the family is read from the style). */
export function withFace(style: TextStyle, family: Family = 'sans'): TextStyle {
  return { ...style, fontFamily: fontFace(family, style.fontWeight), fontWeight: 'normal' };
}

export type TypeVariant = 't34' | 't28' | 't20' | 't15' | 't12' | 'label';

/** The kicker: 12 Geist Mono, caps, tracked out 0.06em (the colour comes from the Text tone: muted). */
export const KICKER: TextStyle = { fontSize: 12, lineHeight: 16, fontWeight: '400', letterSpacing: 0.72, textTransform: 'uppercase' };

const STYLES: Record<TypeVariant, TextStyle> = {
  t34: scale.t34,
  t28: scale.t28,
  t20: scale.t20,
  t15: scale.t15,
  t12: scale.t12,
  label: KICKER,
};

/** The family each variant is set in: the kicker is mono, the rest sans. */
export function familyOf(variant: TypeVariant): Family {
  return variant === 'label' ? 'mono' : 'sans';
}

/** The 600 weight a 15 pt row title, button or link takes. */
export const SEMIBOLD: TextStyle = { fontWeight: '600' };

export function typeStyle(variant: TypeVariant): TextStyle {
  return STYLES[variant];
}

/** Any style list flattened and given its face: for the few places that draw words outside ui/Text. */
export function faced(style: Parameters<typeof StyleSheet.flatten>[0], family: Family = 'sans'): TextStyle {
  return withFace(StyleSheet.flatten(style) as TextStyle, family);
}

/** The body face, for the text inputs (they draw words without ui/Text). */
export const BODY_FONT = 'Geist-Regular';
