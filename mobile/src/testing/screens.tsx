// Every screen of the app, for the tests that go over all of them (smoke, the snapshot
// matrix, focus order). The route map is read from src/app on disk, so a new route is in
// it without being listed here; SCREENS says how to open each one (a test fails when a
// route on disk has no entry). Test-only: imports the testing library.
import fs from 'fs';
import path from 'path';
import { act, cleanup, fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import { router, Stack } from 'expo-router';
import type { ComponentType, ReactNode } from 'react';
import { Dimensions } from 'react-native';

import { OnboardingStack } from '../app/onboarding/_layout';
import { FakeCoach, sampleKnown } from '../features/coach/fake';
import type { CoachApi } from '../features/coach/api';
import type { ServerMessage } from '../features/coach/model';
import { CoachApiContext } from '../features/coach/source';
import { OnboardingProvider } from '../features/onboarding/OnboardingProvider';
import { localToday, setTodayForTests } from '../data/today';
import { sampleImport, sampleReveal } from '../features/sample/onboarding';
import { sampleRace } from '../features/sample/race';
import { samplePlanVM } from '../features/sample/planVM';
import { sampleSource } from '../features/planBuilder/source';
import { freshAnswers, sendable } from '../features/planBuilder/model';
import { weekOneProposal } from '../features/onboarding/week1';
import { findSession } from '../features/plan/model';
import { DeviceShareIO, ShareIOContext, type ShareIO } from '../features/share/io';
import { skipProposal } from '../features/watch/proposals';
import { memoryStore, type WatchStore } from '../features/watch/store';
import { FakeGarmin, type WatchTransport } from '../features/watch/transport';
import { SAMPLE_A, setStrengthSceneForTests, type Scene } from '../features/strength/sample';
import { StrengthProvider } from '../features/strength/StrengthProvider';
import { useWatch, WatchProvider, type WatchContext } from '../features/watch/WatchProvider';
import { DEFAULT_FLAGS } from '../flags/flags';
import { FlagsProvider } from '../flags/FlagsProvider';
import { ThemeProvider } from '../theme/ThemeProvider';
import { AppFrame, SessionGate } from '../ui/SessionGate';
import { dataMode, type DataMode } from './dataMode';
import { addDays } from '../domain/format';
import { PINNED_TODAY, SAMPLE_IDS } from './sample';

let queue: WatchContext | null = null;
function Probe() { queue = useWatch(); return null; }
/** The watch queue of the app rendered last. */
export const watchQueue = (): WatchContext => queue!;

// The Coach for these screens: one exchange about Wednesday's run, a memory
// note and one pending proposal, written today, so the thread draws every kind of row.
const at = () => Math.floor(Date.now() / 1000);
export const COACH_MESSAGES = (): ServerMessage[] => [
  { id: 1, role: 'user', text: 'Why did rep 6 feel harder?', status: 'sent', at: at(), context: { kind: 'run', id: SAMPLE_IDS.runWed, label: 'About · Wed 20 · 6 × 800 m' } },
  { id: 2, role: 'assistant', text: 'Rep pace averaged 4:01. Your peak heart rate on rep 6 was 172, 4 bpm above rep 5.', status: 'done', at: at(), sources: ['Run · Garmin'] },
  { id: 3, role: 'user', text: 'I’m away 1 to 3 Dec. Make it easier then', status: 'sent', at: at() },
  { id: 4, role: 'memory', text: 'Travelling 1 to 3 Dec', status: 'done', at: at() },
  { id: 5, role: 'action', text: 'Make today easier: 3 × 2 km at threshold becomes Easy 6 km.', status: 'pending', tool: 'easier', request: { kind: 'easier' }, at: at() },
];

const APP_DIR = path.join(__dirname, '..', 'app');

/** Every route file under src/app, as expo-router names it ('(tabs)/today/index', 'coach/filter', …). */
export function routeFiles(dir = APP_DIR, base = ''): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const rel = base ? `${base}/${e.name}` : e.name;
    if (e.isDirectory()) return routeFiles(path.join(dir, e.name), rel);
    return /\.tsx?$/.test(e.name) && !/\.test\./.test(e.name) ? [rel.replace(/\.tsx?$/, '')] : [];
  }).sort();
}

