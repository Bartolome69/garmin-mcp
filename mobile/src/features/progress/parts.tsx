// The small pieces Progress's cards share (ProgressView.tsx, DeeperView.tsx).
import { Pressable, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Text } from '../../ui/Text';

export const Divider = () => {
  const { colors } = useTheme();
  return <View style={{ height: 1, backgroundColor: colors.line }} />;
};

export function Chip({ label, on, onPress, testID }: { label: string; on: boolean; onPress: () => void; testID: string }) {
  const { colors } = useTheme();
  const slop = (MIN_TOUCH - 30) / 2;
  return (
    <Pressable testID={testID} onPress={onPress} accessibilityRole="tab" accessibilityLabel={label} accessibilityState={{ selected: on }}
      hitSlop={{ top: slop, bottom: slop }}
      style={{ minHeight: 30, minWidth: MIN_TOUCH, paddingHorizontal: 12, borderRadius: 999, alignItems: 'center', justifyContent: 'center',
        backgroundColor: on ? colors.text : 'transparent', borderWidth: 1, borderColor: on ? colors.text : colors.muted }}>
      <Text variant="t12" weight="semibold" tone={on ? 'bg' : 'text'} style={{ fontWeight: '600' }}>{label}</Text>
    </Pressable>
  );
}

export function Stat({ label, value, sub, tone = 'text' }: { label: string; value: string; sub: string; tone?: 'text' | 'warn' }) {
  return (
    <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
      <Text variant="label" numeric>{label}</Text>
      <Text variant="t20" tone={tone} numeric>{value}</Text>
      <Text variant="t12" tone="text2" numeric>{sub}</Text>
    </View>
  );
}

export function Dot({ on }: { on: boolean }) {
  const { colors } = useTheme();
  return <View style={on ? { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.text }
    : { width: 10, height: 10, borderRadius: 5, borderWidth: 1.5, borderColor: colors.muted }} />;
}
