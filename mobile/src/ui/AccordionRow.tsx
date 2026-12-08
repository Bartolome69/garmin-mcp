// The accordion row (design brief): a full-width button, the label at the left, a value and a chevron at
// the right, accessibilityState.expanded; what it opens is drawn under it only while open. Splits, the
// Block's phases and Progress's detail use it. The label and value wrap rather than truncate.
import type { ReactNode } from 'react';
import { Pressable, View } from 'react-native';

import { useTheme } from '../theme/ThemeProvider';
import { MIN_TOUCH } from './Button';
import { Icon } from './Icon';
import { Text } from './Text';

export function AccordionRow({ label, value, sub, expanded, onToggle, children, caps = false, testID, spoken }: {
  label: string;
  /** At the right, before the chevron ("Show 11 rows", "Weeks 1 to 8"). */
  value?: string;
  /** Optional: one line under the label, shown open or closed (a phase's goal). Part of the button. */
  sub?: string | null;
  expanded: boolean;
  onToggle: () => void;
  children?: ReactNode;
  /** The label as a caps section label (a card's own heading, "SPLITS · 10.7 KM"), else a 15 semibold row title. */
  caps?: boolean;
  testID?: string;
  /** What a screen reader says, when not the label and value. */
  spoken?: string;
}) {
  const { derived } = useTheme();
  return (
    <View testID={testID}>
      <Pressable testID={testID ? `${testID}-toggle` : undefined} onPress={onToggle}
        accessibilityRole="button" accessibilityLabel={spoken ?? [label, value].filter(Boolean).join(', ')}
        accessibilityState={{ expanded }}
        style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12,
          minHeight: MIN_TOUCH, backgroundColor: pressed ? derived.pressed : 'transparent' })}>
        {sub ? (
          <View style={{ flex: 1, minWidth: 0, gap: 2, paddingVertical: 8 }}>
            <Text variant={caps ? 'label' : 't15'} weight={caps ? undefined : 'semibold'} numeric>{label}</Text>
            <Text testID={testID ? `${testID}-sub` : undefined} variant="t12" tone="text2" numeric>{sub}</Text>
          </View>
        ) : <Text variant={caps ? 'label' : 't15'} weight={caps ? undefined : 'semibold'} numeric style={{ flexShrink: 1 }}>{label}</Text>}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, flexShrink: 1, ...(sub ? { alignSelf: 'flex-start' as const, paddingTop: 8, flexShrink: 0, maxWidth: '50%' as const } : null) }}>
          {value ? <Text variant={caps ? 't12' : 't15'} tone="muted" numeric style={{ flexShrink: 1, textAlign: 'right' }}>{value}</Text> : null}
          <Icon name={expanded ? 'chevronUp' : 'chevronDown'} size={18} tone="muted" />
        </View>
      </Pressable>
      {expanded ? children : null}
    </View>
  );
}
