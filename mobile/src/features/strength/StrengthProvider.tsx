// The strength workouts of this phone, over the whole app: the one in progress outlives every screen (it is minimised,
// not closed), and Today, Plan and Progress read what was saved. Every change is drawn at once and written straight
// after, one write at a time and in order, so what is on disk is never behind a tick for longer than that write takes.
// Saved workouts are also kept with the account (sync.ts), so the web app and the next phone have them: sent when they are
// saved, corrected or deleted, or as soon as there is a connection again. Nothing on screen waits for it.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AppState } from 'react-native';

import { mayRetry, postJson } from '../../api/client';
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
import { adopt, applyReply, isPending, markChanged, newSync, pendingCount, requestFor, SYNC_PATH, type SyncReply, type SyncRequest, type SyncState } from './sync';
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
  /** Opens a workout that was already made (a watch recording to add the sets of), or the one in progress. */
  open: (w: Workout) => Workout;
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
  /** Saved, corrected or deleted here and not with the account yet. */
  waiting: (id: string) => boolean;
  waitingCount: number;
  /** The last try didn't reach Daash: what is waiting goes when there is a connection. */
  cutOff: boolean;
  /** Sends what is waiting and reads what changed elsewhere; settles when that is done or can't be. */
  syncNow: () => Promise<void>;
  /** Sign out: lets go of everything in memory, once what was being written is written. */
  reset: () => Promise<void>;
};

const nothing = () => {};
const idle: StrengthState = {
  ready: false, active: null, saved: [], settings: DEFAULT_SETTINGS, unit: 'kg', unsaved: false,
  start: () => { throw new Error('no StrengthProvider'); }, startEmpty: () => { throw new Error('no StrengthProvider'); }, open: () => { throw new Error('no StrengthProvider'); },
  repeat: () => { throw new Error('no StrengthProvider'); }, change: nothing, resume: nothing, save: () => null, discard: nothing,
  update: nothing, remove: nothing, setSettings: nothing, waiting: () => false, waitingCount: 0, cutOff: false, syncNow: async () => {}, reset: async () => {},
};
const StrengthContext = createContext<StrengthState>(idle);
export const useStrength = (): StrengthState => useContext(StrengthContext);

export type SendLog = (r: SyncRequest) => Promise<SyncReply>;
const toAccount: SendLog = (r) => postJson<SyncReply>(SYNC_PATH, r);
/** Waits between tries while something is waiting and Daash can't be reached. */
const AGAIN_MS = [30000, 60000, 300000];

