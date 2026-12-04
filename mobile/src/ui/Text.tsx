import { Platform, Text as RNText, type TextProps } from 'react-native';

import { tones, type ToneName } from '../theme/calm';
import { MAX_FONT_SCALE, SEMIBOLD, TABULAR, typeStyle, type TypeVariant } from '../theme/typography';

type Tone = ToneName;

/**
 * The one text component: one of four sizes (t28, t20, t15, t12) or the caps label, a token colour,
 * tabular numbers on request, the 600 weight on request (t15 row titles, buttons, links). The label is
 * muted unless a tone is given.
 */
export function Text({ variant = 't15', tone, weight, numeric = false, style, ...rest }: TextProps & {
  variant?: TypeVariant;
  tone?: Tone;
  weight?: 'semibold';
  numeric?: boolean;
}) {
  // The web build has no system text size, so scripts/text-check.js zooms the words itself; it reads the cap
  // each one has (maxFontSizeMultiplier) from here, so a word capped at 1.5 is zoomed 1.5 and not 2, as on a phone.
  const web = Platform.OS === 'web' ? { dataSet: { maxscale: String(rest.maxFontSizeMultiplier ?? MAX_FONT_SCALE) } } : null;
  return (
    <RNText
      maxFontSizeMultiplier={MAX_FONT_SCALE}
      style={[typeStyle(variant), { color: tones[tone ?? (variant === 'label' ? 'muted' : 'text')] }, weight === 'semibold' && SEMIBOLD, numeric && TABULAR, style]}
      {...(web as object)}
      {...rest}
    />
  );
}