/** Screens (not layouts) a runner can land on. The root index and the old coach/clear only redirect; +native-intent only rewrites links. */
export const screenRoutes = () => routeFiles().filter((r) => !/(^|\/)_layout$/.test(r) && r !== 'index' && r !== '(tabs)/coach/clear' && r !== '+native-intent');

const realShare = new DeviceShareIO();

export function app(_scheme: 'dark' = 'dark', coach = true, opts: {
  messages?: () => ServerMessage[]; api?: CoachApi; garmin?: WatchTransport; watchStore?: WatchStore;
  /** The device's day (the sample is dated from it). Every app starts on the tests' own day unless it says. */
  day?: string;
  /** What the share sheet captures and sends with (the device's, over the mocked native modules, when absent). */
  share?: ShareIO;
} = {}) {
  setTodayForTests(opts.day ?? PINNED_TODAY);
  const Root = ({ children }: { children?: ReactNode }) => (
    <ThemeProvider>
      <SessionGate>
        <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: coach }}>
          <WatchProvider transport={opts.garmin ?? new FakeGarmin()} store={opts.watchStore ?? memoryStore()} auto={false} pollEveryMs={0}>
            <CoachApiContext.Provider value={opts.api ?? new FakeCoach({ messages: (opts.messages ?? COACH_MESSAGES)(), known: sampleKnown() })}>
              <StrengthProvider>
              <Probe />
              <ShareIOContext.Provider value={opts.share ?? realShare}>
                <AppFrame>
                  {children ?? <Stack screenOptions={{ headerShown: false }} />}
                </AppFrame>
              </ShareIOContext.Provider>
              </StrengthProvider>
            </CoachApiContext.Provider>
          </WatchProvider>
        </FlagsProvider>
      </SessionGate>
    </ThemeProvider>
  );
  // Each route's whole module, not just its component: a layout's `unstable_settings` (the
  // anchor a sheet opened by link sits over) is lost when only `default` is mapped.
  const map: Record<string, ComponentType<any> | { default: ComponentType<any> }> = {};
  for (const r of routeFiles()) {
    if (r === '_layout' || r === 'index' || r === '+native-intent') continue;
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    map[r] = require(path.join(APP_DIR, r));
  }
  map._layout = () => <Root />;
  // Onboarding part way through (the persona's goal, import and plan), so every step has what it shows.
  map['onboarding/_layout'] = () => (
    <OnboardingProvider initial={{ goal: { kind: 'race', ...sampleRace(localToday()) }, result: sampleImport(localToday()), reveal: sampleReveal({ kind: 'race', ...sampleRace(localToday()) }, localToday(), false) }}>
      <OnboardingStack />
    </OnboardingProvider>
  );
  return map;
}

export type ScreenCase = {
  name: string;
  /** The route file it opens. */
  route: string;
  url: string;
  /** The screen's root test id. */
  id: string;
  /** The device's day for this case (the sample is dated from it); the tests' own day when absent. */
  day?: string;
  /** Needs a proposal staged first; url gets the proposal's id. */
  staged?: boolean;
  /** Drawn over the tab's first screen (a sheet): the screen behind has no fill (accent or danger). */
  sheet?: boolean;
  /** Opened from this screen (pushed over it) rather than straight from its link. */
  from?: string;
  /**
   * Has a primary action, and what kind: 'accent' (the orange button: every primary action) or 'danger' (the red fill, only for
   * a destructive action: Clear memory). Exactly one such fill at rest; screens without one have none.
   */
  primary?: 'accent' | 'danger';
  /** The primary is a Coach action, so it is there only with the Coach on (Run Detail's Ask the coach). */
  primaryWithCoach?: boolean;
  /** Only with the Coach on (the Coach tab's own screens). */
  coachOnly?: boolean;
  /** A part of the screen that isn't a route of its own: Plan's Block. */
  tab?: 'Block';
  /** How the server answers Today's and Plan's sources (state cases; src/matrix/states.test.tsx mocks them). */
  data?: DataMode;
  /** The Coach's server for this case (state cases: empty, offline, streaming). */
  coachApi?: () => CoachApi;
  /** Strength: what is on the sample runner's phone, and in the plan, for this case (features/strength/sample.ts). None when absent. */
  scene?: Scene;
  /** Something done before the app opens, on the case's day. */
  before?: () => Promise<void>;
  /** Something done once the screen is up (send a message, so the reply is streaming). */
  setup?: () => Promise<void>;
  /** The root once setup is done, when it went to another screen. */
  up?: string;
};

