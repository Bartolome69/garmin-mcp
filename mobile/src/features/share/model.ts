// The words and shapes of the shared session image (milestone 15), worked out from one
// planned session the app already holds. Pure: no React, no clock (today is passed in), no
// network. The image is drawn from this on the device (ShareCard.tsx); nothing about the
// session leaves the phone except what the runner sends from the system share sheet.
//
// The web app builds the same image from the same rules (garmin_mcp/app/app.js,
// shareModel), so the two say the same words: one grammar for the step lines, one date
// line, one cap of six lines. Every number here is read from the plan, never worked out
// (distance and time are the session's own; a pace is the step's own target).
import { addDays, dayDate } from '../../domain/format';
import type { PlanSession, StepRow, Target } from '../plan/model';
import type { SessionType, TodayVM, WeekDay } from '../today/model';
import { distanceWords, milesAmount, paceRange, type Units } from './units';

/** Which colour a line's left bar (and a bar segment) takes: the session's type, the easy colour, or the recovery grey. */
export type Role = 'work' | 'easy' | 'rec';
export type BarSeg = { role: Role; weight: number };
export type Line = { text: string; role: Role | 'more' };

export type ShareOptions = { today: string; units: Units; targets: boolean };

export type ShareCardModel = {
  /** "TOMORROW · TUE 1 DEC", "TODAY · MON 30 NOV" or "WED 2 DEC". */
  dateLine: string;
  title: string;
  chip: { type: SessionType; label: string };
  /** "11 km" / "6.8 mi"; null when the session has no distance (strength). */
  distance: string | null;
  /** "about 56 min", read from the session's own words; null when unknown. */
  time: string | null;
  /** Warm-up, work, recovery, cool-down as the shape bar; empty when there are fewer than two parts. */
  bar: BarSeg[];
  /** At most six lines; with more, the sixth says how many didn't fit. */
  lines: Line[];
  more: number;
  /** What a screen reader says for the card. */
  alt: string;
  /** Some step has a pace, heart-rate or power target, so "Include paces" means something. */
  hasTargets: boolean;
  /** Not a rest day, not a recorded run, not a day that has passed. */
  shareable: boolean;
};

export const MAX_LINES = 6;

const dayWords = (date: string): string => dayDate(date);

/** "Tomorrow · Tue 1 Dec" kinds of date line, in capitals. */
export function dateLineOf(date: string, today: string): string {
  const day = dayWords(date).toUpperCase();
  if (date === today) return `TODAY · ${day}`;
  if (date === addDays(today, 1)) return `TOMORROW · ${day}`;
  return day;
}

/** The same as a sentence for a screen reader: "Tomorrow, Tue 1 Dec". */
function dateSentence(date: string, today: string): string {
  if (date === today) return `Today, ${dayWords(date)}`;
  if (date === addDays(today, 1)) return `Tomorrow, ${dayWords(date)}`;
  return dayWords(date);
}

/** Today, this one, or a day to come; not a day that has passed. */
export const isUpcoming = (date: string, today: string): boolean => date >= today;

const PACE_TOKEN = /\s*[@·–-]?\s*\d{1,2}:\d{2}(?:\s*[–-]\s*\d{1,2}:\d{2})?\s*(?:\/(?:km|mi))?/g;
const HR_TOKEN = /\s*[@·–-]?\s*(?:HR\s*)?\d{2,3}(?:\s*[–-]\s*\d{2,3})?\s*bpm\b|\s*[@·–-]?\s*HR\s*\d{2,3}(?:\s*[–-]\s*\d{2,3})?/gi;
const POWER_TOKEN = /\s*[@·–-]?\s*\d{2,4}(?:\s*[–-]\s*\d{2,4})?\s*W\b/g;

/** A title for the image: "Race: " dropped, and with paces off any pace, heart-rate or power target taken out of it. */
export function titleOf(title: string, targets: boolean): string {
  let t = title.replace(/^Race:\s*/i, '');
  if (!targets) {
    t = t.replace(PACE_TOKEN, '').replace(HR_TOKEN, '').replace(POWER_TOKEN, '')
      .replace(/\s+(?:at|@)\s*$/i, '').replace(/\s*[@·–-]\s*$/, '');
  }
  return t.replace(/\s+/g, ' ').trim();
}

