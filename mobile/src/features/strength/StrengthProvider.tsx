// The strength workouts of this phone, over the whole app: the one in progress outlives every screen (it is minimised,
// not closed), and Today, Plan and Progress read what was saved. Every change is drawn at once and written straight
// after, one write at a time and in order, so what is on disk is never behind a tick for longer than that write takes.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AppState } from 'react-native';

import { useSampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { useDb } from '../../db/DbContext';
import { useUnits } from '../../ui/useUnits';
import {
  AWAY_PAUSE_MS, currentSet, finish, NEW_TITLE, pause, repeatOf, run, startWorkout,
  type Feel, type PlannedWorkout, type Workout,
} from './model';
import { lastOf } from './history';
import { cancelRestDone, scheduleRestDone, vibrate } from './restAlert';
import { sampleStrength } from './sample';
import { DEFAULT_SETTINGS, dbStore, memoryStrengthStore, newestFirst, type StrengthSettings, type StrengthStore } from './store';
import { weightUnitFor, type WeightUnit } from './weight';

export type StrengthState = {
  /** Read from the phone: before this nothing is known to be in progress or not. */
  ready: boolean;
  active: Workout | null;
  saved: Workout[];
  settings: StrengthSettings;
  unit: WeightUnit;
  /** The last write didn't take (a full phone): the workout is only in memory. */
  unsaved: boolean;
  /** Starts one, or gives back the one already in progress: there is only ever one. */
  start: (p: PlannedWorkout) => Workout;
  startEmpty: () => Workout;
  repeat: (w: Workout) => Workout;
  /** Changes the one in progress with a function of model.ts. */
  change: (f: (w: Workout) => Workout) => void;
  resume: () => void;
  /** Saves the one in progress; its id. */
  save: (feel: Feel | null) => string | null;
  discard: () => void;
  /** A saved workout, corrected. */
  update: (w: Workout) => void;
  remove: (id: string) => void;
  setSettings: (change: Partial<StrengthSettings>) => void;
  /** Sign out: lets go of everything in memory, once what was being written is written. */
  reset: () => Promise<void>;
};

const nothing = () => {};
const idle: StrengthState = {
  ready: false, active: null, saved: [], settings: DEFAULT_SETTINGS, unit: 'kg', unsaved: false,
  start: () => { throw new Error('no StrengthProvider'); }, startEmpty: () => { throw new Error('no StrengthProvider'); },
  repeat: () => { throw new Error('no StrengthProvider'); }, change: nothing, resume: nothing, save: () => null, discard: nothing,
  update: nothing, remove: nothing, setSettings: nothing, reset: async () => {},
};
const StrengthContext = createContext<StrengthState>(idle);
export const useStrength = (): StrengthState => useContext(StrengthContext);

export function StrengthProvider({ children, store: given, clock = Date.now }: { children: ReactNode; store?: StrengthStore; clock?: () => number }) {
  const db = useDb();
  const sample = useSampleData();
  const store = useMemo<StrengthStore>(() => given ?? (db ? dbStore(db) : memoryStrengthStore(sample ? sampleStrength(localToday(), clock()) : {})), [given, db, sample, clock]);
  const unit = weightUnitFor(useUnits());
  const [ready, setReady] = useState(false);
  const [active, setActive] = useState<Workout | null>(null);
  const [saved, setSaved] = useState<Workout[]>([]);
  const [settings, setOwnSettings] = useState<StrengthSettings>(DEFAULT_SETTINGS);
  const [unsaved, setUnsaved] = useState(false);
  // Read by actions, which outlive the render they were made in: two ticks in one frame both count.
  const now = useRef({ active, saved, settings });
  const queue = useRef<Promise<void>>(Promise.resolve());

  const write = useCallback((f: () => Promise<void>) => {
    queue.current = queue.current.then(f).then(() => setUnsaved(false), () => setUnsaved(true));
  }, []);
  const put = useCallback((w: Workout | null) => { now.current.active = w; setActive(w); }, []);
  const putSaved = useCallback((list: Workout[]) => { const next = [...list].sort(newestFirst); now.current.saved = next; setSaved(next); }, []);

  useEffect(() => {
    let live = true;
    store.load().then((d) => {
      if (!live) return;
      // Closed and left for a while: the clock stops where it was last seen, and the runner picks it up when they are back.
      const away = d.active && d.activeSeen != null && clock() - d.activeSeen > AWAY_PAUSE_MS;
      now.current = { active: now.current.active, saved: d.saved, settings: d.settings };
      if (!now.current.active) put(d.active && away ? pause(d.active, d.activeSeen!) : d.active);
      setSaved(d.saved);
      setOwnSettings(d.settings);
      setReady(true);
    }, () => { if (live) { setReady(true); setUnsaved(true); } });
    return () => { live = false; };
  }, [store, clock, put]);

  const change = useCallback((f: (w: Workout) => Workout) => {
    const was = now.current.active;
    if (!was) return;
    const next = f(was);
    if (next === was) return;
    put(next);
    write(() => store.put(next, clock()));
  }, [put, write, store, clock]);

  // Away and back. Going: the row is written again, so its time says when the app was last there, and the system is asked to
  // say when the rest is over. Back: the notification is taken back, and a workout left too long is paused at when it was left.
  const left = useRef<number | null>(null);
  useEffect(() => {
    const sub = AppState.addEventListener('change', (state) => {
      const w = now.current.active;
      if (state === 'background') {
        left.current = clock();
        if (!w) return;
        write(() => store.put(w, clock()));
        if (w.rest && w.rest.endsAt > clock() && now.current.settings.alert === 'vibrate') {
          const next = currentSet(w);
          void scheduleRestDone(w.rest.endsAt, next ? `${next.exercise.name}, set ${next.index + 1}` : null);
        }
      } else if (state === 'active') {
        const at = left.current;
        left.current = null;
        if (at == null) return;
        void cancelRestDone();
        if (w && clock() - at > AWAY_PAUSE_MS) change((x) => pause(x, at));
      }
    });
    return () => sub.remove();
  }, [store, clock, write, change]);

  // The rest ends while the app is open, on whichever screen: once, and not for one that was over before it was read.
  const endsAt = active?.rest?.endsAt ?? null;
  const alert = settings.alert;
  useEffect(() => {
    if (endsAt == null || alert !== 'vibrate') return undefined;
    const wait = endsAt - clock();
    if (wait <= 0) return undefined;
    const t = setTimeout(() => { if (AppState.currentState !== 'background') vibrate(); }, wait);
    return () => clearTimeout(t);
  }, [endsAt, alert, clock]);

  const start = useCallback((p: PlannedWorkout): Workout => {
    if (now.current.active) { change((w) => run(w, clock())); return now.current.active; }
    const { saved: past, settings: s } = now.current;
    const w = startWorkout(p, { now: clock(), date: localToday(), defaultRest: s.defaultRest, last: (m) => lastOf(past, m) });
    put(w);
    write(() => store.put(w, clock()));
    return w;
  }, [change, clock, put, write, store]);

  const value = useMemo<StrengthState>(() => ({
    ready, active, saved, settings, unit, unsaved, start, change,
    startEmpty: () => start({ title: NEW_TITLE, sessionId: null, exercises: [] }),
    repeat: (w) => start(repeatOf(w)),
    resume: () => change((w) => run(w, clock())),
    save: (feel) => {
      const was = now.current.active;
      if (!was) return null;
      const w = finish(was, clock(), feel);
      put(null);
      putSaved([w, ...now.current.saved]);
      write(() => store.put(w, clock()));
      return w.id;
    },
    discard: () => {
      const was = now.current.active;
      if (!was) return;
      put(null);
      write(() => store.remove(was.id));
    },
    update: (w) => {
      putSaved(now.current.saved.map((x) => (x.id === w.id ? w : x)));
      write(() => store.put(w, clock()));
    },
    remove: (id) => {
      putSaved(now.current.saved.filter((x) => x.id !== id));
      write(() => store.remove(id));
    },
    setSettings: (c) => {
      const next = { ...now.current.settings, ...c };
      now.current.settings = next;
      setOwnSettings(next);
      write(() => store.saveSettings(next));
    },
    reset: async () => {
      put(null);
      putSaved([]);
      now.current.settings = DEFAULT_SETTINGS;
      setOwnSettings(DEFAULT_SETTINGS);
      void cancelRestDone();
      await queue.current;
    },
  }), [ready, active, saved, settings, unit, unsaved, start, change, clock, put, putSaved, write, store]);

  return <StrengthContext.Provider value={value}>{children}</StrengthContext.Provider>;
}

/** The moment, to the second, redrawing while `on`: for the clock and the rest, wherever they are shown. */
export function useSecond(on: boolean): number {
  const [at, setAt] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return undefined;
    setAt(Date.now());
    const t = setInterval(() => setAt(Date.now()), 500);
    return () => clearInterval(t);
  }, [on]);
  return Math.max(at, 0);
}
