// When something first comes into view on a scrolling screen, for the counts that are about being seen rather than drawn.
// A Screen with `watch` tells what is inside it that it moved; each Seen then asks where it is.
import { createContext, useCallback, useContext, useEffect, useRef, type ComponentRef, type ReactNode } from 'react';
import { Dimensions, View } from 'react-native';

export const Moved = createContext<Set<() => void> | null>(null);

/** Calls onSeen once each time `live` turns true, when half of this (or 120 pt of something tall) is inside the window. */
export function Seen({ children, onSeen, live = true }: { children: ReactNode; onSeen?: () => void; live?: boolean }) {
  const moved = useContext(Moved);
  const box = useRef<ComponentRef<typeof View>>(null);
  const done = useRef(false);
  const tell = useRef(onSeen);
  tell.current = onSeen;
  const look = useCallback(() => {
    if (!live || done.current) return;
    box.current?.measureInWindow((_x, y, _w, h) => {
      const need = Math.min(h / 2, 120), shown = Math.min(y + h, Dimensions.get('window').height) - Math.max(y, 0);
      if (done.current || !h || shown < need) return;
      done.current = true;
      tell.current?.();
    });
  }, [live]);
  useEffect(() => {
    if (!live) { done.current = false; return; }
    moved?.add(look);
    look();
    return () => { moved?.delete(look); };
  }, [live, look, moved]);
  return <View ref={box} collapsable={false} onLayout={look}>{children}</View>;
}
