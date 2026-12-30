// The workout's exercises in a card, put in order by dragging one by its handle. The row follows the finger and the others
// make room; letting go puts it there. A screen reader moves a row with its two actions instead.
import { useEffect, useMemo, useRef, useState } from 'react';
import { AccessibilityInfo, Animated, PanResponder, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import { dropIndex } from './model';

type Item = { id: string; name: string };
type Lift = { id: string; from: number; to: number; height: number };

export function ReorderList({ items, strong, onPlace, onDragging }: {
  items: Item[];
  /** The exercise whose menu this was opened from. */
  strong: string | null;
  onPlace: (id: string, to: number) => void;
  /** True while a row is held, so that the screen doesn't scroll under it. */
  onDragging: (on: boolean) => void;
}) {
  const { colors } = useTheme();
  const [lift, setLift] = useState<Lift | null>(null);
  const heights = useRef(new Map<string, number>());
  const y = useRef(new Animated.Value(0)).current;
  const latest = useRef({ items, onPlace, onDragging });
  latest.current = { items, onPlace, onDragging };
  const held = useRef<Lift | null>(null);

  const grab = (id: string) => {
    const from = latest.current.items.findIndex((x) => x.id === id);
    y.setValue(0);
    held.current = { id, from, to: from, height: heights.current.get(id) ?? MIN_TOUCH + 8 };
    setLift(held.current);
    latest.current.onDragging(true);
  };
  const move = (dy: number) => {
    const at = held.current;
    if (!at) return;
    y.setValue(dy);
    const to = dropIndex(latest.current.items.map((x) => heights.current.get(x.id) ?? at.height), at.from, dy);
    if (to !== at.to) { held.current = { ...at, to }; setLift(held.current); }
  };
  const drop = (keep: boolean) => {
    const at = held.current;
    if (!at) return;
    held.current = null;
    y.setValue(0);
    setLift(null);
    latest.current.onDragging(false);
    if (keep && at.to !== at.from) latest.current.onPlace(at.id, at.to);
  };
  // Closed mid-drag: nothing moves.
  useEffect(() => () => { held.current = null; }, []);

  const step = (id: string, by: -1 | 1) => {
    const from = items.findIndex((x) => x.id === id), to = from + by;
    if (to < 0 || to >= items.length) return;
    onPlace(id, to);
    AccessibilityInfo.announceForAccessibility(`${items[from].name}, ${to + 1} of ${items.length}`);
  };
  const room = (i: number): number => {
    if (!lift || i === lift.from) return 0;
    if (i > lift.from && i <= lift.to) return -lift.height;
    return i < lift.from && i >= lift.to ? lift.height : 0;
  };
  return (
    <View testID="exercise-order" style={{ borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, paddingHorizontal: layout.cardPadding }}>
      {items.map((e, i) => {
        const up = lift?.id === e.id;
        return (
          <Animated.View key={e.id} testID={`order-${e.id}`} onLayout={(ev) => { heights.current.set(e.id, ev.nativeEvent.layout.height); }}
            accessible accessibilityRole="adjustable" accessibilityLabel={`${e.name}, ${i + 1} of ${items.length}`} accessibilityHint="Swipe up or down, or use the actions, to move it"
            accessibilityActions={[{ name: 'decrement', label: 'Move up' }, { name: 'increment', label: 'Move down' }]}
            // Swiping up on a list means towards the top of it.
            onAccessibilityAction={(ev) => step(e.id, ev.nativeEvent.actionName === 'increment' ? -1 : 1)}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: MIN_TOUCH + 8, borderTopWidth: i && !up ? 1 : 0, borderTopColor: colors.line,
              marginHorizontal: up ? -8 : 0, paddingHorizontal: up ? 8 : 0, borderRadius: up ? layout.nestedRadius : 0, backgroundColor: up ? colors.sunken : 'transparent',
              zIndex: up ? 1 : 0, transform: [{ translateY: up ? y : room(i) }] }}>
            <Text variant="t15" own weight={e.id === strong || up ? 'semibold' : undefined} tone={e.id === strong || up ? 'text' : 'text2'} style={{ flex: 1 }}>{e.name}</Text>
            <Handle id={e.id} grab={grab} move={move} drop={drop} held={up} />
          </Animated.View>
        );
      })}
    </View>
  );
}

function Handle({ id, grab, move, drop, held }: { id: string; grab: (id: string) => void; move: (dy: number) => void; drop: (keep: boolean) => void; held: boolean }) {
  const now = useRef({ grab, move, drop });
  now.current = { grab, move, drop };
  const responder = useMemo(() => PanResponder.create({
    // From the first touch: the handle is for nothing else, and the list may not take the finger back.
    onStartShouldSetPanResponder: () => true,
    onStartShouldSetPanResponderCapture: () => true,
    onMoveShouldSetPanResponder: () => true,
    onPanResponderGrant: () => now.current.grab(id),
    onPanResponderMove: (_, g) => now.current.move(g.dy),
    onPanResponderRelease: () => now.current.drop(true),
    onPanResponderTerminate: () => now.current.drop(false),
    onPanResponderTerminationRequest: () => false,
    onShouldBlockNativeResponder: () => true,
  }), [id]);
  return (
    <View testID={`grip-${id}`} {...responder.panHandlers} style={{ width: MIN_TOUCH, minHeight: MIN_TOUCH + 8, alignItems: 'center', justifyContent: 'center', marginRight: -10 }}>
      <Icon name="grip" size={18} tone={held ? 'text' : 'muted'} />
    </View>
  );
}