const AMOUNT = /(\d+(?:\.\d+)?)\s*(km|min|m|s)\b/;

/** "15 min", "1 km", "400 m", "20 s" out of a step's words; null when it has no amount ("until lap"). */
function amountIn(...texts: string[]): string | null {
  for (const t of texts) {
    const m = AMOUNT.exec(t);
    if (m) return `${m[1]} ${m[2]}`;
  }
  return null;
}

function targetWords(t: Target, units: Units): string | null {
  switch (t.kind) {
    case 'pace': return paceRange(t.range, units);
    case 'hr': return `${t.range[0]}–${t.range[1]} bpm`;
    case 'power': return `${t.range[0]}–${t.range[1]} W`;
    default: return null;
  }
}

const hasTarget = (r: StepRow): boolean => r.kind === 'work' && (r.target.kind === 'pace' || r.target.kind === 'hr' || r.target.kind === 'power');

const rowsOf = (session: PlanSession): StepRow[] =>
  (session.detail?.steps ?? []).flatMap((s) => (s.kind === 'repeat' ? s.steps : [s]));

/** Does any step carry a target that "Include paces" would show? (Strength has none: its steps are exercises.) */
export function hasTargetsIn(session: PlanSession): boolean {
  return session.type !== 'strength' && rowsOf(session).some(hasTarget);
}

type Draft = Line & { plain?: string };

function effortOf(type: SessionType): string {
  if (type === 'easy' || type === 'recovery') return ' easy';
  if (type === 'intervals') return ' hard';
  return '';
}

/** The step lines, in plain words (one grammar, shared with the web image). */
function linesOf(session: PlanSession, o: ShareOptions): Draft[] {
  const type = session.type;
  const steps = session.detail?.steps ?? [];
  const units = o.units;
  const amt = (a: string | null): string | null => (a && units === 'mi' ? milesAmount(a) : a);
  const effort = effortOf(type);
  const withTarget = (text: string, r: StepRow): string => {
    if (!o.targets) return text;
    const t = hasTarget(r) ? targetWords(r.target, units) : null;
    return t ? `${text} · ${t}` : text;
  };

  if (type === 'strength') {
    return steps.flatMap((s) => (s.kind === 'repeat' ? s.steps : [s])).map((r) => ({
      text: r.detail && r.detail !== r.name ? `${r.name} · ${r.detail}` : r.name, role: 'work' as const,
    }));
  }

  const jog = (r: StepRow): string => `${amt(amountIn(r.name, r.detail)) ?? ''} ${r.kind === 'rest' ? 'rest' : 'jog'}`.trim();
  const workText = (r: StepRow): { text: string; plain: string } => {
    const a = amt(amountIn(r.name, r.detail));
    const text = `${a ?? ''}${a ? effort : effort.trim()}`.trim();
    return { text, plain: a && !effort ? a : '' };
  };

  const out: Draft[] = [];
  for (const s of steps) {
    if (s.kind !== 'repeat') {
      const r = s;
      if (r.kind === 'warmup' || r.kind === 'cooldown') {
        const a = amt(amountIn(r.detail, r.name));
        out.push({ text: `${r.kind === 'warmup' ? 'Warm-up' : 'Cool-down'}${a ? ` ${a}` : ''} easy`, role: 'easy' });
      } else if (r.kind === 'recovery' || r.kind === 'rest') {
        out.push({ text: jog(r), role: 'rec' });
      } else {
        const w = workText(r);
        if (w.text) out.push({ text: withTarget(w.text, r), role: 'work', plain: o.targets && hasTarget(r) ? '' : w.plain });
      }
      continue;
    }
    const rows = s.steps;
    const work = rows.filter((r) => r.kind === 'work');
    const rec = rows.filter((r) => r.kind === 'recovery' || r.kind === 'rest');
    const times = `${s.times} ×`;
    if (rows.length === 1 && work.length === 1) {
      const w = workText(work[0]);
      out.push({ text: withTarget(`${times} ${w.text}`.trim(), work[0]), role: 'work' });
    } else if (rows.length === 2 && work.length === 1 && rec.length === 1) {
      const w = workText(work[0]);
      out.push({ text: withTarget(`${times} ${w.text}`.trim(), work[0]), role: 'work' });
      out.push({ text: `${jog(rec[0])} between`, role: 'rec' });
    } else if (rows.length >= 1) {
      const parts = rows.map((r) => {
        if (r.kind === 'recovery' || r.kind === 'rest') return jog(r);
        if (r.kind === 'warmup' || r.kind === 'cooldown') return `${r.kind === 'warmup' ? 'warm-up' : 'cool-down'} ${amt(amountIn(r.detail, r.name)) ?? ''}`.trim();
        return amt(amountIn(r.name, r.detail)) ?? '';
      }).filter(Boolean);
      out.push({ text: `${times} ${parts.join(', ')}`, role: 'work' });
    }
  }
  return out;
}

