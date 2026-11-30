// The platform's own switch, drawn for a SwitchRow (ui/List.tsx): UISwitch on iOS, the
// Android switch widget on Android, each in its platform's colours from the tokens. It only
// shows the state: the row around it is the control (the touch target, the switch role, the
// name and the on/off state), so this takes no touches and says nothing to a screen reader.
//
// Colours:
//   - iOS: the on track is the success green, as UISwitch is everywhere on iOS; the off
//     track is muted, the thumb the surface.
//   - Android: Material 3's roles, from the tokens. On: the track is the scheme's primary,
//     which in this app's neutral chrome is the text colour (the same as the selected tab),
//     and the thumb is "on primary" (the background colour). Off: the track is the outline
//     colour (muted, at least 3:1 on the row) with the surface as the thumb. No red, no
//     green: red is a screen's primary action only.
// tokens.source.test.ts checks every pair for contrast.
//
// Milestone 14 asked for the native Material 3 switch. On Android this is React Native's
// Switch (AppCompat's SwitchCompat: the platform's switch, with the older thin track) in
// Material 3's colours, the fallback that milestone settled on. The Compose Material 3
// switch from @expo/ui was not added, for two reasons (docs/native-app/DECISIONS.md,
// milestone 14): the installed expo-router only accepts @expo/ui 58.0.30 or later, which
// was four days old (new dependencies must be two weeks old), and whether the store Expo
// Go app ships the module couldn't be confirmed. When it can be added, only this file
// changes: on Android, where the optional ExpoUI native module is there, draw its Switch
// (value only, these colours) and keep this one as the fallback.
import { Platform, Switch } from 'react-native';

import { useTheme } from '../theme/ThemeProvider';

type Palette = { muted: string; success: string; surface: string; text: string; bg: string };

/** A switch's colours for a platform and a state (see the header). */
export function switchColors(colors: Palette, on: boolean, os: string = Platform.OS) {
  if (os === 'android') {
    return { trackColor: { false: colors.muted, true: colors.text }, thumbColor: on ? colors.bg : colors.surface };
  }
  return { trackColor: { false: colors.muted, true: colors.success }, ios_backgroundColor: colors.muted, thumbColor: colors.surface };
}

export function NativeSwitch({ value, disabled = false, testID }: { value: boolean; disabled?: boolean; testID?: string }) {
  const { colors } = useTheme();
  return <Switch testID={testID} value={value} disabled={disabled} {...switchColors(colors, value)} />;
}
