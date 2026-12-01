// Chart labels (milestone 14): the system sans, like every other word outside Coach messages.
// react-native-svg draws native text in the platform font (SF Pro, Roboto), but on the web an
// SVG <text> with no family falls back to the browser's serif. One wrapper names the sans stack
// for the web, and nothing for native, so no chart label is ever a serif.
import { Platform } from 'react-native';
import { Text as RNSvgText, type TextProps } from 'react-native-svg';

/** The system sans stack react-native-web uses for Text; native uses the platform default. */
export const SANS_STACK = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif';

export function chartFontFamily(os: string = Platform.OS): string | undefined {
  return os === 'web' ? SANS_STACK : undefined;
}

export function SvgText(props: TextProps) {
  return <RNSvgText fontFamily={chartFontFamily()} {...props} />;
}
