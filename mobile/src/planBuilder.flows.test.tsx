// The plan builder over the real routes: from Plan to a plan on the calendar, with the start the runner picked.
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, cleanup, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { router, Slot } from 'expo-router';
import type { ComponentType } from 'react';

// You with no goal race, as the server sends it to an account the builder is on for.
let mockNoRace: { canBuild?: boolean } | null = null;
jest.mock('./features/connections/source', () => {
  const real = jest.requireActual('./features/connections/source') as typeof import('./features/connections/source');
  return { ...real, fetchConnections: async () => { const vm = await real.fetchConnections(); return mockNoRace ? { ...vm, goalRace: null, ...mockNoRace } : vm; } };
});

import { ApiError } from './api/errors';
import { DbContext } from './db/DbContext';
import { kv } from './db/kv';
import { migratedNodeDb } from './db/testing/nodeDb';
import type { Db } from './db/types';
import { DRAFT_KEY, type Draft, type Inputs, type PlanAnswer, type SendJob } from './features/planBuilder/model';
import { builderSource, sampleSource, type AskBody, type BuilderSource, type SendBody } from './features/planBuilder/source';
import { onGarmin } from './features/source';
import { setSampleDataForTests } from './data/sample';
import { ThemeProvider } from './theme/ThemeProvider';
import { app } from './testing/screens';

const real = builderSource.current;
let asked: AskBody[] = [];
let sends: SendBody[] = [];
let status: () => SendJob;
let db: Db;
const DONE: SendJob = { state: 'done', sent: 59, total: 59, weeks: 15, first: 'Week 1 starts Mon 25 Jan.', first_date: '2027-01-26' };

function serve(over: Partial<BuilderSource> = {}, plan: (p: PlanAnswer, b: AskBody) => PlanAnswer = (p) => p) {
  const source: BuilderSource = {
    inputs: sampleSource.inputs,
    plan: async (body) => { asked.push(body); return plan(await sampleSource.plan(body), body); },
    send: async (body) => { sends.push(body); return { state: 'sending', sent: 0, total: 59, weeks: 15 }; },
    status: async () => status(),
    ...over,
  };
  builderSource.current = () => source;
}
const open = async (url: string) => {
  const map = app();
  const Layout = map._layout as ComponentType;
  map._layout = () => <DbContext.Provider value={db}><Layout /></DbContext.Provider>;
  await renderRouter(map, { initialUrl: url });
};
/** A runner's own phone, not the sample's (which keeps nothing): the builder alone, over a real store. */
const openOwn = async (url: string) => {
  setSampleDataForTests(false);
  const all = app();
  const Layout = () => <DbContext.Provider value={db}><ThemeProvider><Slot /></ThemeProvider></DbContext.Provider>;
  await renderRouter({ _layout: Layout, ...Object.fromEntries(Object.entries(all).filter(([k]) => k.startsWith('build/'))) }, { initialUrl: url });
};
const press = async (id: string) => { await fireEvent.press(await screen.findByTestId(id)); };
/** The step on top: the ones under it stay mounted. */
const next = async (label = 'Continue') => {
  const all = await screen.findAllByTestId(`button-${label}`);
  await fireEvent.press(all[all.length - 1]);
};
const lastNow = (id: string) => { const all = screen.getAllByTestId(id); return all[all.length - 1]; };
const last = async (id: string) => { await screen.findAllByTestId(id); return lastNow(id); };
/** From step 1 to the preview, taking what each step suggests. */
async function through() {
  await screen.findByTestId('build-1');
  await next('Looks right');
  await screen.findByTestId('build-2');
  await next('Looks right');
  await screen.findByTestId('build-3');
  await next('Looks right');
  await screen.findByTestId('build-4');
  await screen.findByTestId('build-amount-build');
  await next();
  await screen.findByTestId('build-5');
  await next();
  await screen.findByTestId('build-6');
  await next();
  await screen.findByTestId('build-7');
}

beforeEach(async () => { asked = []; sends = []; status = () => DONE; db = await migratedNodeDb(); serve(); });
afterEach(async () => { await cleanup(); builderSource.current = real; setSampleDataForTests(null); });