/** Week 1 of the persona's new plan, confirmed and sent: the stand-in Garmin takes it and the watch has it at once. */
async function sendWeekOne() {
  const p = weekOneProposal(sampleReveal({ kind: 'race', ...sampleRace(localToday()) }, localToday(), false));
  await act(async () => { watchQueue().stage(p); watchQueue().confirm(p.id); });
  await act(async () => { await watchQueue().pump(); });
  await screen.findByTestId('success-check');
}

/** The plan builder's sample plan, being sent: asked about `looks` times already (four and it is done). */
const sendPlan = (looks: number) => async () => {
  const inputs = await sampleSource.inputs(false);
  await sampleSource.send({ answers: sendable(freshAnswers(inputs), inputs), retry: false, replace: false, from: 'plan', existing: null });
  for (let k = 0; k < looks; k += 1) await sampleSource.status();
};

export const SCREENS: ScreenCase[] = [
  // The sample's day (an intervals day): the next session's "See the session" is Today's one primary (the share icon, the quiet one, is not).
  { name: 'Today', route: '(tabs)/today/index', url: '/today', id: 'today', primary: 'accent' },
  // An easy day of the sample plan: the easy run is done this morning (Done today, on target), Friday's session is next.
  { name: 'Today · done this morning', route: '(tabs)/today/index', url: '/today', id: 'done-today', day: '2027-01-20', primary: 'accent' },
  // Week 1 of the plan is next week: Today says so and offers this week's sessions (the sample on Mon 30 Nov 2026).
  { name: 'Today · plan starts later', route: '(tabs)/today/index', url: '/today', id: 'plan-start', day: '2026-11-30' },   // nothing is planned that Monday: no session, so no primary
  { name: 'Readiness sheet', route: '(tabs)/today/readiness', url: '/today/readiness?signal=sleep', id: 'readiness-sheet', sheet: true },
  // The other ways to spend the day (by their link): on the sample's back-off day "Make it easier" is the sheet's one primary.
  // Not feeling 100% from the next session (the web app's, ported Dec 4): the server's choices for the sample's intervals,
  // then its days off. "Change my week" has no fill until a choice is picked, so no primary.
  { name: 'Not feeling 100%', route: '(tabs)/today/not100', url: '/today/not100', id: 'not100-choices', sheet: true },
  { name: 'Not feeling 100% · days off', route: '(tabs)/today/not100', url: '/today/not100?off=1', id: 'not100-days-off', sheet: true },
  // Progress (N07): the race estimate, snapshot, fitness and weekly volume from the sample's synthetic extras; no primary action.
  { name: 'Progress', route: '(tabs)/progress/index', url: '/progress', id: 'progress-screen' },
  // First connect: the sample before week 1 (week 1 is next week), 12 weeks of runs imported.
  { name: 'Progress · first connect', route: '(tabs)/progress/index', url: '/progress', id: 'progress-sync', day: '2026-11-30' },
  // Every section open, with the Long runs and the Quality tab (the "-open" boards).
  { name: 'Progress · long runs open', route: '(tabs)/progress/index', url: '/progress?open=long', id: 'long-detail' },
  { name: 'Progress · quality open', route: '(tabs)/progress/index', url: '/progress?open=quality', id: 'quality-detail' },
  // Goal confidence: the same words as the web app's #/confidence, from the sample answer.
  { name: 'Goal confidence', route: '(tabs)/progress/confidence', url: '/progress/confidence', id: 'confidence-screen' },
  { name: 'Plan · Week', route: '(tabs)/plan/index', url: '/plan', id: 'week-title', primary: 'accent' },
  { name: 'Plan · Block', route: '(tabs)/plan/index', url: '/plan', id: 'block', tab: 'Block' },
  { name: 'Session detail', route: '(tabs)/plan/session/[id]', url: `/plan/session/${SAMPLE_IDS.nextTempo}`, id: 'session', primary: 'accent' },
  // A session on the watch's calendar, today's intervals: Move, Swap and Skip, then Not feeling 100% (offered by the server for it).
  { name: 'Session detail · on the watch', route: '(tabs)/plan/session/[id]', url: `/plan/session/${SAMPLE_IDS.today}`, id: 'session' },
  // The same sheet from that session's screen: the server's choices for it.
  { name: 'Not feeling 100% · from a session', route: '(tabs)/plan/not100', url: `/plan/not100?id=${SAMPLE_IDS.today}`, id: 'not100-choices', sheet: true },
  // Today's week strip opens a planned day by its date: the plan stack finds the session and hands over to its detail.
  { name: 'Session detail (a planned day)', route: '(tabs)/plan/day', url: `/plan/day?date=${addDays(PINNED_TODAY, 11)}`, id: 'session', primary: 'accent' },
  // Share a session as an image (milestone 15): the card, Include paces, Look, Share (the sheet's one accent) and Close.
  { name: 'Share session', route: '(tabs)/plan/share', url: `/plan/share?id=${SAMPLE_IDS.nextTempo}`, id: 'share-sheet', primary: 'accent' },
  // How a run counted (matching): opened from a matched row's "· Change". The sample's sessions carry no match, so Cancel only.
  { name: 'Change sheet', route: '(tabs)/plan/change', url: `/plan/change?id=${SAMPLE_IDS.nextTempo}`, id: 'change-sheet', sheet: true },
  { name: 'Move sheet', route: '(tabs)/plan/move', url: `/plan/move?id=${SAMPLE_IDS.nextTempo}`, id: 'move-sheet', sheet: true },
  { name: 'Life happened', route: '(tabs)/plan/life', url: '/plan/life', id: 'life-sheet', sheet: true, primary: 'accent' },
  // The workout editor (milestone 14): the types first, then a template with its chips, then a planned session opened to edit.
  { name: 'Builder', route: '(tabs)/plan/builder', url: '/plan/builder', id: 'builder' },
  { name: 'Builder · intervals', route: '(tabs)/plan/builder', url: '/plan/builder?start=intervals', id: 'builder', primary: 'accent' },
  { name: 'Builder · edit', route: '(tabs)/plan/builder', url: `/plan/builder?id=${SAMPLE_IDS.today}`, id: 'builder', primary: 'accent' },
  // Run Detail (restyle N03): Ask the coach is its one primary, the accent fill, with the Coach on; share is the header's small icon.
  { name: 'Post-run (Plan)', route: '(tabs)/plan/run/[id]', url: `/plan/run/${SAMPLE_IDS.runWed}`, id: 'run', primary: 'accent', primaryWithCoach: true },
  { name: 'Post-run (Today)', route: '(tabs)/today/run/[id]', url: `/today/run/${SAMPLE_IDS.runThu}`, id: 'run', primary: 'accent', primaryWithCoach: true },
  // The sample's COROS is live (no reconnect card), so You has no primary action.
  { name: 'You', route: '(tabs)/you/index', url: '/you', id: 'you' },
  { name: 'Connections', route: '(tabs)/you/connections', url: '/you/connections', id: 'connections' },
  { name: 'Source priority', route: '(tabs)/you/priority', url: '/you/priority', id: 'priority' },
  { name: 'What Daash can see', route: '(tabs)/you/see', url: '/you/see', id: 'see-sheet', sheet: true },
  { name: 'Trouble connecting', route: '(tabs)/you/trouble', url: '/you/trouble', id: 'trouble-sheet', sheet: true },
  { name: 'Request a device', route: '(tabs)/you/request', url: '/you/request', id: 'request-sheet', sheet: true },
  { name: 'Send feedback', route: '(tabs)/you/feedback', url: '/you/feedback', id: 'feedback-sheet', sheet: true },
  { name: 'Widgets setup', route: '(tabs)/you/widgets', url: '/you/widgets', id: 'widgets' },
  { name: 'Activities', route: '(tabs)/you/activities', url: '/you/activities', id: 'activities' },
  { name: 'Post-run (You)', route: '(tabs)/you/run/[id]', url: `/you/run/${SAMPLE_IDS.runTue}`, id: 'run', primary: 'accent', primaryWithCoach: true },
  { name: 'Post-run (Progress)', route: '(tabs)/progress/run/[id]', url: `/progress/run/${SAMPLE_IDS.runTue}`, id: 'run', primary: 'accent', primaryWithCoach: true },
  { name: 'Training settings', route: '(tabs)/you/training', url: '/you/training', id: 'training' },
  { name: 'Settings and account', route: '(tabs)/you/account', url: '/you/account', id: 'account' },
  { name: 'Notifications', route: '(tabs)/you/notifications', url: '/you/notifications', id: 'notifications' },
  { name: 'Privacy', route: '(tabs)/you/privacy', url: '/you/privacy', id: 'privacy' },
  { name: 'Help', route: '(tabs)/you/help', url: '/you/help', id: 'help' },
  // Its confirm is secondary (not the main action, and not red): no primary fill (the owner's answer, 3 Dec).
  { name: 'Sign out', route: '(tabs)/you/sign-out', url: '/you/sign-out', id: 'sign-out-sheet', sheet: true },
  // Development builds only (Jest is one): Try onboarding and Reset to new user.
  { name: 'Debug', route: '(tabs)/you/debug', url: '/you/debug', id: 'debug' },
  { name: 'Components', route: '(tabs)/you/components', url: '/you/components', id: 'catalogue', primary: 'accent' },
  { name: 'Coach', route: '(tabs)/coach/index', url: '/coach', id: 'coach', coachOnly: true, primary: 'accent' },
  { name: 'Coach · from a run', route: '(tabs)/coach/index', url: `/coach?run=${SAMPLE_IDS.runWed}&label=Wed%2020%20%C2%B7%206%20%C3%97%20800%20m`, id: 'coach', coachOnly: true, primary: 'accent' },
  { name: 'Coach · menu', route: '(tabs)/coach/menu', url: '/coach/menu', id: 'coach-menu', sheet: true, coachOnly: true },
  { name: 'Coach · filter', route: '(tabs)/coach/filter', url: '/coach/filter', id: 'coach-filter-sheet', sheet: true, coachOnly: true },
  // After a thumbs-down: what was wrong (chips and a note). Send is off until a chip or a word is given, so no fill at rest.
  { name: 'Coach · what was wrong', route: '(tabs)/coach/why', url: '/coach/why?id=4', id: 'why-sheet', sheet: true, coachOnly: true },
  // One list, the server's (Dec 6): What the coach knows, or Training preferences with the Coach off.
  { name: 'What the coach knows', route: '(tabs)/you/memory', url: '/you/memory', id: 'memory' },
  { name: 'What the coach knows · add', route: '(tabs)/you/memory-edit', url: '/you/memory-edit', id: 'memory-edit', sheet: true },
  { name: 'What the coach knows · clear', route: '(tabs)/you/memory-clear', url: '/you/memory-clear', id: 'memory-clear-sheet', sheet: true, coachOnly: true, primary: 'danger' },
  { name: 'Onboarding · welcome', route: 'onboarding/index', url: '/onboarding', id: 'welcome', primary: 'accent' },
  { name: 'Onboarding · try', route: 'onboarding/try', url: '/onboarding/try', id: 'try-card', primary: 'accent' },
  { name: 'Onboarding · goal', route: 'onboarding/goal', url: '/onboarding/goal', id: 'ob-goal', primary: 'accent' },
  { name: 'Onboarding · goal from Plan', route: 'onboarding/goal', url: '/onboarding/goal?from=plan', id: 'ob-goal', primary: 'accent' },
  { name: 'Onboarding · paces', route: 'onboarding/paces', url: '/onboarding/paces', id: 'ob-paces', primary: 'accent' },
  { name: 'Onboarding · questions', route: 'onboarding/questions', url: '/onboarding/questions', id: 'ob-questions' },
  { name: 'Onboarding · result', route: 'onboarding/result', url: '/onboarding/result', id: 'ob-result', primary: 'accent' },
  { name: 'Onboarding · reveal', route: 'onboarding/reveal', url: '/onboarding/reveal', id: 'ob-reveal', primary: 'accent' },
  { name: 'Onboarding · landed, sending', route: 'onboarding/landed', url: '/onboarding/landed', id: 'ob-landed' },
  // Week 1 confirmed and on the watch: the success screen, listing what was sent (milestone 14).
  { name: 'Onboarding · landed', route: 'onboarding/landed', url: '/onboarding/landed', id: 'ob-landed', primary: 'accent', setup: sendWeekOne },
  // The plan builder: one ink button on each step, and the red one on the last, once "18 or over" is ticked.
  { name: 'Build · your running', route: 'build/index', url: '/build?from=plan', id: 'build-1', primary: 'accent' },
  { name: 'Build · races', route: 'build/[step]', url: '/build/2', id: 'build-2', primary: 'accent' },
  { name: 'Build · no race', route: 'build/[step]', url: '/build/2c', id: 'build-2c', primary: 'accent' },
  { name: 'Build · days and start', route: 'build/[step]', url: '/build/3', id: 'build-3', primary: 'accent' },
  { name: 'Build · how much', route: 'build/[step]', url: '/build/4', id: 'build-4', primary: 'accent' },
  { name: 'Build · injuries', route: 'build/[step]', url: '/build/5', id: 'build-5', primary: 'accent' },
  { name: 'Build · style', route: 'build/[step]', url: '/build/6', id: 'build-6', primary: 'accent' },
  { name: 'Build · get it looked at', route: 'build/[step]', url: '/build/hurt', id: 'build-hurt', primary: 'accent' },
  { name: 'Build · your plan', route: 'build/[step]', url: '/build/7', id: 'build-7', primary: 'accent',
    setup: async () => { await fireEvent.press(await screen.findByTestId('build-adult')); } },
  { name: 'Build · when it starts', route: 'build/start', url: '/build/start', id: 'build-start-sheet', sheet: true },
  { name: 'Build · my numbers', route: 'build/numbers', url: '/build/numbers', id: 'build-numbers-sheet', sheet: true, primary: 'accent' },
  { name: 'Build · add a race', route: 'build/race', url: '/build/race', id: 'build-race-sheet', sheet: true, primary: 'accent' },
  { name: 'Build · sending', route: 'build/send', url: '/build/send', id: 'build-sending', before: sendPlan(0) },
  { name: 'Build · sent', route: 'build/send', url: '/build/send', id: 'build-done', primary: 'accent', before: sendPlan(4) },
  // The strength logger (Dec 28): today's session is strength in these, and `scene` says how far the workout has got.
  { name: 'Today · strength', route: '(tabs)/today/index', url: '/today', id: 'planned-lines', scene: 'planned', primary: 'accent' },
  { name: 'Today · workout paused', route: '(tabs)/today/index', url: '/today', id: 'strength-in-progress', scene: 'paused', primary: 'accent' },
  { name: 'Today · workout minimised', route: '(tabs)/today/index', url: '/today', id: 'strength-in-progress', scene: 'mid', primary: 'accent' },
  { name: 'Today · strength done', route: '(tabs)/today/index', url: '/today', id: 'strength-done', scene: 'saved' },
  { name: 'Today · rest day', route: '(tabs)/today/index', url: '/today', id: 'log-strength', scene: 'rest' },
  { name: 'Plan · Week, strength done', route: '(tabs)/plan/index', url: '/plan', id: 'week-title', scene: 'saved', primary: 'accent' },
  { name: 'Session detail · strength', route: '(tabs)/plan/session/[id]', url: `/plan/session/${SAMPLE_A}`, id: 'planned-exercises', scene: 'planned', primary: 'accent' },
  { name: 'New workout', route: '(tabs)/plan/new', url: '/plan/new', id: 'new-workout', sheet: true },
  { name: 'Workout · just started', route: 'strength/index', url: '/strength', id: 'workout', scene: 'started' },
  { name: 'Workout · first ever', route: 'strength/index', url: `/plan/session/${SAMPLE_A}`, id: 'planned-exercises', scene: 'first', setup: async () => { await fireEvent.press(within(screen.getByTestId('session')).getByTestId('button-Start workout')); await screen.findByTestId('workout-first'); }, up: 'workout-first' },
  { name: 'Workout · resting', route: 'strength/index', url: '/strength', id: 'rest-bar', scene: 'mid', primary: 'accent' },
  { name: 'Workout · rest done', route: 'strength/index', url: '/strength', id: 'rest-done', scene: 'rested' },
  { name: 'Workout · late', route: 'strength/index', url: '/strength', id: 'workout', scene: 'late' },
  { name: 'Workout · add exercise', route: 'strength/add', url: '/strength/add', id: 'add-exercise', scene: 'mid' },
  { name: 'Workout · reorder', route: 'strength/order', url: '/strength/order', id: 'reorder', scene: 'mid', primary: 'accent' },
  { name: 'Workout · exercise options', route: 'strength/exercise', url: '/strength', id: 'workout', scene: 'mid', sheet: true, setup: async () => { await fireEvent.press(screen.getAllByLabelText(/ options$/)[1]); }, up: 'exercise-menu' },
  { name: 'Workout · options', route: 'strength/options', url: '/strength/options', id: 'workout-menu', scene: 'mid', sheet: true },
  { name: 'Workout · sets not ticked', route: 'strength/unticked', url: '/strength/unticked', id: 'unticked', scene: 'late', primary: 'accent' },
  { name: 'Workout · finish', route: 'strength/finish', url: '/strength/finish', id: 'finish', scene: 'late', primary: 'accent' },
  { name: 'Workout · discard', route: 'discard-workout', url: '/discard-workout', id: 'discard-workout', scene: 'mid', primary: 'accent' },
  { name: 'Saved workout (Today)', route: '(tabs)/today/strength/[id]', url: '/today/strength/sample-today', id: 'saved-workout', scene: 'saved', primary: 'accent' },
  { name: 'Saved workout (Plan)', route: '(tabs)/plan/strength/[id]', url: '/plan/strength/sample-today', id: 'saved-workout', scene: 'saved', primary: 'accent' },
  { name: 'Saved workout (Progress)', route: '(tabs)/progress/strength/[id]', url: '/progress/strength/sample-a1', id: 'saved-workout', primary: 'accent' },
  { name: 'Exercise history (Today)', route: '(tabs)/today/exercise', url: '/today/exercise?key=goblet%20squat%7Cdumbbell', id: 'exercise-history', scene: 'saved' },
  { name: 'Exercise history (Plan)', route: '(tabs)/plan/exercise', url: '/plan/exercise?key=plank%7Cbodyweight', id: 'exercise-history' },
  { name: 'Exercise history (Progress)', route: '(tabs)/progress/exercise', url: '/progress/exercise?key=split%20squat%7Cdumbbells', id: 'exercise-history' },
  { name: 'Exercises', route: '(tabs)/progress/exercises', url: '/progress/exercises', id: 'exercises' },
  { name: 'Sign-in return, not finished', route: 'oauth/callback', url: '/oauth/callback?error=server_error', id: 'oauth-problem', primary: 'accent' },
  { name: 'New week (diff)', route: '(tabs)/plan/new-week', url: '/plan/new-week?id=', id: 'diff', staged: true, primary: 'accent' },
  { name: 'New week from Today (diff)', route: '(tabs)/today/new-week', url: '/today/new-week?id=', id: 'diff', staged: true, primary: 'accent' },
  { name: 'New week from the Coach (diff)', route: '(tabs)/coach/new-week', url: '/coach/new-week?id=', id: 'diff', staged: true, coachOnly: true, primary: 'accent' },
  { name: 'Watch confirm', route: 'watch/confirm', url: '/watch/confirm?id=', id: 'confirm-sheet', staged: true, sheet: true, primary: 'accent' },
];

