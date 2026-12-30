// The plan builder's state, over its stack of steps (app/build/_layout.tsx): the answers, what the server last said
// about them, and the send. Each step is a screen of its own, so Back works as it does everywhere else; the answers
// are kept on the phone as they change, so leaving part way loses nothing.
import { useRouter } from 'expo-router';
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { track } from '../../analytics/analytics';
import { ApiError, Offline } from '../../api/client';
import { planChanged } from '../../data/planChanged';
import { failureKind, failureProvider, type FailureKind } from '../../data/resource';
import { useDb } from '../../db/DbContext';
import { kv } from '../../db/kv';
import { clearPlanCaches } from '../plan/removePlan';
import {
  ADULT_KEY, coachPrefill, distWord, DRAFT_KEY, freshAnswers, goalRace, outside, pickRace, reconcile, sendable, startClock, stepNumber, tickClock, usableDraft,
  type Answers, type CoachRace, type Draft, type Inputs, type PlanAnswer, type SendClock, type SendJob, type StepId,
} from './model';
import { builderSource } from './source';

/** What the builder is opened with (its first screen's params). */
export type OpenWith = { from?: string; replace?: string; coach?: string; dist?: string; date?: string; month?: string; name?: string;
  /** The calendar race it is for, by its key (Today's race card). */
  race?: string };

export type BuildContext = {
  /** null until the runner's numbers are in. */
  inputs: Inputs | null;
  answers: Answers | null;
  plan: PlanAnswer;
  /** The step's answer hasn't come (or didn't): what went wrong. */
  asking: boolean;
  problem: string | null;
  /** The numbers couldn't be read. */
  failure: { kind: FailureKind; message: string; provider: string | null } | null;
  /** This server has no plan builder (404): the shorter steps are used instead. */
  closed: boolean;
  replace: boolean;
  resumed: boolean;
  /** The tab it was opened from. */
  home: '/today' | '/plan';
  adult: boolean;
  /** The runner's answer about runs from somewhere else on the plan's days. */
  existing: 'replace' | 'keep' | null;
  coachRace: CoachRace | null;
  job: SendJob | null;
  clock: SendClock | null;
  sending: boolean;
  open: (w: OpenWith) => void;
  retry: () => void;
  /** The draft thrown away: the runner's own numbers and races again, from step 1. */
  startAgain: () => void;
  /** A step came into view. */
  enter: (step: StepId) => void;
  /** New answers; `ask` reads them back from the server for the step showing. */
  change: (next: Answers, ask?: boolean) => void;
  pickStart: (date: string | null, weeksLater: number) => void;
  setAdult: (on: boolean) => void;
  setExisting: (v: 'replace' | 'keep') => void;
  coachRaceAsked: () => void;
  did: (action: string, props?: Record<string, string | number>, once?: boolean) => void;
  /** Puts the plan on the calendar; resolves to why not, or null once it is under way. */
  send: (again: boolean) => Promise<string | null>;
  poll: () => Promise<SendJob | null>;
};

const Ctx = createContext<BuildContext | null>(null);
export function useBuild(): BuildContext {
  const c = useContext(Ctx);
  if (!c) throw new Error('useBuild outside BuildProvider');
  return c;
}

const yes = (on: boolean) => (on ? 'yes' : 'no');

