import { Children, type ReactNode } from 'react';
import { Platform, StyleSheet, Text as RNText, type TextProps, type TextStyle } from 'react-native';

import { milesText } from '../domain/units';
import { useUnits } from './useUnits';

import { tones, type ToneName } from '../theme/calm';
import { familyOf, MAX_FONT_SCALE, SEMIBOLD, TABULAR, typeStyle, withFace, type TypeVariant } from '../theme/typography';

type Tone = ToneName;

/**
 * The one text component: a size from the scale (t34, t28, t20, t15, t12) or the kicker label, in Geist (the kicker in
 * Geist Mono; a style's weight picks the face), a token colour,
 * tabular numbers on request, the 600 weight on request (t15 row titles, buttons, links). The label is
 * muted unless a tone is given.
 */
export function Text({ variant = 't15', tone, weight, numeric = false, own = false, mono = false, style, children, ...rest }: TextProps & {
  variant?: TypeVariant;
  tone?: Tone;
  weight?: 'semibold';
  numeric?: boolean;
  /** Geist Mono (day letters, table headers): the kicker is always mono. */
  mono?: boolean;
  /** The runner's own words (a session's or a run's title): drawn as written, whatever unit they read. */
  own?: boolean;
}) {
  // The runner's unit (domain/units.ts): a sentence written in km says miles for a Garmin set to miles.
  const unit = useUnits();
  const shown = unit === 'mi' && !own ? inUnit(children) : children;
  // The web build has no system text size, so scripts/text-check.js zooms the words itself; it reads the cap
  // each one has (maxFontSizeMultiplier) from here, so a word capped at 1.5 is zoomed 1.5 and not 2, as on a phone.
  const web = Platform.OS === 'web' ? { dataSet: { maxscale: String(rest.maxFontSizeMultiplier ?? MAX_FONT_SCALE) } } : null;
  return (
    <RNText
      maxFontSizeMultiplier={MAX_FONT_SCALE}
      style={withFace(StyleSheet.flatten([typeStyle(variant), { color: tones[tone ?? (variant === 'label' ? 'muted' : 'text')] }, weight === 'semibold' && SEMIBOLD, numeric && TABULAR, style]) as TextStyle, mono ? 'mono' : familyOf(variant))}
      {...(web as object)}
      {...rest}
    >
      {shown}
    </RNText>
  );
}

/** The text children, each string turned to miles; an element or a number is left as it is. */
function inUnit(children: ReactNode): ReactNode {
  if (typeof children === 'string') return milesText(children);
  if (Array.isArray(children)) return Children.map(children, (c) => (typeof c === 'string' ? milesText(c) : c));
  return children;
}
