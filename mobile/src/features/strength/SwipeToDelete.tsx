// A set in the workout, swiped to the left: a short swipe leaves Delete showing, one past half its width takes the set out.
// Up and down still scrolls the list. A screen reader has the same as an action on the set's tick.
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Animated, PanResponder, Pressable, View, type LayoutChangeEvent } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { useReduceMotion } from '../../ui/motion';
import { Text } from '../../ui/Text';

/** How far a set opens to show Delete. */
export const OPEN = 88;
/** How far a finger goes sideways before it is a swipe. */
const START = 10;

export function SwipeToDelete({ id, name, open, onOpen, onDelete, onLayout, children }: {
  id: string; name: string;
  /** Whether Delete is showing: one set at a time. */
  open: boolean; onOpen: (on: boolean) => void;
  /** Absent for an exercise's only set, which doesn't move. */
  onDelete?: () => void; onLayout?: (ev: LayoutChangeEvent) => void; children: ReactNode;
}) {
  const { colors } = useTheme();
  const still = useReduceMotion();
  const x = useRef(new Animated.Value(0)).current;
  const width = useRef(0);
  const [moving, setMoving] = useState(false);
  const now = useRef({ open, onOpen, onDelete, still });
  now.current = { open, onOpen, onDelete, still };
  const settle = (to: number) => {
    if (now.current.still) { x.setValue(to); return; }
    Animated.timing(x, { toValue: to, duration: 180, useNativeDriver: false }).start();
  };
  useEffect(() => { settle(open ? OPEN : 0); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const responder = useMemo(() => {
    const at = (dx: number) => Math.max(0, Math.min(width.current, (now.current.open ? OPEN : 0) - dx));
    const end = (dx: number, keep: boolean) => {
      const far = at(dx);
      setMoving(false);
      if (keep && width.current > 0 && far > width.current / 2) { now.current.onDelete?.(); return; }
      const on = keep ? far > OPEN / 2 : now.current.open;
      settle(on ? OPEN : 0);
      if (on !== now.current.open) now.current.onOpen(on);
    };
    return PanResponder.create({
      onMoveShouldSetPanResponderCapture: (_, g) => !!now.current.onDelete && Math.abs(g.dx) > START && Math.abs(g.dx) > Math.abs(g.dy) * 1.5 && (now.current.open || g.dx < 0),
      onPanResponderGrant: () => setMoving(true),
      onPanResponderMove: (_, g) => x.setValue(at(g.dx)),
      onPanResponderRelease: (_, g) => end(g.dx, true),
      onPanResponderTerminate: (_, g) => end(g.dx, false),
      onPanResponderTerminationRequest: () => false,
      onShouldBlockNativeResponder: () => true,
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <View testID={`swipe-${id}`} {...responder.panHandlers} style={{ overflow: 'hidden', borderRadius: layout.nestedRadius }}
      onLayout={(ev) => { width.current = ev.nativeEvent.layout.width; onLayout?.(ev); }}>
      <Animated.View style={{ transform: [{ translateX: Animated.multiply(x, -1) }] }}>{children}</Animated.View>
      {onDelete && (open || moving) ? (
        <Animated.View style={{ position: 'absolute', top: 0, right: 0, bottom: 0, width: x, overflow: 'hidden', borderRadius: layout.nestedRadius, backgroundColor: colors.dangerFill }}>
          <Pressable testID={`delete-${id}`} accessibilityRole="button" accessibilityLabel={`Delete ${name}`} onPress={onDelete}
            style={{ flex: 1, minWidth: OPEN, alignItems: 'center', justifyContent: 'center' }}>
            <Text variant="t15" weight="semibold" style={{ color: colors.onDanger }} maxFontSizeMultiplier={1.3}>Delete</Text>
          </Pressable>
        </Animated.View>
      ) : null}
    </View>
  );
}