describe('building a plan', () => {
  it('starts on the soonest Monday until the runner picks a later one, and that one is sent', async () => {
    await open('/build?from=plan');
    await screen.findByTestId('build-1');
    await next('Looks right');
    await screen.findByTestId('build-2');
    await next('Looks right');
    const { options } = (await sampleSource.plan({ answers: {} as never, preview: false, replace: false })).start!;
    expect((await last('build-start')).props.accessibilityLabel).toContain(`Starts ${options[0].said}. ${options[0].note}`);

    await press('build-start');
    expect((await screen.findByTestId(`build-start-${options[0].date}`)).props.accessibilityState).toMatchObject({ selected: true });
    await press(`build-start-${options[5].date}`);
    await waitFor(() => expect(lastNow('build-start').props.accessibilityLabel).toContain(`Starts ${options[5].said}`));
    await waitFor(() => expect(asked.some((b) => b.answers.start === options[5].date)).toBe(true));

    await next('Looks right');
    await screen.findByTestId('build-amount-build');
    await next();
    await screen.findByTestId('build-5');
    await next();
    await screen.findByTestId('build-6');
    await next();
    await screen.findByTestId('build-7');
    // Said again on the preview, with the plan that starts then.
    expect((await last('build-start')).props.accessibilityLabel).toContain(`Starts ${options[5].said}`);
    expect(screen.getByText(/^10 weeks · /)).toBeTruthy();

    // Nothing goes before "18 or over" is ticked.
    const send = () => screen.getByTestId('button-Put it on my Garmin');
    expect(send().props.accessibilityState).toMatchObject({ disabled: true });
    await press('build-adult');
    await fireEvent.press(send());
    await waitFor(() => expect(sends).toHaveLength(1));
    expect(sends[0]).toMatchObject({ retry: false, replace: false, from: 'plan', existing: null });
    expect(sends[0].answers.start).toBe(options[5].date);
    expect(await screen.findByTestId('build-done', {}, { timeout: 4000 })).toBeTruthy();
  });

  it('going back to the soonest Monday sends no start of its own', async () => {
    await open('/build');
    await through();
    const { options } = (await sampleSource.plan({ answers: {} as never, preview: false, replace: false })).start!;
    await fireEvent.press(await last('build-start'));
    await press(`build-start-${options[2].date}`);
    await waitFor(() => expect(lastNow('build-start').props.accessibilityLabel).toContain(options[2].said));
    await fireEvent.press(await last('build-start'));
    await press(`build-start-${options[0].date}`);
    await waitFor(() => expect(lastNow('build-start').props.accessibilityLabel).toContain(options[0].said));
    await press('build-adult');
    await waitFor(() => expect(screen.getByTestId('button-Put it on my Garmin').props.accessibilityState?.disabled).toBeFalsy());
    await press('button-Put it on my Garmin');
    await waitFor(() => expect(sends).toHaveLength(1));
    expect(sends[0].answers.start ?? null).toBeNull();
  });

  it('a server that can’t be told when to start shows no start', async () => {
    serve({}, (p) => ({ ...p, start: undefined }));
    await open('/build/3');
    await screen.findByTestId('build-days');
    await waitFor(() => expect(asked.length).toBeGreaterThan(0));
    expect(screen.queryByTestId('build-start')).toBeNull();
  });

  it('a race added by hand is in the next question', async () => {
    await open('/build/2');
    await next('Add a race');
    await fireEvent.changeText(await screen.findByTestId('build-race-name'), 'City 10K');
    await next('Add it');
    expect(await screen.findByTestId('build-race-problem')).toBeTruthy();   // no day yet
    await fireEvent.changeText(screen.getByTestId('build-race-date'), '4 Apr 2027');
    await next('Add it');
    expect(await screen.findByText('City 10K')).toBeTruthy();
    await waitFor(() => expect(JSON.stringify(asked[asked.length - 1])).toContain('2027-04-04'));
  });

  it('the same race isn’t added twice, and a race can be taken out and put back', async () => {
    await open('/build/2');
    const add = async (name: string) => {
      await next('Add a race');
      await fireEvent.changeText(await screen.findByTestId('build-race-name'), name);
      await fireEvent.changeText(screen.getByTestId('build-race-date'), '4 Apr 2027');
      await next('Add it');
    };
    await add('City 10K');
    expect(await screen.findByText('City 10K')).toBeTruthy();
    await add('city 10k');
    expect(await screen.findByText('city 10k is already in your races on that day.')).toBeTruthy();
    await act(async () => { router.back(); });
    await fireEvent.press(await screen.findByLabelText('Remove City 10K, 4 Apr'));
    expect(await screen.findByText('City 10K is out of this plan.')).toBeTruthy();
    expect(screen.queryByLabelText('Remove City 10K, 4 Apr')).toBeNull();
    await press('build-race-restore');
    expect(await screen.findByLabelText('Remove City 10K, 4 Apr')).toBeTruthy();
  });

  it('Start again throws the draft away', async () => {
    await openOwn('/build?from=plan');
    await screen.findByTestId('build-1');
    expect(screen.queryByTestId('build-start-again')).toBeNull();   // nothing to throw away yet
    await next('Looks right');
    await screen.findByTestId('build-2');
    await next('Looks right');
    await press('build-days-5');
    for (let k = 0; k < 10; k += 1) await act(async () => {});
    await cleanup();
    await openOwn('/build?from=plan');
    await press('build-start-again');
    await waitFor(() => expect(screen.queryByTestId('build-resume')).toBeNull());
    expect(screen.queryByTestId('build-start-again')).toBeNull();
    for (let k = 0; k < 10; k += 1) await act(async () => {});
    expect(await kv(db).get(DRAFT_KEY)).toBeNull();
    await next('Looks right');
    await screen.findByTestId('build-2');
    await next('Looks right');
    await screen.findByTestId('build-3');
    expect(screen.getByTestId('build-days-5').props.accessibilityState).toMatchObject({ selected: false });
  });

  it('something hurting stops at a physio, not a plan', async () => {
    await open('/build/5');
    await press('build-injury-hurts');
    await next();
    expect(await screen.findByTestId('build-hurt')).toBeTruthy();
    expect(sends).toHaveLength(0);
  });

  it('a reason on the preview opens its step, and one press goes back to the plan', async () => {
    await open('/build');
    await through();
    await press('build-why-2');   // days
    await waitFor(() => expect(screen.getByTestId('build-3')).toBeTruthy());
    expect(screen.queryByTestId('build-7')).toBeNull();
    await fireEvent.press(await last('build-back-to-plan'));
    expect(await screen.findByTestId('build-7')).toBeTruthy();
  });

  it('the answers are kept on the phone, and picked up where they were left', async () => {
    await openOwn('/build?from=plan');
    await screen.findByTestId('build-1');
    await next('Looks right');
    await screen.findByTestId('build-2');
    await next('Looks right');
    await screen.findByTestId('build-3');
    await press('build-days-5');
    for (let k = 0; k < 10; k += 1) await act(async () => {});   // the write to the phone's store
    expect((await kv(db).get<Draft>(DRAFT_KEY))?.answers).toMatchObject({ days: 5, reached: 3 });
    await cleanup();
    await openOwn('/build?from=plan');
    await press('build-resume');
    expect(await screen.findByTestId('build-3')).toBeTruthy();
    expect(screen.getByTestId('build-days-5').props.accessibilityState).toMatchObject({ selected: true });
    // On to the send: once it's done there is nothing left to pick up.
    await next('Looks right');
    await screen.findByTestId('build-amount-build');
    await next();
    await screen.findByTestId('build-5');
    await next();
    await screen.findByTestId('build-6');
    await next();
    await screen.findByTestId('build-7');
    await press('build-adult');
    await press(`button-Put it on ${onGarmin() ? 'my Garmin' : 'my calendar'}`);
    await screen.findByTestId('build-done', {}, { timeout: 4000 });
    for (let k = 0; k < 10; k += 1) await act(async () => {});
    expect(await kv(db).get(DRAFT_KEY)).toBeNull();
  });
});

