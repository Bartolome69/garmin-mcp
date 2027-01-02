// Today's Coach messages (Dec 31), as the server counts them: `allowance` on GET chat and on a send it refused for being
// past them (402 pro_required). Absent for anyone who only has the day's cap, and from an older server: nothing is drawn.
// The app sells nothing: these words say what there is today and when it comes back, and never a price or where to buy more.

/** resets: when the free messages are back, where "tomorrow" would be wrong (their day is the UK's).
 *  free: these are the day's free messages, whose count always shows. Otherwise it shows only near the end of the day's. */
export type Allowance = { cap: number; used: number; left: number; free: boolean; resets?: string };

/** With this many left or fewer, a day that isn't the free one says so. */
const NEAR = 5;

export function allowanceOf(raw: unknown): Allowance | null {
  const a = (raw ?? {}) as Partial<Allowance>;
  return Number.isFinite(a.cap) && Number.isFinite(a.used) && Number.isFinite(a.left)
    ? { cap: Number(a.cap), used: Number(a.used), left: Number(a.left), free: !!a.free,
      ...(typeof a.resets === 'string' && a.resets ? { resets: a.resets } : {}) } : null;
}

/** One more message has gone. */
export const spent = (a: Allowance | null): Allowance | null =>
  a && { ...a, used: Math.min(a.cap, a.used + 1), left: Math.max(0, a.left - 1) };

/** The day's free messages are used: the card, and no count. */
export const isOut = (a: Allowance | null): a is Allowance => !!a && a.free && a.left <= 0;

/** The line over the composer, or null. */
export function leftWords(a: Allowance | null): string | null {
  if (!a || a.left <= 0) return null;
  if (!a.free) return a.left <= NEAR ? `${a.used} of ${a.cap} messages used today` : null;
  return `${a.left} of ${a.cap} free Coach message${a.cap === 1 ? '' : 's'} left today`;
}

export const outWords = (a: Allowance): string =>
  `You’ve used today’s ${a.cap} free Coach message${a.cap === 1 ? '' : 's'}. ${a.cap === 1 ? 'It resets' : 'They reset'} ${a.resets ?? 'tomorrow'}.`;
export const OUT_STAYS = 'Your chat stays here, and Daash in ChatGPT and Claude stays free.';
