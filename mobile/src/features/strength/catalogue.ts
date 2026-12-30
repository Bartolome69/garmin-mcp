// The search beyond the staples: Garmin's exercise list (catalogueNames.ts), read into exercises the first time it is
// searched. It is in the app, so it works in a gym with no signal.
import { CATALOGUE_NAMES } from './catalogueNames';
import { movementKey, type Movement, type PlannedExercise } from './model';
import { foldName, matchesWords, movementFor, queryWords, saysEquipment, STAPLES } from './staples';

export type Listed = Movement & { group: string };

const HOLD = /\b(planks?|holds?|stretch|pose|L sit|wall squat|static|isometric)\b/i;
/** A plank that moves is counted in reps. */
const MOVES = /\b(taps?|jacks?|rows?|press|push-ups?|raises?|reach|twists?|crunch|climbers?|kicks?|lifts?|pikes?|rotations?|roll|lunge|jumps?|tucks?|touch|drag|walk|crawl|knees?|dips?|curls?|squeeze|hop|swing|extension|slides?|thrusts?|to)\b/i;

let all: { m: Listed; have: string[]; said: string }[] | null = null;
function listed() {
  if (all) return all;
  // By name whatever its ending: Garmin has both "Squat" and "Squats" with a band.
  const same = (m: Movement) => `${foldName(m.name)}|${m.equipment ?? ''}`;
  const seen = new Set(STAPLES.map(same));
  // "Back squats" is the staple "Back squat", said again.
  const staples = new Set(STAPLES.map((s) => foldName(s.name)));
  all = [];
  for (const [group, body, weight] of CATALOGUE_NAMES) {
    for (const [names, bare] of [[body, true], [weight, false]] as const) for (const name of names.split('|')) {
      if (!name || staples.has(foldName(name))) continue;
      const timed = HOLD.test(name) && !MOVES.test(name.replace(HOLD, ''));
      const read = movementFor(name, { timed }), m: Listed = { ...read, group };
      if (!read.equipment && bare) { m.equipment = 'bodyweight'; m.load = 'body'; }
      if (!bare && read.equipment === 'bodyweight') { m.equipment = null; m.load = 'weight'; }
      const key = same(m);
      if (seen.has(key)) continue;
      seen.add(key);
      all.push({ m, have: foldName([m.name, m.equipment, group].filter(Boolean).join(' ')).split(' '), said: foldName(m.name) });
    }
  }
  return all;
}

export const catalogueSize = (): number => listed().length;

/** What the search shows at once; a longer answer says how many there are. */
export const CATALOGUE_SHOWN = 30;

/** The exercises for some typed words, those that begin with them first, then the shorter names. */
export function searchCatalogue(query: string, without: ReadonlySet<string> = new Set()): { found: Listed[]; total: number } {
  const words = queryWords(query);
  if (!words.length) return { found: [], total: 0 };
  const start = words.join(' ');
  const rank = (x: { have: string[]; said: string }) => (x.said.startsWith(start) ? 0 : words.every((w) => x.said.split(' ').some((h) => h.startsWith(w))) ? 1 : 2);
  const hits = listed().filter((x) => matchesWords(words, x.have) && !without.has(movementKey(x.m)))
    .map((x) => ({ x, r: rank(x) })).sort((a, b) => a.r - b.r || a.x.said.split(' ').length - b.x.said.split(' ').length || a.x.said.localeCompare(b.x.said));
  return { found: hits.slice(0, CATALOGUE_SHOWN).map((h) => h.x.m), total: hits.length };
}

/** Whether what was typed is one of these already, so it isn't offered as the runner's own too: by name, where it names no equipment. */
export function isAmong(typed: string, list: Movement[]): boolean {
  const own = movementFor(typed), name = foldName(own.name), any = !saysEquipment(typed);
  return list.some((m) => foldName(m.name) === name && (any || m.equipment === own.equipment));
}

const plain = (name: string): string => name.toLowerCase().replace(/-/g, ' ').trim();
/** Whether Garmin has an exercise of this name with the body alone and no weighted one: a pull up, not a squat. */
export function onlyBody(name: string): boolean {
  const said = foldName(name), named = listed().filter((x) => x.said === said && x.m.equipment !== 'band');
  return named.some((x) => plain(x.m.name) === plain(name)) && named.every((x) => x.m.load === 'body');
}

export const plannedListed = (m: Listed): PlannedExercise => {
  const { group: _group, ...rest } = m;
  return { ...rest, sets: 3, amount: m.measure === 'time' ? 30 : 10, kg: null, rest: null, note: null };
};