describe('leaving', () => {
  it('Cancel goes back to the tab it was opened from', async () => {
    await open('/build?from=today');
    await press('build-cancel');
    expect(await screen.findByTestId('today')).toBeTruthy();
  });

  it('a plan that starts later opens Plan on its first week', async () => {
    status = () => ({ ...DONE, first_date: '2027-02-02' });
    await open('/build?from=plan');
    await through();
    await press('build-adult');
    await press('button-Put it on my Garmin');
    await fireEvent.press(await screen.findByTestId('button-See the first week', {}, { timeout: 4000 }));
    expect(await screen.findByTestId('week-title')).toBeTruthy();
    // The sample is in week 7 on its day, 22 Jan.
    expect(screen.getByTestId('week-title').props.children).toMatch(/^Week 9 of 20/);
  });
});

describe('in place of the plan running now', () => {
  it('says what goes, asks for the replacement and sends it as one', async () => {
    await open('/build?replace=1&from=change');
    await through();
    expect(screen.getByTestId('build-replaces')).toBeTruthy();
    await press('build-adult');
    expect(lastNow('build-does').props.children).toMatch(/^This replaces your upcoming plan workouts from .+ with an? \d+-week plan\.$/);
    await press('button-Replace my plan');
    await waitFor(() => expect(sends).toHaveLength(1));
    expect(sends[0]).toMatchObject({ replace: true, from: 'change' });
    expect(asked.every((b) => b.replace)).toBe(true);
  });

  it('the last step says what its button does, and both ends say who can skip this', async () => {
    await open('/build');
    await screen.findByTestId('build-1');
    expect(lastNow('build-assistant').props.children).toContain('You don’t need to finish this setup.');
    await through();
    expect(lastNow('build-does').props.children).toMatch(onGarmin() ? /^This adds an? \d+-week plan to your Garmin from \w{3} \d+ \w{3}\.$/ : /^This adds an? \d+-week plan to your .+ from /);
    expect(lastNow('build-assistant').props.children).toContain('You don’t need to finish this setup.');
  });

  it('Change this plan leads there', async () => {
    await open('/plan/life');
    await press('plan-rebuild');
    expect(await screen.findByTestId('build-1')).toBeTruthy();
  });
});

