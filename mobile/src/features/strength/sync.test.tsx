// The strength log on two devices of one runner: against a stand-in for the server that keeps its rules
// (tests/strength_log_test.py holds the real one to the same), then through the provider, connection lost and all.
import { describe, expect, it, jest } from '@jest/globals';
import { act, render } from '@testing-library/react-native';

import { Offline } from '../../api/client';
import { finish, startWorkout, tickSet, type Workout } from './model';
import { memoryStrengthStore, type StrengthStore } from './store';
import { StrengthProvider, useStrength, type SendLog, type StrengthState } from './StrengthProvider';
import { adopt, applyReply, markChanged, newSync, pendingCount, requestFor, SEND_MAX, type SyncReply, type SyncRequest, type SyncState } from './sync';

const T = Date.UTC(2027, 0, 22, 7, 0, 0);
function done(id: string, title = 'Runner strength A', at = T): Workout {
  const w = startWorkout({ title, sessionId: null, exercises: [{ name: 'Goblet squat', equipment: 'dumbbell', load: 'weight', measure: 'reps', perSide: false, sets: 1, amount: 10, kg: 20, rest: null, note: null }] },
    { now: at, date: '2027-01-22', defaultRest: 90 });
  return { ...finish(tickSet(w, w.exercises[0].id, w.exercises[0].sets[0].id, at + 1000), at + 60000, null), id };
}

function server(owner = 'me', page = 100) {
  const rows = new Map<string, { rev: number; at: number; workout: Workout | null }>();
  let rev = 0;
  const answer = (r: SyncRequest): SyncReply => {
    if (r.owner != null && r.owner !== owner) return { owner, other: true };
    const lost: string[] = [];
    for (const c of r.changes) {
      const kept = rows.get(c.id);
      if (kept && c.workout && (!kept.workout || kept.at >= c.at)) { lost.push(c.id); continue; }
      if (kept && !c.workout && !kept.workout) continue;
      rows.set(c.id, { rev: (rev += 1), at: c.at, workout: c.workout });
    }
    const after = [...rows].filter(([, x]) => x.rev > r.since).sort((a, b) => a[1].rev - b[1].rev);
    const shown = after.slice(0, page), all = [...shown, ...lost.filter((id) => !shown.some(([x]) => x === id)).map((id) => [id, rows.get(id)!] as const)];
    return { owner, rev: shown.length ? shown[shown.length - 1][1].rev : r.since, more: after.length > page, refused: [],
      workouts: all.flatMap(([id, x]) => (x.workout ? [{ id, at: x.at, workout: x.workout }] : [])), deleted: all.flatMap(([id, x]) => (x.workout ? [] : [id])) };
  };
  return { rows, answer };
}

/** A device without a screen: its workouts and its state, and one whole conversation. */
function device() {
  let state: SyncState = newSync(), saved: Workout[] = [];
  return {
    get saved() { return saved; }, get state() { return state; },
    put(w: Workout, now: number) { saved = [...saved.filter((x) => x.id !== w.id), w]; state = markChanged(state, w.id, now); },
    remove(id: string, now: number) { saved = saved.filter((x) => x.id !== id); state = markChanged(state, id, now); },
    talk(s: { answer: (r: SyncRequest) => SyncReply }, meanwhile?: () => void) {
      let calls = 0;
      for (let again = true; again; calls += 1) {
        if (calls > 20) throw new Error('never settles');
        const asked = requestFor(state, saved), reply = s.answer(asked);
        if (!calls) meanwhile?.();
        const a = applyReply(state, saved, asked, reply);
        const gone = new Set([...a.drop, ...a.put.map((w) => w.id)]);
        saved = [...saved.filter((w) => !gone.has(w.id)), ...a.put];
        state = a.state; again = a.again;
      }
      return calls;
    },
  };
}
const titles = (list: Workout[]) => list.map((w) => w.title).sort();

