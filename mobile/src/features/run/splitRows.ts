// The splits table's layout (owner's list, item 10), worked out from what the server sent and
// nothing else. Pure, so it is tested without drawing:
//  - one row a kilometre: Km, Pace, HR. A last part-kilometre keeps its pace in the Pace column
//    and says its distance in the Km cell ("0.7 km") with its time on a muted line under it;
//  - the recovery jogs and strides, which aren't kilometres, as muted lines under the table;
//  - for a session with reps, the kilometres grouped as the step table has them (Warm-up, Reps,
//    Cool-down): each step's distance is its own time over its own pace (both the server's), laid
//    end to end without the recoveries (the server's km splits leave the recovery laps out), and a
//    kilometre belongs to the step it mostly ran in. A rep kilometre says whether its rep was in
//    its target (the step table's word), never by colour alone.
import type { Row, RunDetail, Split } from './model';

export type SplitPhase = 'warmup' | 'reps' | 'cooldown';

export type SplitRow = {
  kind: 'split';
  key: string;
  /** The Km cell: "3", or "0.7 km" for the last part-kilometre. */
  km: string;
  /** A muted line under the Km cell: the part-kilometre's own time ("in 3:26"). */
  sub: string | null;
  pace: string;
  hr: number | null;
  phase: SplitPhase | null;
  /** A rep kilometre: in its rep's target (true), off it (false); null for anything else. */
  onTarget: boolean | null;
  spoken: string;
};

export type SplitGroup = { kind: 'group'; key: string; label: string };

export type SplitExtra = { key: string; text: string; spoken: string };

export type SplitTable = { items: (SplitRow | SplitGroup)[]; extras: SplitExtra[]; hasHr: boolean };

const secs = (t?: string): number | null => {
  if (!t) return null;
  const parts = t.split(':').map(Number);
  if (parts.some((p) => !Number.isFinite(p))) return null;
  return parts.reduce((a, p) => a * 60 + p, 0);
};

const PHASE_OF: Record<string, SplitPhase | undefined> = { warmup: 'warmup', interval: 'reps', cooldown: 'cooldown' };
const GROUP_WORDS: Record<SplitPhase, string> = { warmup: 'Warm-up', reps: 'Reps', cooldown: 'Cool-down' };

type Span = { from: number; to: number; phase: SplitPhase; row: Row };

/** The steps laid end to end in km of running (recoveries and strides left out, as the km splits leave them out). */
export function stepSpans(rows: Row[]): Span[] {
  const out: Span[] = [];
  let at = 0;
  for (const r of rows) {
    if (r.compact || r.kind === 'recovery' || r.kind === 'strides') continue;
    const t = secs(r.duration), p = secs(r.pace);
    if (!t || !p) continue;
    const km = t / p;
    const phase = PHASE_OF[r.kind];
    if (phase) out.push({ from: at, to: at + km, phase, row: r });
    at += km;
  }
  return out;
}

/** The step a stretch of the run mostly ran in, or null when none holds half of it. */
function stepOf(spans: Span[], from: number, to: number): Span | null {
  let best: Span | null = null, most = 0;
  for (const s of spans) {
    const overlap = Math.min(to, s.to) - Math.max(from, s.from);
    if (overlap > most) { most = overlap; best = s; }
  }
  return best && most >= (to - from) / 2 ? best : null;
}

export function splitTable(d: RunDetail, splits: Split[]): SplitTable {
  const hasHr = d.has_hr !== false;
  const unit = d.pace_unit ?? '/km';
  const word = unit === '/mi' ? 'mi' : 'km';
  const reps = (d.planned_and_run ?? []).filter((r) => r.kind === 'interval' && !r.compact && r.target);
  const spans = d.view === 'steps' && reps.length >= 2 ? stepSpans(d.planned_and_run ?? []) : [];
  const items: (SplitRow | SplitGroup)[] = [];
  const extras: SplitExtra[] = [];
  let at = 0;
  let last: SplitPhase | null | undefined;
  splits.forEach((s, i) => {
    const hr = hasHr && typeof s.hr === 'number' ? s.hr : null;
    const bpm = hr != null ? `, ${hr} bpm` : '';
    const strides = s.strides || s.km === 'Strides';
    if (s.rest || strides) {
      const label = s.rest ? 'Recovery jogs' : 'Strides';
      extras.push({ key: `x${i}`, text: [label, s.pace, hr != null ? `${hr} bpm` : null].filter(Boolean).join(' · '), spoken: `${label}, ${s.pace}${bpm}` });
      return;
    }
    const length = s.partial ? Number(s.km) : 1;
    const from = at, to = at + (Number.isFinite(length) ? length : 1);
    at = to;
    const step = spans.length ? stepOf(spans, from, to) : null;
    const phase = step?.phase ?? null;
    if (spans.length && phase !== last) {
      last = phase;
      if (phase) items.push({ kind: 'group', key: `g${i}`, label: phase === 'reps' ? `${GROUP_WORDS.reps} · ${reps.length} × ${reps[0].amount ?? ''}`.replace(/ × $/, '') : GROUP_WORDS[phase] });
    }
    const onTarget = phase === 'reps' && step ? !step.row.soft : null;
    const km = s.partial ? `${s.km} ${word}` : s.km;
    const sub = s.partial ? `in ${s.time}` : null;
    const where = step && phase === 'reps' ? `, ${step.row.label}, ${onTarget ? 'in target' : 'off target'}` : '';
    items.push({
      kind: 'split', key: `s${i}:${s.km}`, km, sub, pace: s.pace, hr, phase, onTarget,
      spoken: `${s.partial ? `Last ${s.km} ${word}, in ${s.time}` : `${word === 'km' ? 'Km' : 'Mile'} ${s.km}`}, ${s.pace} per ${word}${bpm}${where}`,
    });
  });
  return { items, extras, hasHr };
}
