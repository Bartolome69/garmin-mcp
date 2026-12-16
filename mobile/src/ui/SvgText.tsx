// Chart labels: Geist Mono (the design system's chart axes), loaded with the app's fonts (theme/typography.ts). If the
// face is missing, react-native-svg falls back to the platform font, and the web to the sans stack after it, so no
// chart label is ever a serif.
import { Platform } from 'react-native';
import { Children } from 'react';
import { Text as RNSvgText, type TextProps } from 'react-native-svg';

import { unitText } from '../domain/units';
import { useUnits } from './useUnits';

/** The system sans stack react-native-web uses for Text; native uses the platform default. */
export const SANS_STACK = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif';

export function chartFontFamily(os: string = Platform.OS): string {
  return os === 'web' ? `GeistMono-Regular, ${SANS_STACK}` : 'GeistMono-Regular';
}

export function SvgText({ children, ...props }: TextProps) {
  useUnits();  // a chart label written in km says miles for a runner on miles (domain/units.ts)
  const shown = typeof children === 'string' ? unitText(children)
    : Array.isArray(children) ? Children.map(children, (c) => (typeof c === 'string' ? unitText(c) : c)) : children;
  return <RNSvgText fontFamily={chartFontFamily()} {...props}>{shown}</RNSvgText>;
}