/** Warm-up and cool-down are the easy colour in a bar, a recovery the grey, everything else is the work. */
function barOf(session: PlanSession): BarSeg[] {
  const parts = session.detail?.structure ?? [];
  if (parts.length < 2) return [];
  return parts.map((p) => ({ role: p.part === 'work' ? 'work' : p.part === 'rec' ? 'rec' : 'easy', weight: p.weight }));
}

/** The "about 56 min" part of a session's own meta line ("Wed 2 Dec · 9.5 km · about 48 min"). */
export function timeOf(session: PlanSession): string | null {
  const part = session.detail?.meta.split(' · ').find((p) => p.trim().startsWith('about '));
  return part ? part.trim() : null;
}

export function shareCardOf(session: PlanSession, o: ShareOptions): ShareCardModel {
  const shareable = !session.done && session.type !== 'rest' && isUpcoming(session.date, o.today);
  const hasTargets = hasTargetsIn(session);
  const targets = o.targets && hasTargets;
  const opts = { ...o, targets };
  const distance = session.distanceKm != null && session.distanceKm > 0 ? distanceWords(session.distanceKm, o.units) : null;
  const time = timeOf(session);

  let drafts = linesOf(session, opts);
  // A single line that only repeats the facts (a plain long run, "17 km") adds nothing: no panel.
  if (drafts.length === 1 && drafts[0].plain && (drafts[0].plain === distance || `about ${drafts[0].plain}` === time)) drafts = [];
  const lines: Line[] = drafts.map((d) => ({ text: d.text, role: d.role }));
  let shown = lines;
  let more = 0;
  if (lines.length > MAX_LINES) {
    more = lines.length - (MAX_LINES - 1);
    shown = [...lines.slice(0, MAX_LINES - 1), { text: `+ ${more} more steps`, role: 'more' }];
  }

  const title = titleOf(session.title, targets);
  const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
  const alt = [dateSentence(session.date, o.today), title, session.typeLabel, distance, time && cap(time),
    ...shown.map((l) => l.text.replace(/ · /g, ', '))].filter(Boolean).join('. ') + '.';

  return {
    dateLine: dateLineOf(session.date, o.today), title, chip: { type: session.type, label: session.typeLabel },
    distance, time, bar: barOf(session), lines: shown, more, alt, hasTargets, shareable,
  };
}

/** Tomorrow's planned session from Today's week, for "Share tomorrow’s run": null when tomorrow is a rest day, done, or in next week (a Sunday). */
export function tomorrowOf(vm: TodayVM): WeekDay | null {
  const date = addDays(vm.date, 1);
  const day = vm.week.days.find((d) => d.date === date);
  return day && day.status === 'planned' && day.type !== 'rest' ? day : null;
}

/** "run" for a running session, "session" for strength and the rest: "Share tomorrow’s run". */
export function noun(type: SessionType): 'run' | 'session' {
  return type === 'strength' || type === 'other' || type === 'rest' ? 'session' : 'run';
}
