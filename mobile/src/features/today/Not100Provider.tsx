// Not feeling 100% after the sheet (the web app's notApply and notUndo, ported 4 Dec 2026), from Today's card or a Plan
// session's screen: the change goes to the server, which writes it to Garmin; its answer's words and the watch's
// ("Updated on your watch. Arrives at next sync.") show in the app's toast with Undo, and Today and the Plan week fetch again. When Garmin refuses it, nothing changed:
// Today's card says "Couldn't update your watch" with Retry and Dismiss, kept on the phone for a day (as the web app
// keeps it) where the phone keeps anything (never with sample data).
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Pressable } from 'react-native';

import { planChanged } from '../../data/planChanged';
import { kv } from '../../db/kv';
import { useDb } from '../../db/DbContext';
import { MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { announce, useScreenReader } from '../../ui/motion';
import { Text } from '../../ui/Text';
import { Toast } from '../../ui/Toast';
import { applyNot100, undoNot100, WatchFailed, type Not100Body, type Not100Step } from './not100';

export const FAILED_KEY = 'not100:failed';
export const FAILED_KEEP_MS = 24 * 3600 * 1000;
export const NOT100_TOAST_MS = 8000;

/** A change Garmin refused: what to send again, and how the card names it. */
export type Not100Failed = { day: string; body: Not100Body; label: string; at: number };
type ToastState = { text: string; undo: Not100Step[] | null };

type Ctx = {
  toast: ToastState | null;
  failed: Not100Failed[];
  /** Sends the change. 'done' or 'failed' (Garmin refused it: the card says so); any other error is thrown. */
  apply: (day: string, body: Not100Body, label: string) => Promise<'done' | 'failed'>;
  retry: (day: string) => Promise<void>;
  dismissFailed: (day: string) => void;
  undo: () => Promise<void>;
  dismissToast: () => void;
};

const Not100Context = createContext<Ctx | null>(null);

export function Not100Provider({ children, now = Date.now }: { children: ReactNode; now?: () => number }) {
  const db = useDb();
  const [toast, setToast] = useState<ToastState | null>(null);
  const [failed, setFailed] = useState<Not100Failed[]>([]);
  // What a day ago left: read once, kept to the last 24 hours.
  useEffect(() => {
    if (!db) return;
    kv(db).get<Not100Failed[]>(FAILED_KEY).then((kept) => {
      if (kept?.length) setFailed((f) => [...f, ...kept.filter((k) => now() - k.at < FAILED_KEEP_MS && !f.some((x) => x.day === k.day))]);
    }).catch(() => {});
  }, [db]); // eslint-disable-line react-hooks/exhaustive-deps
  const keep = useCallback((next: Not100Failed[]) => {
    setFailed(next);
    if (db) kv(db).set(FAILED_KEY, next).catch(() => {});
  }, [db]);
  const say = useCallback((t: ToastState) => { setToast(t); announce(t.text); }, []);

  const apply = useCallback(async (day: string, body: Not100Body, label: string): Promise<'done' | 'failed'> => {
    try {
      const r = await applyNot100(day, body);
      setFailed((f) => { const next = f.filter((x) => x.day !== day); if (db) kv(db).set(FAILED_KEY, next).catch(() => {}); return next; });
      say({ text: `${r.message} ${r.watch_said}`.trim(), undo: r.undo?.length ? r.undo : null });
      planChanged();
      return 'done';
    } catch (err) {
      if (!(err instanceof WatchFailed)) throw err;
      setFailed((f) => {
        const next = [...f.filter((x) => x.day !== day), { day, body: { ...body, retry: true }, label, at: now() }];
        if (db) kv(db).set(FAILED_KEY, next).catch(() => {});
        return next;
      });
      say({ text: `${err.message} ${err.detail}`.trim(), undo: null });
      return 'failed';
    }
  }, [db, now, say]);

  const value = useMemo<Ctx>(() => ({
    toast,
    failed: failed.filter((f) => now() - f.at < FAILED_KEEP_MS),
    apply,
    retry: async (day) => {
      const f = failed.find((x) => x.day === day);
      if (!f) return;
      try { await apply(day, f.body, f.label); } catch (err) { say({ text: err instanceof Error ? err.message : 'Try again in a moment.', undo: null }); }
    },
    dismissFailed: (day) => keep(failed.filter((x) => x.day !== day)),
    undo: async () => {
      const steps = toast?.undo;
      if (!steps) return;
      setToast(null);
      try {
        const r = await undoNot100(steps);
        say({ text: `${r.message} ${r.watch_said ?? ''}`.trim(), undo: null });
        planChanged();
      } catch (err) {
        say({ text: err instanceof Error ? err.message : 'Try again in a moment.', undo: null });
      }
    },
    dismissToast: () => setToast(null),
  }), [toast, failed, apply, keep, say, now]);
  return <Not100Context.Provider value={value}>{children}</Not100Context.Provider>;
}

export function useNot100(): Ctx {
  const c = useContext(Not100Context);
  if (!c) throw new Error('useNot100 outside Not100Provider');
  return c;
}

/**
 * Today's and Plan's stacks both open the sheet, so one provider (and its one toast) sits over both: the app's root has
 * it. A stack rendered without one above it (a test of one tab) makes its own, so neither needs the other to be there.
 */
export function Not100Scope({ children }: { children: ReactNode }) {
  if (useContext(Not100Context)) return <>{children}</>;
  return <Not100Provider>{children}<Not100Toast /></Not100Provider>;
}

/** The change's words and the watch's, with Undo, in the app's toast. Goes by itself after 8 seconds, except with a screen reader on. */
export function Not100Toast() {
  const n = useNot100();
  const screenReader = useScreenReader();
  const toast = n.toast;
  useEffect(() => {
    if (!toast || screenReader) return;
    const t = setTimeout(n.dismissToast, NOT100_TOAST_MS);
    return () => clearTimeout(t);
  }, [toast, screenReader]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!toast) return null;
  return (
    <Toast testID="not100-toast">
      <Text variant="t15" tone="text2" testID="not100-toast-text" style={{ flexGrow: 1, flexShrink: 1, flexBasis: 160, paddingVertical: 12 }}>{toast.text}</Text>
      {toast.undo ? (
        <Pressable testID="toast-undo" accessibilityRole="button" onPress={() => { n.undo().catch(() => {}); }}
          style={{ minHeight: 48, justifyContent: 'center', paddingHorizontal: 8 }}>
          <Text variant="t15" weight="semibold">Undo</Text>
        </Pressable>
      ) : null}
      <Pressable accessibilityRole="button" accessibilityLabel="Dismiss" testID="toast-dismiss" onPress={n.dismissToast}
        style={{ minHeight: 48, minWidth: MIN_TOUCH, alignItems: 'center', justifyContent: 'center' }}>
        <Icon name="close" tone="muted" />
      </Pressable>
    </Toast>
  );
}