describe('runs from somewhere else on the plan’s days', () => {
  it('are asked about before anything is sent', async () => {
    serve({}, (p) => ({ ...p, elsewhere: { count: 3, first: 'Tue 26 Jan' } } as PlanAnswer));
    await open('/build');
    await through();
    await press('build-adult');
    expect(screen.getByTestId('button-Put it on my Garmin').props.accessibilityState).toMatchObject({ disabled: true });
    await press('build-existing-replace');
    await press('button-Put it on my Garmin');
    await waitFor(() => expect(sends).toHaveLength(1));
    expect(sends[0].existing).toBe('replace');
  });
});

describe('when it goes wrong', () => {
  it('a send Garmin turned away says so, and Try again sends the rest', async () => {
    status = () => ({ state: 'error', sent: 12, total: 59, weeks: 15 });
    await open('/build');
    await through();
    await press('build-adult');
    await press('button-Put it on my Garmin');
    expect(await screen.findByTestId('build-error', {}, { timeout: 4000 })).toBeTruthy();
    expect(screen.getByText(/after 12 of 59 sessions/)).toBeTruthy();
    status = () => DONE;
    await press('button-Try again');
    await waitFor(() => expect(sends).toHaveLength(2));
    expect(sends[1].retry).toBe(true);
    expect(await screen.findByTestId('build-done', {}, { timeout: 4000 })).toBeTruthy();
  });

  it('a send that was refused stays on the preview with the reason', async () => {
    serve({ send: async () => { throw new ApiError('That start has gone. Pick another.', 400, false); } });
    await open('/build');
    await through();
    await press('build-adult');
    await press('button-Put it on my Garmin');
    expect((await last('build-said')).props.children).toBe('That start has gone. Pick another.');
    expect(screen.queryByTestId('build-sending')).toBeNull();
  });

  it('no answer to the send is looked into before the runner is told to try again', async () => {
    status = () => ({ state: 'sending', sent: 3, total: 59, weeks: 15 });
    serve({ send: async () => { throw new Error('timed out'); } });
    await open('/build');
    await through();
    await press('build-adult');
    await press('button-Put it on my Garmin');
    expect(await screen.findByTestId('build-sending')).toBeTruthy();
  });

  it('a server without the builder hands over to the shorter steps', async () => {
    serve({ inputs: async (): Promise<Inputs> => { throw new ApiError('Not found', 404, false); } });
    await open('/build?from=plan');
    expect(await screen.findByTestId('ob-goal')).toBeTruthy();
  });

  it('numbers that can’t be read say so, and Try again reads them', async () => {
    const inputs = jest.fn(sampleSource.inputs).mockRejectedValueOnce(new ApiError('Garmin is busy.', 503, false));
    serve({ inputs });
    await open('/build');
    await act(async () => {});
    const again = await screen.findByText(/try again/i);
    await fireEvent.press(again);
    expect(await screen.findByTestId('build-1')).toBeTruthy();
  });
});

describe('from You, with no goal race', () => {
  afterEach(() => { mockNoRace = null; });
  it('Set one opens the builder where it is on, and the Coach’s box where it isn’t', async () => {
    mockNoRace = { canBuild: true };
    serve();
    await open('/you');
    await fireEvent.press(await screen.findByLabelText('No goal race, Set one'));
    await screen.findByTestId('build-1');
    expect(screen).toHavePathname('/build');
    await cleanup();
    mockNoRace = {};
    await open('/you');
    await fireEvent.press(await screen.findByLabelText('No goal race, Set one'));
    expect(await screen.findByDisplayValue('Help me set a goal race and build a plan to it.')).toBeTruthy();
  });
});
