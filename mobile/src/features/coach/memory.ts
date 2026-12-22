// What the coach knows, or Training preferences with the Coach off (build prompt, section 5.11; merged
// Dec 6): ONE list, kept by the server (GET /app/api/chat/memory, coach_memory.py), at most 12 lines of
// 140 characters, read by the Coach before every answer. Each line may say what it is about (its kind:
// goal, training days, injuries, preferences, travel, tone, a note), drawn as small headings; the coach's
// own saved lines have none. Nothing here is a number the app computes with: the lines change no number
// on any screen.
//
// Before the merge these items were kept only on the phone (SQLite memory_items) and never reached the
// server. moveToServer copies them up once (skipping duplicates, within the limits) and removes each one
// from the phone as the server keeps it; what doesn't fit stays on the phone, shown as "Not saved yet"
// with Forget, so the runner chooses. Safe to run on every launch: offline it stops and tries again next
// time, and a line the server already has is a duplicate, dropped from the phone.
import { localToday } from '../../data/today';
import type { Db } from '../../db/types';
import { addDays, shortDate } from '../../domain/format';
import type { KnownLine, LineRefusal } from './api';

export type MemoryKind = 'goal' | 'days' | 'injury' | 'preferences' | 'travel' | 'tone' | 'note';
/** An item still on the phone from before the merge. */
export type MemoryItem = { id: string; kind: MemoryKind; text: string; source: 'you' | 'chat'; createdAt: number; updatedAt: number };

// Goal and tone are no longer offered for a new line (Dec 22): the goal is the plan's, and how the coach answers is
// the same for everyone. A line kept under one still shows it.
const NOT_OFFERED: MemoryKind[] = ['goal', 'tone'];
export const MEMORY_KINDS: MemoryKind[] = ['goal', 'days', 'injury', 'preferences', 'travel', 'tone', 'note'];
/** The server's limits (coach_memory.py). */
export const MAX_LINES = 12;
export const MAX_CHARS = 140;

/** What each kind is called, with the Coach on and off. Tone is the Coach's alone: hidden (not lost) with it off. */
export function kindLabel(kind: MemoryKind, coach: boolean): string | null {
  switch (kind) {
    case 'goal': return 'Goal';
    case 'days': return 'Day limits';
    case 'injury': return coach ? 'Injuries you mentioned' : 'Niggles to plan around';
    case 'preferences': return 'Preferences';
    case 'travel': return 'Travel';
    case 'tone': return coach ? 'Tone' : null;
    case 'note': return coach ? 'Added by you' : 'Note';
  }
}

/** The kinds offered for a line. */
export const kindsFor = (coach: boolean) => MEMORY_KINDS.filter((k) => !NOT_OFFERED.includes(k) && kindLabel(k, coach) != null);

/** Starting points for an empty list: tapped, each opens the sheet with its words, to change and save. */
export const EXAMPLES: { kind: MemoryKind; text: string }[] = [
  { kind: 'days', text: 'I can’t run on Fridays' }, { kind: 'preferences', text: 'I prefer to run in the mornings' },
  { kind: 'travel', text: 'Away next week, treadmill only' }];

/** "Saved 8 Dec", on the phone's own calendar, with the year when it isn't this one. */
export function savedWords(seconds: number): string {
  const day = localToday(new Date(seconds * 1000));
  return `Saved ${shortDate(day)}${day.slice(0, 4) === localToday().slice(0, 4) ? '' : ` ${day.slice(0, 4)}`}`;
}

/** The heading over lines with no kind: those saved from a conversation, here or with an assistant. */
export const UNKINDED = 'From your conversations';

export type LineGroup = { key: string; label: string; lines: KnownLine[] };

/** The lines to show, under their kind's heading in kind order (oldest first within one), then those with no kind. */
export function groupLines(lines: KnownLine[], coach: boolean): LineGroup[] {
  const groups: LineGroup[] = [];
  for (const k of MEMORY_KINDS) {
    const label = kindLabel(k, coach);
    const these = lines.filter((l) => l.kind === k);
    if (label && these.length) groups.push({ key: k, label, lines: these });
  }
  const rest = lines.filter((l) => !l.kind || !MEMORY_KINDS.includes(l.kind));
  if (rest.length) groups.push({ key: 'none', label: UNKINDED, lines: rest });
  return groups;
}

/** How many lines show: tone's are hidden with the Coach off. */
export const shownCount = (lines: KnownLine[], coach: boolean) => groupLines(lines, coach).reduce((n, g) => n + g.lines.length, 0);

/** Why a phone item wasn't moved up: the list was full, or it's longer than a line may be. */
export type LeftReason = 'full' | 'too_long';
export type LeftItem = { item: MemoryItem; reason: LeftReason };

export const LEFT_HEADINGS: Record<LeftReason, string> = {
  full: `Not saved yet: over the ${MAX_LINES}-line limit`,
  too_long: `Not saved yet: longer than ${MAX_CHARS} characters`,
};

