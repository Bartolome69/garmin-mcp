// A planned sample session as Today and Plan draw it, from one row of the generated plan
// (its steps are daash.workout.v1, as the engine wrote them). Targets come from the shared
// pace engine for the runner's basis race, the way the server sends them.
import { dayDate, mmss } from '../../domain/format';
import { paces, type Zone } from '../../domain/paces';
import type { Basis, PlanSession, SessionDetail, StepItem, StepRow, Target } from '../plan/model';
import type { StructurePart, TodaySession, WatchState } from '../today/model';
import type { SampleRow } from './plan';

type V1Step = { type: string; duration_seconds?: number; distance_meters?: number; pace?: [string, string]; times?: number; steps?: V1Step[] };

const secs = (clock: string): number => { const [m, s] = clock.split(':').map(Number); return m * 60 + s; };

/** "1 h 45 min", "52 min". */
export function minutesWords(min: number): string {
  const m = Math.round(min);
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min` : `${m} min`;
}

export const kmWords = (km: number): string => `${+km.toFixed(1)} km`;

function sizeOf(s: V1Step): string {
  if (s.distance_meters != null) return s.distance_meters < 1000 ? `${s.distance_meters} m` : `${+(s.distance_meters / 1000).toFixed(1)} km`;
  const d = s.duration_seconds ?? 0;
  return d % 60 === 0 ? `${d / 60} min` : `${d} s`;
}

const DETAIL: Partial<Record<Zone, string>> = {
  easy: 'Easy, conversational', steady: 'Steady', marathon: 'Marathon pace', threshold: 'Threshold, steady', tempo: 'Tempo',
  '10k': 'Hard, controlled', '5k': 'Hard, controlled', vo2: 'Hard, controlled',
};

/** The zone whose range a written pace range is (within a second at each end), or null. */
function zoneOf(range: [number, number], z: Record<Zone, [number, number]>): Zone | null {
  const hit = (Object.keys(z) as Zone[]).find((k) => Math.abs(z[k][0] - range[0]) <= 1 && Math.abs(z[k][1] - range[1]) <= 1);
  return hit ?? null;
}

function rowOf(s: V1Step, row: SampleRow, z: Record<Zone, [number, number]>): StepRow {
  const easy: Target = { kind: 'pace', zone: 'easy', range: row.pace ?? z.easy };
  switch (s.type) {
    case 'warmup': return { kind: 'warmup', name: 'Warm-up', detail: `${sizeOf(s)} easy`, target: { kind: 'pace', zone: 'easy', range: z.easy } };
    case 'cooldown': return { kind: 'cooldown', name: 'Cool-down', detail: `${sizeOf(s)} easy`, target: { kind: 'pace', zone: 'easy', range: z.easy } };
    case 'recovery': return { kind: 'recovery', name: `${sizeOf(s)} jog`, detail: 'Recover', target: { kind: 'easy' } };
    case 'rest': return { kind: 'rest', name: sizeOf(s), detail: 'Rest', target: { kind: 'none' } };
    default: {
      if (s.pace) {
        const range: [number, number] = [secs(s.pace[0]), secs(s.pace[1])];
        const zone = zoneOf(range, z);
        return { kind: 'work', name: sizeOf(s), detail: zone ? DETAIL[zone] ?? 'Steady' : 'Steady', target: { kind: 'pace', zone, range } };
      }
      // No pace written: an easy run or long run goes by feel at the easy range; a stride is quick and relaxed.
      const run = row.type === 'easy' || row.type === 'long';
      const stride = (s.duration_seconds ?? 999) <= 30;
      return { kind: 'work', name: sizeOf(s), detail: stride ? 'Quick, relaxed' : 'Easy, conversational', target: stride || !run ? { kind: 'none' } : easy };
    }
  }
}

/** A workout's steps as the session detail draws them. */
export function stepItems(steps: V1Step[], row: SampleRow, z: Record<Zone, [number, number]>): StepItem[] {
  return steps.map((s) => (s.type === 'repeat'
    ? { kind: 'repeat' as const, times: s.times ?? 1, steps: (s.steps ?? []).map((x) => rowOf(x, row, z)) }
    : rowOf(s, row, z)));
}

/** The pace a session runs at, for its one-line meta: the row's own, or the first written pace in its steps. */
function paceWords(row: SampleRow): string | null {
  if (row.pace) return `${mmss(row.pace[0])}–${mmss(row.pace[1])} /km`;
  const find = (steps: V1Step[]): [string, string] | null => {
    for (const s of steps) {
      if (s.pace) return s.pace;
      const inner = s.steps ? find(s.steps) : null;
      if (inner) return inner;
    }
    return null;
  };
  const p = find(row.workout.steps as unknown as V1Step[]);
  return p ? `${p[0]}–${p[1]} /km` : null;
}

export type SampleSession = SampleRow & { date: string };

export const sessionId = (date: string, type: string): string => `${date}-${type}`;

/** "Fri 22 Jan · 10.7 km · about 55 min": a session detail's line. */
export function detailMeta(row: SampleSession): string {
  return `${dayDate(row.date)} · ${kmWords(row.km)} · about ${minutesWords(row.minutes)}`;
}

export function sampleDetail(row: SampleSession, basis: Basis): SessionDetail {
  const z = paces(basis.raceKm, basis.raceSeconds, { raceDate: basis.raceDate }).zones;
  return {
    meta: detailMeta(row),
    structure: row.structure,
    legend: row.legend,
    steps: stepItems(row.workout.steps as unknown as V1Step[], row, z),
    purpose: row.purpose ?? null,
    adjustable: row.type !== 'race',
    // The steps as Garmin has them, so Edit and the confirm sheet work in sample mode too.
    workout: row.type === 'race' ? null : row.received ?? null,
  };
}

/** A made-up schedule id for a sample day (the sample has no Garmin calendar): what Not feeling 100%'s routes take. */
export const sampleScheduleId = (day: string): number => Number(day.replace(/-/g, ''));

/** A planned session as the Plan tab draws it. */
export function planSession(row: SampleSession, basis: Basis, watch: { state: WatchState; at: string | null }, done = false, id = sessionId(row.date, row.type)): PlanSession {
  return {
    id, date: row.date, type: row.type, typeLabel: row.typeLabel, title: row.title, sub: row.sub, distanceKm: row.km,
    done, watch: done ? null : watch, detail: done ? null : sampleDetail(row, basis),
    // The Week row's typed targets (synthetic, from the sample's own row): about how long, and the pace range.
    minutes: row.minutes ?? null, paceText: paceWords(row)?.replace(' /km', '/km') ?? null,
  };
}

/** A planned session as Today's card draws it. */
export function todaySession(row: SampleSession, watch: { state: WatchState; at: string | null }): TodaySession {
  const pace = paceWords(row);
  return {
    id: sessionId(row.date, row.type), date: row.date, type: row.type, typeLabel: row.typeLabel, title: row.title,
    meta: ['Today', kmWords(row.km), `about ${minutesWords(row.minutes)}`, pace].filter(Boolean).join(' · '),
    structure: row.structure as StructurePart[], legend: row.legend, watch, km: row.km, minutes: row.minutes,
  };
}