describe('the log between two devices', () => {
  it('brings a workout, a correction and a delete to the other one', () => {
    const s = server(), phone = device(), web = device();
    const w = done('a');
    phone.put(w, T); phone.talk(s); web.talk(s);
    expect(web.saved).toEqual([w]);
    web.put({ ...done('a'), title: 'Legs' }, T + 1000); web.talk(s); phone.talk(s);
    expect(titles(phone.saved)).toEqual(['Legs']);
    phone.remove('a', T + 2000); phone.talk(s); web.talk(s);
    expect(web.saved).toEqual([]);
    expect(pendingCount(phone.state) + pendingCount(web.state)).toBe(0);
  });

  it('keeps the later of two corrections on both, and a delete over either', () => {
    const s = server(), phone = device(), web = device();
    phone.put(done('a'), T); phone.talk(s); web.talk(s);
    phone.put({ ...done('a'), title: 'Phone' }, T + 1000);
    web.put({ ...done('a'), title: 'Web' }, T + 2000); web.talk(s); phone.talk(s); web.talk(s);
    expect([titles(phone.saved), titles(web.saved)]).toEqual([['Web'], ['Web']]);
    phone.put({ ...done('a'), title: 'Late' }, T + 9000);
    web.remove('a', T + 3000); web.talk(s); phone.talk(s);
    expect(phone.saved).toEqual([]);
  });

  it('gets a change through from a clock that runs behind', () => {
    const s = server(), phone = device(), web = device();
    phone.put(done('a'), T + 500000); phone.talk(s); web.talk(s);
    web.put({ ...done('a'), title: 'Behind' }, T); web.talk(s); phone.talk(s);
    expect(titles(phone.saved)).toEqual(['Behind']);
  });

  it('sends again what was changed while the last question was on its way', () => {
    const s = server(), phone = device();
    phone.put(done('a'), T);
    phone.talk(s, () => phone.put({ ...done('a'), title: 'Meanwhile' }, T + 10));
    expect(titles(phone.saved)).toEqual(['Meanwhile']);
    expect(s.rows.get('a')?.workout?.title).toBe('Meanwhile');
  });

  it('sends and reads a long log in parts', () => {
    const s = server('me', 30), phone = device(), web = device();
    for (let i = 0; i < SEND_MAX + 20; i += 1) phone.put(done(`w${i}`), T + i);
    phone.talk(s); web.talk(s);
    expect(web.saved).toHaveLength(SEND_MAX + 20);
  });

  it("lets go of another runner's workouts, and sends none of them", () => {
    const mine = server('me'), theirs = server('someone'), phone = device();
    phone.put(done('a'), T); phone.talk(mine);
    phone.put(done('b'), T + 1);
    phone.talk(theirs);
    expect(phone.saved).toEqual([]);
    expect(theirs.rows.size).toBe(0);
  });

  it("stops sending one that can't be kept, and still has it", () => {
    const phone = device();
    phone.put(done('a'), T);
    expect(phone.talk({ answer: () => ({ owner: 'me', rev: 0, more: false, workouts: [], deleted: [], refused: ['a'] }) })).toBe(1);
    expect(phone.saved).toHaveLength(1);
    expect(adopt(phone.state, phone.saved)).toBe(phone.state);
  });

  it('sends what was saved before there was a sync', () => {
    expect(requestFor(adopt(newSync(), [done('old')]), [done('old')]).changes.map((c) => c.id)).toEqual(['old']);
  });
});

async function open(store: StrengthStore, send: SendLog) {
  const seen: { now: StrengthState | null } = { now: null };
  function See() { seen.now = useStrength(); return null; }
  const view = await render(<StrengthProvider store={store} send={send} clock={() => T}><See /></StrengthProvider>);
  await act(async () => { await seen.now!.syncNow(); });
  return { s: () => seen.now!, view };
}

describe('the log through the app', () => {
  it('saves without a connection, says so, and sends it when there is one', async () => {
    jest.useFakeTimers();
    try {
      const account = server(), store = memoryStrengthStore();
      let up = false;
      const { s } = await open(store, async (r) => { if (!up) throw new Offline(); return account.answer(r); });
      let id = '';
      await act(async () => { s().startEmpty(); id = s().save(null)!; });
      expect([s().waiting(id), s().cutOff, s().saved.length]).toEqual([true, true, 1]);
      up = true;
      await act(async () => { await jest.advanceTimersByTimeAsync(61000); });
      expect([s().waiting(id), s().cutOff]).toEqual([false, false]);
      expect(account.rows.has(id)).toBe(true);
      // Written down as well: the next opening has nothing to send.
      expect(pendingCount((await store.load()).sync)).toBe(0);
    } finally { jest.useRealTimers(); }
  });

  it('shows and keeps what another device saved, and never sends the one in progress', async () => {
    const account = server(), store = memoryStrengthStore();
    account.answer({ since: 0, owner: null, changes: [{ id: 'web', at: T, workout: done('web', 'From the web') }] });
    const asked: SyncRequest[] = [];
    const { s } = await open(store, async (r) => { asked.push(r); return account.answer(r); });
    expect(titles(s().saved)).toEqual(['From the web']);
    await act(async () => { s().startEmpty(); await s().syncNow(); });
    expect(asked.flatMap((r) => r.changes)).toEqual([]);
    expect((await store.load()).saved.map((w) => w.id)).toEqual(['web']);
  });

  it("lets go of another runner's workout in progress", async () => {
    const store = memoryStrengthStore();
    let account = server('me');
    const { s } = await open(store, async (r) => account.answer(r));
    await act(async () => { s().startEmpty(); });
    expect((await store.load()).active).not.toBeNull();
    account = server('someone');
    await act(async () => { await s().syncNow(); });
    expect(s().active).toBeNull();
    expect((await store.load()).active).toBeNull();
  });

  it('ignores an answer that comes after signing out', async () => {
    const account = server();
    account.answer({ since: 0, owner: null, changes: [{ id: 'mine', at: T, workout: done('mine') }] });
    let let_go: () => void = () => {};
    let hold = false;
    const { s } = await open(memoryStrengthStore(), async (r) => { if (hold) await new Promise<void>((ok) => { let_go = ok; }); return account.answer(r); });
    hold = true;
    let going: Promise<void> = Promise.resolve();
    await act(async () => { going = s().syncNow(); await s().reset(); let_go(); await going; });
    expect(s().saved).toEqual([]);
  });
});