export interface MemoryStore {
  list(): Promise<MemoryItem[]>;
  put(item: MemoryItem): Promise<void>;
  remove(id: string): Promise<void>;
  clear(): Promise<void>;
}

export function memoryItemsStore(seed: MemoryItem[] = []): MemoryStore {
  let items = [...seed];
  return {
    list: async () => [...items],
    put: async (item) => { items = [...items.filter((i) => i.id !== item.id), item]; },
    remove: async (id) => { items = items.filter((i) => i.id !== id); },
    clear: async () => { items = []; },
  };
}

type Row = { id: string; kind: string; text: string; source: string; created_at: number; updated_at: number };

export function sqlMemoryStore(db: Db): MemoryStore {
  return {
    list: async () => (await db.all<Row>('SELECT * FROM memory_items ORDER BY created_at')).filter((r) => MEMORY_KINDS.includes(r.kind as MemoryKind))
      .map((r) => ({ id: r.id, kind: r.kind as MemoryKind, text: r.text, source: r.source === 'chat' ? 'chat' : 'you', createdAt: r.created_at, updatedAt: r.updated_at })),
    put: async (i) => db.run('INSERT INTO memory_items (id, kind, text, source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?) '
      + 'ON CONFLICT(id) DO UPDATE SET kind = excluded.kind, text = excluded.text, updated_at = excluded.updated_at',
    [i.id, i.kind, i.text, i.source, i.createdAt, i.updatedAt]),
    remove: async (id) => db.run('DELETE FROM memory_items WHERE id = ?', [id]),
    clear: async () => db.run('DELETE FROM memory_items'),
  };
}

/** A line as the server keeps it: on one line, trimmed (coach_memory.clean_line). */
export const oneLine = (text: string) => text.replace(/\s+/g, ' ').trim();

export type MoveResult = {
  /** Items the server now keeps (or already had). */
  moved: number;
  /** Items left on the phone, and why. */
  left: LeftItem[];
  /** The server couldn't be reached (or answered with trouble): the rest wait for the next launch. */
  stopped: boolean;
  /** The server's lines after the last answer, when one came. */
  lines: KnownLine[] | null;
};

type Add = (text: string, kind: MemoryKind, moved: true) => Promise<{ lines: KnownLine[] }>;
const refusal = (err: unknown): LineRefusal | null => {
  const code = (err as { code?: unknown } | null)?.code;
  return code === 'empty' || code === 'too_long' || code === 'duplicate' || code === 'full' || code === 'kind' ? code : null;
};

/**
 * The phone's older items, copied up to the server oldest first, each removed from the phone once the
 * server keeps it (or already has it). An item too long or over the limit stays; an empty one goes.
 * Offline or any other trouble stops the move, leaving the rest for the next launch.
 */
export async function moveToServer(local: MemoryStore, add: Add): Promise<MoveResult> {
  const items = await local.list().catch(() => [] as MemoryItem[]);
  const result: MoveResult = { moved: 0, left: [], stopped: false, lines: null };
  for (const item of [...items].sort((a, b) => a.createdAt - b.createdAt)) {
    const text = oneLine(item.text);
    if (!text) { await local.remove(item.id).catch(() => {}); continue; }
    if (text.length > MAX_CHARS) { result.left.push({ item, reason: 'too_long' }); continue; }
    try {
      result.lines = (await add(text, item.kind, true)).lines;
      result.moved += 1;
      await local.remove(item.id).catch(() => {});
    } catch (err) {
      const why = refusal(err);
      if (why === 'duplicate' || why === 'empty') { result.moved += why === 'duplicate' ? 1 : 0; await local.remove(item.id).catch(() => {}); }
      else if (why === 'full') result.left.push({ item, reason: 'full' });
      else if (why === 'too_long') result.left.push({ item, reason: 'too_long' });
      else if (why === 'kind') {
        // A kind this server doesn't know: kept as a plain line rather than lost.
        try { result.lines = (await add(text, 'note', true)).lines; result.moved += 1; await local.remove(item.id).catch(() => {}); }
        catch { result.stopped = true; break; }
      } else {
        // Every item not yet moved stays on the phone for the next launch, and isn't shown as left over.
        result.stopped = true;
        break;
      }
    }
  }
  return result;
}

/** The design's persona (build prompt, section 16), as the sample's server would keep it. */
export function personaKnown(): KnownLine[] {
  // Dated from the device's day. The goal, race and running days are the plan's (fake.ts, planKnows).
  const today = localToday();
  return [
    { id: 'persona-days', kind: 'days', text: 'No runs on Fridays' },
    { id: 'persona-injury', kind: 'injury', text: `Left achilles · ${shortDate(addDays(today, -15))}` },
    { id: 'persona-prefs', kind: 'preferences', text: 'Mornings · no treadmill intervals' },
    { id: 'persona-travel', kind: 'travel', text: 'Works away one week a month' },
    { id: 'persona-note', kind: 'note', text: 'Likes company on long runs' },
  ];
}
