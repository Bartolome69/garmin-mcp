import { Text as RNText, type TextProps } from 'react-native';

import { useTheme } from '../theme/ThemeProvider';
import { MAX_FONT_SCALE, TABULAR, typeStyle, type TypeVariant } from '../theme/typography';
import type { colors } from '../theme/tokens';

type Tone = keyof (typeof colors)['dark'];

/**
 * The one text component: a type role, a token colour, tabular numbers on request.
 * Every variant is the system sans except 'coach', the serif, which is only for words the
 * Coach wrote: a reply in the thread, or one of its lines on another screen (Today's
 * coach line, a session's or a proposal's note, a run's debrief). App copy about the Coach
 * is 'body'. A test keeps it to those places (theme/theme.test.ts).
 */
export function Text({ variant = 'body', tone = 'text', numeric = false, style, ...rest }: TextProps & {
  variant?: TypeVariant;
  tone?: Tone;
  numeric?: boolean;
}) {
  const { colors } = useTheme();
  return (
    <RNText
      maxFontSizeMultiplier={MAX_FONT_SCALE}
      style={[typeStyle(variant), { color: colors[tone] }, numeric && TABULAR, style]}
      {...rest}
    />
  );
}