/**
 * States that aren't routes of their own (the Skeleton, Offline, Syncing and Coach boards):
 * a first answer that hasn't come, no connection, an expired Garmin sign-in, empty data, and
 * the Coach empty, offline and streaming. Only the snapshot matrix walks these
 * (src/matrix/states.test.tsx, which mocks the sources `data` steers).
 */
export const STATE_SCREENS: ScreenCase[] = [
  { name: 'Today · loading', route: '(tabs)/today/index', url: '/today', id: 'today-loading', data: 'loading' },
  { name: 'Today · offline', route: '(tabs)/today/index', url: '/today', id: 'today-error', data: 'offline' },
  { name: 'Today · Garmin sign-in expired', route: '(tabs)/today/index', url: '/today', id: 'today-error', data: 'reconnect', primary: 'accent' },
  { name: 'Today · nothing planned', route: '(tabs)/today/index', url: '/today', id: 'today', data: 'empty' },
  { name: 'Plan · loading', route: '(tabs)/plan/index', url: '/plan', id: 'plan-loading', data: 'loading' },
  { name: 'Plan · offline', route: '(tabs)/plan/index', url: '/plan', id: 'plan-error', data: 'offline' },
  { name: 'Plan · no plan yet', route: '(tabs)/plan/index', url: '/plan', id: 'plan-empty', data: 'empty', primary: 'accent' },
  // Send is the Coach's one primary (the accent pill), filled at rest; offline nothing can be sent, so no fill.
  { name: 'Coach · empty', route: '(tabs)/coach/index', url: '/coach', id: 'coach', coachOnly: true, primary: 'accent',
    coachApi: () => new FakeCoach({ messages: [] }) },
  { name: 'Coach · offline', route: '(tabs)/coach/index', url: '/coach', id: 'coach', coachOnly: true,
    coachApi: () => new FakeCoach({ messages: COACH_MESSAGES(), offlineThread: true }) },
  { name: 'Coach · streaming', route: '(tabs)/coach/index', url: '/coach', id: 'coach', coachOnly: true, primary: 'accent',
    coachApi: () => new FakeCoach({ messages: COACH_MESSAGES(), hold: true }),
    setup: async () => {
      await fireEvent.changeText(screen.getByTestId('composer'), 'How was my week?');
      await fireEvent.press(screen.getByTestId('coach-send'));
      await screen.findByTestId('streaming');
    } },
];

