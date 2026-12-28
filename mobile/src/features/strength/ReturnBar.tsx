// The workout, minimised (design WS03): a bar over the tab bar on every tab, with the clock and the rest, that opens it
// again. The native tab bar doesn't say how tall it is, so the bar sits over the height the system draws it at.
import { useContext } from 'react';
import { Platform, Pressable, View } from 'react-native';
import { SafeAreaInsetsContext } from 'react-native-safe-area-context';

import { mmss } from '../../domain/format';
import { sessionType } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Icon } from '../../ui/Icon';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { elapsed, restLeft, type Workout } from './model';
import { secondsWords } from './RestBar';
import { useSecond } from './StrengthProvider';

/** UITabBar is 49 pt and Material 3's navigation bar 80 dp, each over the home indicator or gesture bar. The web build's tabs are at the top. */
export const TAB_BAR = Platform.select({ ios: 49, android: 80, default: 0 });
export const RETURN_BAR_HEIGHT = 60;

export function ReturnBar({ w, onOpen }: { w: Workout; onOpen: () => void }) {
  const { colors } = useTheme();
  const bottom = useContext(SafeAreaInsetsContext)?.bottom ?? 0;
  const now = useSecond(w.runningSince != null);
  const secs = elapsed(w, Math.max(now, w.runningSince ?? 0)), left = restLeft(w, now);
  const paused = w.runningSince == null;
  const line = [mmss(secs), paused ? 'Paused' : left ? `Rest ${mmss(left)}` : left === 0 ? 'Rest done' : null].filter(Boolean).join(' · ');
  return (
    <View pointerEvents="box-none" style={{ position: 'absolute', left: 0, right: 0, bottom: TAB_BAR + bottom + 6, paddingHorizontal: 10 }}>
      <Pressable testID="return-bar" accessibilityRole="button" onPress={onOpen}
        accessibilityLabel={`Back to ${w.title}, ${paused ? 'paused at ' : ''}${mmss(secs)}${left ? `, rest ${secondsWords(left)}` : left === 0 && !paused ? ', rest done' : ''}`}
        style={({ pressed }) => ({ ...READABLE, flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: RETURN_BAR_HEIGHT, paddingVertical: 8, paddingHorizontal: 14, borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: pressed ? colors.button : colors.sunken })}>
        <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: sessionType.strength }} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text variant="t15" weight="semibold" own maxFontSizeMultiplier={1.4}>{w.title}</Text>
          <Text variant="t12" mono numeric tone="muted" maxFontSizeMultiplier={1.4}>{line}</Text>
        </View>
        <Icon name="chevronUp" tone="text2" />
      </Pressable>
    </View>
  );
}
