// The editor's state (milestone 14, section 4): the template, the chips, the open picker, the
// day, the problems and the one guardrail line. The routes add navigation and the watch; tests
// use it bare. Everything here is deterministic and the same with the Coach on or off.
import { useCallback, useMemo, useState } from 'react';

import { clashes } from '../../domain/backToBack';
import { efforts as effortsFor, defaultEfforts, paces, type Efforts } from '../../domain/paces';
import { received, validate, type Problem, type WorkoutV1 } from '../../domain/workout';
import { announce } from '../../ui/motion';
import { allSessions, type PlanSession, type PlanVM } from '../plan/model';
import type { WatchOp } from '../watch/queue';
import {
  estimateWords, fromWorkout, problemsOf, setLength, setOn, setRecoveryHow, setRecoveryOff, setRecoveryOn, setReps, setTarget, template, toWorkout, totals, typeOf,
  type EditorProblem, type EditorState, type FieldId, type Length, type RecoveryHow, type Role, type TemplateKey, type EditorTarget,
} from './editor';
import { baselineOf, guardrailLine, loadOf, loadOfState } from './guardrail';
import { builtFrom, dayChoices, firstFreeDay, workoutTotals, type Built } from './model';

/** Two hard days in a row on the chosen day: said, never blocked. */
export function ruleFor(vm: PlanVM | null, b: Built | null, date: string, replacing: PlanSession | null): string | null {
  if (!vm || !b) return null;
  const others = allSessions(vm).filter((s) => s.type !== 'rest' && s.id !== replacing?.id)
    .map((s) => ({ id: s.id, date: s.date, type: s.type, distance_km: s.distanceKm }));
  const mine = { id: '__built__', date, type: b.type, distance_km: b.distanceKm };
  const clash = clashes([...others, mine]).find((c) => c.first.id === mine.id || c.second.id === mine.id);
  return clash ? `Two hard days in a row: ${clash.message}. You can still save it.` : null;
}

/** "Paces from your 10K of 43:30 (12 Oct)", or what the default is and when it stops being one. */
export function pacesLine(vm: PlanVM | null, trying: boolean): string {
  const basis = vm?.basis;
  if (basis) return paces(basis.raceKm, basis.raceSeconds, { raceDate: basis.raceDate }).basis.replace(/^Based on/, 'Paces from');
  return trying ? 'Paces from a 10K of 45:00 until you connect a watch.' : 'Paces from a 10K of 45:00. Yours come with your plan.';
}

export type EditorOptions = {
  vm: PlanVM | null;
  today: string;
  /** Editing a planned session: its workout opens in the editor, and saving replaces it. */
  replacing?: PlanSession | null;
  /** A workout to review, from the Coach: editable when the editor can hold it, else listed as it is. */
  review?: { workout: WorkoutV1; date: string | null } | null;
  /** The template to open on; null shows the picker of types first. */
  start?: TemplateKey | null;
  /** Before sign-up: nothing to compare against, and the paces say so. */
  trying?: boolean;
  /** What this phone sent lately, for the guardrail's idea of "usual". */
  ops?: WatchOp[];
  now?: number;
};

export function useEditor({ vm, today, replacing = null, review = null, start = null, trying = false, ops = [], now: given_now }: EditorOptions) {
  const [now] = useState(() => given_now ?? Date.now());
  const found: Efforts = useMemo(() => (vm?.basis ? effortsFor(vm.basis.raceKm, vm.basis.raceSeconds) : defaultEfforts()), [vm?.basis]);
  const days = useMemo(() => dayChoices(vm, today), [vm, today]);

  const given = replacing?.detail?.workout ?? review?.workout ?? null;
  const fitted = useMemo(() => (given ? fromWorkout(given, found, replacing?.type ?? null) : null), [given, found, replacing?.type]);
  const [state, setState] = useState<EditorState | null>(() => fitted ?? (start ? template(start) : null));
  // A workout the editor can't hold (a pyramid, fartlek) is listed as it is and sent unchanged.
  const readOnly: WorkoutV1 | null = !state && given ? given : null;

  const [day, setDay] = useState(() => replacing?.date ?? review?.date ?? firstFreeDay(days));
  const [open, setOpen] = useState<FieldId | null>(null);
  const [attempted, setAttempted] = useState(false);

  const change = useCallback((f: (s: EditorState) => EditorState) => setState((s) => (s ? f(s) : s)), []);

  const problems: EditorProblem[] = useMemo(() => {
    if (state) return problemsOf(state, found);
    if (readOnly) return validate(readOnly, { strict: true }).map((p: Problem) => ({ ...p, fieldId: null }));
    return [];
  }, [state, readOnly, found]);

  const built: Built | null = useMemo(() => {
    if (problems.length) return null;
    if (state) {
      const w = received(toWorkout(state, found));
      return builtFrom(w, { found, date: day, type: typeOf(state), totals: totals(state, found) });
    }
    if (readOnly) {
      const w = received(readOnly);
      return builtFrom(w, { found, date: day, totals: workoutTotals(w, found) });
    }
    return null;
  }, [problems, state, readOnly, found, day]);

  const estimate = state ? estimateWords(state, found) : built?.estimate ?? '';
  const baseline = useMemo(() => baselineOf(vm, ops, found, { replacingId: replacing?.id, now }), [vm, ops, found, replacing?.id, now]);
  const guardrail = useMemo(() => {
    const load = state ? loadOfState(state, found) : readOnly && !problems.length ? loadOf(received(readOnly), found) : null;
    return load ? guardrailLine(load, baseline, ruleFor(vm, built, day, replacing)) : null;
  }, [state, readOnly, problems, found, baseline, vm, built, day, replacing]);

  return {
    found, state, readOnly, days, day, setDay, open, attempted, problems, built, estimate, guardrail,
    pacesLine: pacesLine(vm, trying),
    editing: !!replacing,
    pick: (key: TemplateKey) => { setState(template(key)); setOpen(null); },
    toggle: (id: FieldId) => setOpen((o) => (o === id ? null : id)),
    close: () => setOpen(null),
    // The chips' setters.
    setReps: (n: number) => change((s) => setReps(s, n)),
    setLength: (role: Role, l: Length) => change((s) => setLength(s, role, l)),
    setTarget: (role: Role, t: EditorTarget) => change((s) => setTarget(s, role, t)),
    setHow: (how: RecoveryHow) => change((s) => setRecoveryHow(s, how)),
    recoveryOff: () => { change(setRecoveryOff); setOpen(null); },
    recoveryOn: () => change(setRecoveryOn),
    setOn: (role: 'warmup' | 'cooldown' | 'finish', on: boolean) => { change((s) => setOn(s, role, on)); setOpen(null); },
    /** Save and send: the workout when it is valid, else null with the first problem said. Never a partial one. */
    save: (): Built | null => {
      if (built) return built;
      setAttempted(true);
      if (problems[0]) announce(problems[0].message);
      return null;
    },
  };
}

export type Editor = ReturnType<typeof useEditor>;