/** Plan's Week / Block: the segmented control's tabs (the same on both platforms). */
export async function selectPlanTab(t: 'Week' | 'Block') {
  await screen.findByTestId('plan-tabs');
  await fireEvent.press(screen.getByTestId(`plan-tab-${t}`));
}

/** The skipped Wednesday intervals, staged: what the staged screens show. */
export const stagedProposal = () => skipProposal(findSession(samplePlanVM(localToday(), true), SAMPLE_IDS.nextTempo)!);

/** Opens a case's screen and waits for its root, in this window when one is given. */
export async function openScreen(c: ScreenCase, scheme: 'dark' = 'dark', coach = true, window?: WindowSize) {
  // One app at a time: the last one is unmounted first (the testing library would only do it
  // after the test, leaving every earlier tree alive and re-rendering), and only then is the
  // window changed, so no earlier tree redraws for it.
  await cleanup();
  if (window) setWindow(window);
  dataMode.current = c.data ?? 'ok';
  setStrengthSceneForTests(c.scene ?? null);
  const map = app(scheme, coach, { api: c.coachApi?.(), day: c.day });
  await c.before?.();
  if (c.staged) {
    await renderRouter(map, { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    const p = stagedProposal();
    await act(async () => { watchQueue().stage(p); });
    await act(async () => { router.push(`${c.url}${encodeURIComponent(p.id)}`); });
  } else if (c.from) {
    await renderRouter(map, { initialUrl: c.from });
    await act(async () => { router.push(c.url); });
  } else {
    await renderRouter(map, { initialUrl: c.url });
  }
  if (c.tab) await selectPlanTab(c.tab);
  const root = await screen.findByTestId(c.id, {}, { timeout: 10000 });
  if (!c.setup) return root;
  await c.setup();
  return screen.findByTestId(c.up ?? c.id);
}

/** The phone's window: width, height and text size (fontScale 2 is 200%). */
export type WindowSize = { width?: number; height?: number; fontScale?: number };
export function setWindow({ width = 390, height = 844, fontScale = 1 }: WindowSize = {}) {
  const window = { width, height, scale: 3, fontScale };
  // Before a render (not inside act: a synchronous act here leaves the next render empty).
  Dimensions.set({ window, screen: window });
}