export function StrengthProvider({ children, store: given, send: givenSend, clock = Date.now }: { children: ReactNode; store?: StrengthStore; send?: SendLog; clock?: () => number }) {
  const db = useDb();
  const sample = useSampleData();
  const store = useMemo<StrengthStore>(() => given ?? (db ? dbStore(db) : memoryStrengthStore(sample ? sampleStrength(localToday(), clock()) : {})), [given, db, sample, clock]);
  // The sample runner has no account to keep anything with.
  const send = givenSend ?? (sample ? null : toAccount);
  const unit = weightUnitFor(useUnits());
  const [ready, setReady] = useState(false);
  const [active, setActive] = useState<Workout | null>(null);
  const [saved, setSaved] = useState<Workout[]>([]);
  const [settings, setOwnSettings] = useState<StrengthSettings>(DEFAULT_SETTINGS);
  const [sync, setSync] = useState<SyncState>(newSync);
  const [cutOff, setCutOff] = useState(false);
  const [unsaved, setUnsaved] = useState(false);
  // Read by actions, which outlive the render they were made in: two ticks in one frame both count.
  const now = useRef({ active, saved, settings, sync });
  const queue = useRef<Promise<void>>(Promise.resolve());

  const write = useCallback((f: () => Promise<void>) => {
    queue.current = queue.current.then(f).then(() => setUnsaved(false), () => setUnsaved(true));
  }, []);
  const put = useCallback((w: Workout | null) => { now.current.active = w; setActive(w); }, []);
  const putSaved = useCallback((list: Workout[]) => { const next = [...list].sort(newestFirst); now.current.saved = next; setSaved(next); }, []);
  const putSync = useCallback((s: SyncState) => { if (s === now.current.sync) return; now.current.sync = s; setSync(s); write(() => store.saveSync(s)); }, [write, store]);

  // One conversation at a time; asked for again meanwhile, it goes round once more.
  const talk = useRef<{ going: Promise<void> | null; more: boolean; account: number; tries: number; timer?: ReturnType<typeof setTimeout> }>({ going: null, more: false, account: 0, tries: 0 }).current;
  const loaded = useRef(false);
  const syncNow = useCallback((): Promise<void> => {
    if (!send || !loaded.current) return Promise.resolve();
    if (talk.going) { talk.more = true; return talk.going; }
    clearTimeout(talk.timer);
    const { account } = talk;
    const round = async () => {
      try {
        let again = true;
        // A bound, so an answer nobody expected can't keep the phone talking.
        for (let i = 0; again && i < 200; i += 1) {
          talk.more = false;
          const asked = requestFor(now.current.sync, now.current.saved);
          const reply = await send(asked);
          // Signed out while it was on its way: it is about someone who isn't here any more.
          if (talk.account !== account) return;
          const done = applyReply(now.current.sync, now.current.saved, asked, reply);
          // Someone else signed in here: the other runner's workout in progress goes with the rest of theirs.
          const theirs = reply.other ? now.current.active : null;
          if (theirs) { put(null); write(() => store.remove(theirs.id)); }
          if (done.put.length || done.drop.length) {
            const gone = new Set([...done.drop, ...done.put.map((w) => w.id)]);
            putSaved([...now.current.saved.filter((w) => !gone.has(w.id)), ...done.put]);
            for (const w of done.put) write(() => store.put(w, clock()));
            for (const id of done.drop) write(() => store.remove(id));
          }
          putSync(done.state);
          again = done.again || talk.more;
        }
        talk.tries = 0;
        setCutOff(false);
      } catch (err) {
        if (talk.account !== account || !mayRetry(err)) return;
        setCutOff(true);
        if (!pendingCount(now.current.sync)) return;
        talk.timer = setTimeout(() => { void syncNow(); }, AGAIN_MS[Math.min(talk.tries, AGAIN_MS.length - 1)]);
        talk.tries += 1;
      }
    };
    const going = round().finally(() => { if (talk.going === going) talk.going = null; });
    talk.going = going;
    return going;
  }, [send, talk, put, putSaved, putSync, write, store, clock]);
  useEffect(() => () => clearTimeout(talk.timer), [talk]);
  /** Notes the change before it is written, so a phone that dies in between still sends it. */
  const changed = useCallback((id: string) => { if (send) putSync(markChanged(now.current.sync, id, clock())); }, [send, putSync, clock]);

  useEffect(() => {
    let live = true;
    store.load().then((d) => {
      if (!live) return;
      // Closed and left for a while: the clock stops where it was last seen, and the runner picks it up when they are back.
      const away = d.active && d.activeSeen != null && clock() - d.activeSeen > AWAY_PAUSE_MS;
      now.current = { active: now.current.active, saved: d.saved, settings: d.settings, sync: d.sync };
      if (!now.current.active) put(d.active && away ? pause(d.active, d.activeSeen!) : d.active);
      setSaved(d.saved);
      setOwnSettings(d.settings);
      setSync(d.sync);
      loaded.current = true;
      if (send) putSync(adopt(d.sync, d.saved));
      setReady(true);
      void syncNow();
    }, () => { if (live) { setReady(true); setUnsaved(true); } });
    return () => { live = false; };
  }, [store, clock, put, send, putSync, syncNow]);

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
        void syncNow();
        void cancelRestDone();
        if (w && clock() - at > AWAY_PAUSE_MS) change((x) => pause(x, at));
      }
    });
    return () => sub.remove();
  }, [store, clock, write, change, syncNow]);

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

  const open = useCallback((w: Workout): Workout => {
    if (now.current.active) { change((x) => run(x, clock())); return now.current.active; }
    put(w);
    write(() => store.put(w, clock()));
    return w;
  }, [change, clock, put, write, store]);
  const start = useCallback((p: PlannedWorkout): Workout => {
    const { saved: past, settings: s } = now.current;
    return open(startWorkout(p, { now: clock(), date: localToday(), defaultRest: s.defaultRest, last: (m) => lastOf(past, m) }));
  }, [open, clock]);

  const value = useMemo<StrengthState>(() => ({
    ready, active, saved, settings, unit, unsaved, start, open, change,
    startEmpty: () => start({ title: NEW_TITLE, sessionId: null, exercises: [] }),
    repeat: (w) => start(repeatOf(w)),
    resume: () => change((w) => run(w, clock())),
    save: (feel) => {
      const was = now.current.active;
      if (!was) return null;
      const w = finish(was, clock(), feel);
      put(null);
      putSaved([w, ...now.current.saved]);
      changed(w.id);
      write(() => store.put(w, clock()));
      void syncNow();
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
      changed(w.id);
      write(() => store.put(w, clock()));
      void syncNow();
    },
    remove: (id) => {
      putSaved(now.current.saved.filter((x) => x.id !== id));
      changed(id);
      write(() => store.remove(id));
      void syncNow();
    },
    setSettings: (c) => {
      const next = { ...now.current.settings, ...c };
      now.current.settings = next;
      setOwnSettings(next);
      write(() => store.saveSettings(next));
    },
    waiting: (id) => isPending(sync, id),
    waitingCount: pendingCount(sync),
    cutOff,
    syncNow,
    reset: async () => {
      talk.account += 1;
      talk.going = null;
      clearTimeout(talk.timer);
      now.current.sync = newSync();
      setSync(now.current.sync);
      put(null);
      putSaved([]);
      now.current.settings = DEFAULT_SETTINGS;
      setOwnSettings(DEFAULT_SETTINGS);
      void cancelRestDone();
      await queue.current;
    },
  }), [ready, active, saved, settings, sync, cutOff, unit, unsaved, start, open, change, changed, syncNow, talk, clock, put, putSaved, write, store]);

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