export function BuildProvider({ children }: { children: ReactNode }) {
  const db = useDb();
  const [inputs, setInputs] = useState<Inputs | null>(null);
  const [answers, setAnswers] = useState<Answers | null>(null);
  const [plan, setPlan] = useState<PlanAnswer>({});
  const [asking, setAsking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [failure, setFailure] = useState<BuildContext['failure']>(null);
  const [closed, setClosed] = useState(false);
  const [opened, setOpened] = useState<OpenWith | null>(null);
  const [resumed, setResumed] = useState(false);
  const [adult, keepAdult] = useState(false);
  const [existing, keepExisting] = useState<'replace' | 'keep' | null>(null);
  const [coachRace, setCoachRace] = useState<CoachRace | null>(null);
  const [job, setJob] = useState<SendJob | null>(null);
  const [clock, setClock] = useState<SendClock | null>(null);
  const [sending, setSending] = useState(false);
  const [step, setStep] = useState<StepId>('1');

  const replace = opened?.replace === '1';
  const from = opened?.from || 'direct';
  const home = from === 'today' || from === 'race' ? '/today' as const : '/plan' as const;
  // The latest of what an answer coming back late is checked against.
  const now = useRef<{ inputs: Inputs | null; answers: Answers | null; step: StepId; ask: number; previewOf: string | null }>(
    { inputs: null, answers: null, step: '1', ask: 0, previewOf: null });
  const asked = useRef(new Map<string, Promise<PlanAnswer>>());
  const done = useRef(new Set<string>());

  const did = useCallback<BuildContext['did']>((action, props = {}, once = false) => {
    const key = `${action}|${props.reason ?? ''}`;
    if (once && done.current.has(key)) return;
    done.current.add(key);
    track('build_action', { action, step: now.current.step, ...props });
  }, []);

  const save = useCallback((a: Answers) => {
    now.current.answers = a;
    setAnswers(a);
    const i = now.current.inputs;
    if (db && i) void kv(db).set(DRAFT_KEY, { starts: i.starts, replace, answers: a, at: Date.now() } satisfies Draft).catch(() => {});
  }, [db, replace]);

  // -- opening ------------------------------------------------------------------------------
  const open = useCallback((w: OpenWith) => setOpened((was) => was ?? w), []);
  const load = useCallback(async (w: OpenWith) => {
    setFailure(null);
    try {
      const again = w.replace === '1';
      const [i, draft, grown] = await Promise.all([builderSource.current().inputs(again),
        db ? kv(db).get<Draft>(DRAFT_KEY).catch(() => null) : null, db ? kv(db).get<boolean>(ADULT_KEY).catch(() => null) : null]);
      // Opened for one race: a plan of its own, not a draft of another.
      const kept = w.race ? null : usableDraft(draft, i, again, Date.now());
      let a = kept ?? freshAnswers(i);
      if (w.coach === '1' && (w.dist || w.date || w.month)) {
        const said = coachPrefill(a, i, w, `u${Date.now()}`);
        a = said.answers;
        setCoachRace(said.ask);
      }
      if (w.race) a = pickRace(a, i, w.race) ?? a;
      now.current.inputs = i;
      keepAdult(!!grown);
      setResumed(!!kept);
      setInputs(i);
      save(a);
      track('build_opened', { from: w.from || 'direct', step: now.current.step, resumed: yes(!!kept), replace: yes(again), typed: yes(!!i.none) });
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) { setClosed(true); return; }
      setFailure({ kind: failureKind(err), message: err instanceof Error ? err.message : '', provider: failureProvider(err) });
    }
  }, [db, save]);
  useEffect(() => { if (opened) void load(opened); }, [opened, load]);
  const retry = useCallback(() => { if (opened) void load(opened); }, [opened, load]);

  const startAgain = useCallback(() => {
    const i = now.current.inputs;
    if (!i) return;
    did('restart');
    const fresh = freshAnswers(i);
    const a = (opened?.race && pickRace(fresh, i, opened.race)) || fresh;
    done.current = new Set();
    now.current.previewOf = null;
    now.current.ask += 1;     // an answer about the old draft still on its way is not for this one
    setPlan({});
    setAsking(false);
    setProblem(null);
    keepExisting(null);
    setCoachRace(null);
    setResumed(false);
    save(a);                  // at step 1, which is not a draft to pick up
    if (db) void kv(db).delete(DRAFT_KEY).catch(() => {});
  }, [db, did, opened, save]);

  // -- asking -------------------------------------------------------------------------------
  /** Each set of answers is asked once and remembered, so going back and forth draws at once. */
  const askFor = useCallback((a: Answers, preview: boolean): { key: string; answer: Promise<PlanAnswer> } => {
    const body = { answers: sendable(a, now.current.inputs!), preview, replace };
    const key = JSON.stringify(body);
    let answer = asked.current.get(key);
    if (!answer) {
      answer = builderSource.current().plan(body);
      asked.current.set(key, answer);
      answer.catch(() => asked.current.delete(key));
      if (asked.current.size > 40) asked.current.delete(asked.current.keys().next().value as string);
    }
    return { key, answer };
  }, [replace]);

  const refresh = useCallback(async () => {
    const { step, answers: a } = now.current;
    if (!a || !now.current.inputs) return;
    const mine = ++now.current.ask;
    const { key, answer } = askFor(a, step === '7');
    // A preview of other answers is never left on the screen beside "Put it on my Garmin".
    if (step === '7' && now.current.previewOf !== key) setPlan((p) => ({ ...p, preview: null }));
    setAsking(true);
    setProblem(null);
    try {
      const d = await answer;
      if (mine !== now.current.ask) return;
      setPlan((p) => ({ amounts: p.amounts, faster_ok: p.faster_ok, ...d }));
      const next = reconcile(now.current.answers!, step, d);
      if (next !== now.current.answers) save(next);
      if (step === '7') {
        now.current.previewOf = d.preview ? askFor(next, true).key : null;
        if (!d.preview) {
          setProblem(d.problem || 'This plan can’t be built from these answers.');
          did('blocked', { reason: 'no plan' }, true);
        }
      } else if (step === '4' && d.problem) setProblem(d.problem);
      if (step === '2' && goalRace(next, now.current.inputs!) && (d.race_note || d.too_close)) did('blocked', { reason: d.race_note ? 'out of range' : 'too close' }, true);
    } catch (err) {
      if (mine === now.current.ask) setProblem(err instanceof Offline ? 'You’re offline. The plan needs Daash to work it out.' : err instanceof Error && err.message ? err.message : 'Daash didn’t answer. Try again in a moment.');
    } finally {
      if (mine === now.current.ask) setAsking(false);
    }
  }, [askFor, save, did]);

  // The step after this one is asked ahead, so moving on doesn't wait on the server.
  useEffect(() => {
    if (!answers) return undefined;
    const t = setTimeout(() => {
      const s = now.current.step, a = now.current.answers;
      if (a && !['7', 'hurt'].includes(s)) askFor(a, ['4', '5', '6'].includes(s)).answer.catch(() => {});
    }, 250);
    return () => clearTimeout(t);
  }, [answers, step, askFor]);

  const count = useCallback((s: StepId, a: Answers, i: Inputs, p: PlanAnswer) => {
    const n = stepNumber(s);
    const goal = goalRace(a, i);
    track('build_step', { step: s, from, replace: yes(replace), ...(n === 7 ? {
      days: a.days, style: a.style, amount: a.amount, gentle: yes(a.injury !== 'none'), open: yes(a.open), level: a.level, typed: yes(!!i.none),
      races: a.races.filter((r) => !outside(r, i) && r.tier !== 'C').length, dist: goal ? distWord(goal.km) : a.open_distance,
      goal: goal ? (a.goal_time ? 'time' : 'no time') : a.open_goal, ...(goal && a.goal_time && p.verdict ? { verdict: p.verdict.kind } : {}) } : {}) });
  }, [from, replace]);

  const latestPlan = useRef(plan);
  useEffect(() => { latestPlan.current = plan; }, [plan]);
  const enter = useCallback((s: StepId) => {
    now.current.step = s;
    setStep(s);
    const a = now.current.answers, i = now.current.inputs;
    if (!a || !i) return;
    const n = stepNumber(s);
    if (!done.current.has(`step|${s}`) && (n === null || n > a.reached || n === 1)) {
      done.current.add(`step|${s}`);
      count(s, a, i, latestPlan.current);
    }
    if (n !== null && n > a.reached) save({ ...a, reached: n });
    setProblem(null);
    if (['2', '3', '4', '6', '7'].includes(s)) void refresh();
  }, [refresh, save, count]);

  const change = useCallback((next: Answers, ask = false) => {
    save(next);
    if (ask) void refresh();
  }, [save, refresh]);

  const pickStart = useCallback((date: string | null, weeksLater: number) => {
    if (!now.current.answers) return;
    did('start', { weeks: weeksLater });
    keepExisting(null);   // other weeks, so what is already on them is asked again
    // Said at once; the rest follows when the server answers.
    setPlan((p) => (p.start ? { ...p, start: { ...p.start, ...p.start.options[weeksLater] } } : p));
    change({ ...now.current.answers, start: date }, true);
  }, [change, did]);

  // -- sending ------------------------------------------------------------------------------
  const settle = useCallback(async (j: SendJob) => {
    setJob(j);
    setClock((c) => (c ? tickClock(c, j.sent ?? 0, Date.now()) : startClock(j.sent ?? 0, Date.now())));
    if (j.state !== 'done') return;
    if (db) await kv(db).delete(DRAFT_KEY).catch(() => {});
    await clearPlanCaches(db).catch(() => {});
    planChanged();
  }, [db]);

  const send = useCallback<BuildContext['send']>(async (again) => {
    const { answers: a, inputs: i } = now.current;
    if (!a || !i || sending) return null;
    setSending(true);
    did(again ? 'retry' : 'send', again ? {} : { replace: yes(replace), ...(plan.elsewhere && existing ? { existing } : {}) });
    const source = builderSource.current();
    try {
      let j: SendJob;
      try {
        j = await source.send({ answers: sendable(a, i), retry: again, replace, from, existing: plan.elsewhere ? existing : null });
      } catch (err) {
        // No answer isn't "not sent": Daash may have started, so it is asked before the runner is told to try again.
        const running = err instanceof ApiError && err.status < 500 ? null : await source.status().catch(() => null);
        if (running?.state !== 'sending') throw err;
        j = running;
      }
      setClock(startClock(j.sent ?? 0, Date.now()));
      await settle(j);
      return null;
    } catch (err) {
      if (err instanceof Offline) return 'You’re offline, so nothing was sent. Try again when you’re back online.';
      return err instanceof Error && err.message ? err.message : 'That didn’t send. Try again in a moment.';
    } finally {
      setSending(false);
    }
  }, [sending, did, replace, plan.elsewhere, existing, from, settle]);

  const poll = useCallback(async () => {
    try {
      const j = await builderSource.current().status();
      await settle(j);
      return j;
    } catch { return null; }   // a missed look: the plan carries on going on, and the next one says so
  }, [settle]);

  const setAdult = useCallback((on: boolean) => {
    keepAdult(on);
    if (db) void kv(db).set(ADULT_KEY, on).catch(() => {});
  }, [db]);
  const setExisting = useCallback((v: 'replace' | 'keep') => { did('existing', { choice: v }); keepExisting(v); }, [did]);
  const coachRaceAsked = useCallback(() => setCoachRace(null), []);

  const value = useMemo<BuildContext>(() => ({
    inputs, answers, plan, asking, problem, failure, closed, replace, resumed, home, adult, existing, coachRace, job, clock, sending,
    open, retry, startAgain, enter, change, pickStart, setAdult, setExisting, coachRaceAsked, did, send, poll,
  }), [inputs, answers, plan, asking, problem, failure, closed, replace, resumed, home, adult, existing, coachRace, job, clock, sending,
    open, retry, startAgain, enter, change, pickStart, setAdult, setExisting, coachRaceAsked, did, send, poll]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** Out of the builder: Today when it was opened there, else Plan. */
export function useLeaveBuild(): () => void {
  const router = useRouter();
  const { home } = useBuild();
  return useCallback(() => router.dismissTo(home), [router, home]);
}
