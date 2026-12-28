// The workout's exercises in order, each with a handle to drag it by (ReorderList.tsx).
import { useState } from 'react';
import { ScrollView } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { useScreenInsets } from '../../ui/safeArea';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { ReorderList } from './ReorderList';

export function OrderView({ items, strong, onPlace, onDone }: { items: { id: string; name: string }[]; strong: string | null; onPlace: (id: string, to: number) => void; onDone: () => void }) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  // Held still while a row is, so that the list doesn't scroll under the finger.
  const [dragging, setDragging] = useState(false);
  return (
    <ScrollView testID="reorder" scrollEnabled={!dragging} contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, gap: 14, paddingHorizontal: layout.screenMargin, paddingTop: 8, paddingBottom: 28 + insets.bottom }}>
      <Text variant="t34" accessibilityRole="header" maxFontSizeMultiplier={1.5}>Reorder</Text>
      <Text variant="t15" tone="muted">Drag an exercise by its handle.</Text>
      <ReorderList items={items} strong={strong} onDragging={setDragging} onPlace={onPlace} />
      <Button label="Done" kind="inverse" onPress={onDone} />
    </ScrollView>
  );
}
