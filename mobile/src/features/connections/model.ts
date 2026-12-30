// Connections and source priority's view model (build prompt, section 5.12): what
// the server works out (garmin_mcp/domain/connections.py view()). The merges are
// re-made on the device by the de-dupe twin (domain/dedupe.ts) when the runner
// reorders sources or keeps a pair apart, so the screen answers at once; the server
// stores the change and re-merges with the same rule.
import { addDays, DAYS, dayDate, weekday } from '../../domain/format';
import { merge, type Activity, type Match } from '../../domain/dedupe';

export type Route = 'direct' | 'intervals' | 'health';
export type Provider = {
  key: string;
  name: string;                  // "Garmin", "COROS", "Apple Watch"
  route: Route;
  state: 'live' | 'reconnect';
  status: string;                // "Connected to Garmin · Forerunner 965 · synced 07:02"
  caps: { label: string; on: boolean }[];
  reads: string;                 // "Activities, sleep, HRV"
  reconnectUrl: string | null;
  /**
   * The watch and its last sync, as fields so the app
   * never parses `status`. syncedAt is the device's local time, "2026-12-02T07:02" (no offset).
   * Absent when the server couldn't read it: the You watch card shows the provider's name and `status`.
   */
  sync?: { device?: string | null; syncedAt?: string | null } | null;
};
/** Who is signed in (sent since Dec 26). since is "YYYY-MM". Absent: You's header is hidden. */
export type YouProfile = { name: string; since?: string | null };
/** A chat assistant linked through the Daash connector; the name is the server's. */
export type Assistant = { name: string; connected: boolean };
/**
 * Training settings as Garmin has them. zones are the five zones' lower
 * bounds in bpm; thresholdPace is seconds per km; thresholdUpdated an ISO date. Each absent
 * field reads "From Garmin" (or its row is hidden), never an invented number.
 */
export type TrainingSettings = {
  units?: 'km' | null; weekStarts?: string | null;
  zones?: number[] | null; thresholdPace?: number | null; thresholdUpdated?: string | null;
  /** Dec 19: where these come from when it isn't Garmin ("Intervals.icu"), and zones already in words
   * ("Z1 to 138, Z2 to 153, ... bpm": Intervals.icu keeps each zone's top, not its bottom). */
  source?: string | null; zonesText?: string | null;
};
/** The leading plan's goal race while it's ahead. target is the server's words ("Sub 3:30", "3:29:00"). */
export type GoalRace = { name: string; date: string; target?: string | null };
export type MergeRow = {
  id: string; kept: string; hidden: string; keptProvider: string; hiddenProvider: string;
  date: string; title: string; gapSeconds: number; distancePct: number;
};
export type ConnectionsVM = {
  providers: Provider[];
  priority: string[];
  activities: Activity[];
  keptApart: [string, string][];
  merges: MergeRow[];
  coming: string[];
  match: Match;
  profile?: YouProfile | null;
  assistants?: Assistant[] | null;
  training?: TrainingSettings | null;
  /** null: no goal race. Absent (an older server, or the plan couldn't be read): You has no Goal race row. */
  goalRace?: GoalRace | null;
  /** The plan builder is on for this account: with no goal race, Set one opens it. */
  canBuild?: boolean;
};

/** The phone's health store has the phone's name for it. */
export function routeName(route: Route, os: string): string {
  if (route === 'intervals') return 'Intervals.icu';
  if (route === 'health') return os === 'ios' ? 'Apple Health' : 'Health Connect';
  return '';
}

export function badgeWords(p: Provider, os: string): string {
  return p.route === 'direct' ? 'Live' : `Via ${routeName(p.route, os)}`;
}

/** How a source reads in the priority list and the merges: "Garmin", "Apple Health", "COROS via Intervals.icu". */
export function sourceName(p: Pick<Provider, 'name' | 'route'>, os: string): string {
  if (p.route === 'health') return routeName('health', os);
  if (p.route === 'intervals') return `${p.name} via Intervals.icu`;
  return p.name;
}

const round1 = (x: number) => Math.round(x * 10) / 10;

/** The merges as rows, newest first: the twin of connections.py merges_json. */
export function mergeRows(vm: Pick<ConnectionsVM, 'activities' | 'match'>, priority: string[], keptApart: [string, string][]): MergeRow[] {
  const byId = new Map(vm.activities.map((a) => [a.id, a]));
  return merge(vm.activities, priority, keptApart, vm.match).merges.map(({ kept, hidden }) => {
    const k = byId.get(kept)!, h = byId.get(hidden)!;
    const date = k.start.slice(0, 10);
    return {
      id: `${kept}|${hidden}`, kept, hidden, keptProvider: k.provider, hiddenProvider: h.provider, date,
      title: `${DAYS[weekday(date)]} ${Number(date.slice(8, 10))} · ${(k.distanceM / 1000).toFixed(1)} km`,
      gapSeconds: Math.round(Math.abs(Date.parse(k.start) - Date.parse(h.start)) / 1000),
      distancePct: round1((Math.abs(k.distanceM - h.distanceM) / Math.max(k.distanceM, h.distanceM)) * 100),
    };
  }).sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
}

/** The view with the runner's own order and kept-apart pairs applied. */
export function withChanges(vm: ConnectionsVM, priority: string[] | null, keptApart: [string, string][] | null): ConnectionsVM {
  const order = priority ? [...priority.filter((k) => vm.priority.includes(k)), ...vm.priority.filter((k) => !priority.includes(k))] : vm.priority;
  const apart = keptApart ?? vm.keptApart;
  if (!priority && !keptApart) return vm;
  return { ...vm, priority: order, keptApart: apart, merges: mergeRows(vm, order, apart) };
}

/** "Also came from Apple Health. Started 12 s apart, distances 0.3% apart. Hidden, not deleted." */
export function mergeWords(m: MergeRow, vm: ConnectionsVM, os: string): string {
  const p = vm.providers.find((x) => x.key === m.hiddenProvider);
  const from = p ? sourceName(p, os) : m.hiddenProvider;
  return `Also came from ${from}. Started ${m.gapSeconds} s apart, distances ${m.distancePct}% apart. Hidden, not deleted.`;
}

/** The Source priority row: "Garmin first · 2 duplicate runs merged". */
export function prioritySummary(vm: ConnectionsVM, os: string): string {
  if (!vm.providers.length) return 'Nothing connected yet';
  const first = vm.providers.find((p) => p.key === vm.priority[0]);
  const n = vm.merges.length;
  return `${first ? sourceName(first, os) : 'No source'} first · ${n ? `${n} duplicate run${n === 1 ? '' : 's'} merged` : 'no duplicates this month'}`;
}

/**
 * The providers that need a new sign-in, in the runner's own order: only ones the runner
 * has connected (their sources, `priority`). A provider the server lists but the runner
 * never linked gets its card on Connections and no banner or Reconnect button anywhere
 * (milestone 14). The first is the one a screen's primary action is for.
 */
export function needsReconnect(vm: Pick<ConnectionsVM, 'providers' | 'priority'> | null): Provider[] {
  if (!vm) return [];
  const at = (p: Provider) => vm.priority.indexOf(p.key);
  return vm.providers.filter((p) => p.state === 'reconnect' && at(p) >= 0).sort((a, b) => at(a) - at(b));
}

/** The You tab's row: "Connected to Garmin". */
export function youSummary(vm: ConnectionsVM): string {
  const live = vm.providers.filter((p) => p.state === 'live' && p.route === 'direct');
  return live.length ? `Connected to ${live.map((p) => p.name).join(', ')}` : 'Nothing connected yet';
}

export function mergeTitle(id: string, vm: ConnectionsVM): string {
  const [kept] = id.split('|');
  const a = vm.activities.find((x) => x.id === kept);
  if (!a) return id;
  const date = a.start.slice(0, 10);
  return `${DAYS[weekday(date)]} ${Number(date.slice(8, 10))} · ${(a.distanceM / 1000).toFixed(1)} km`;
}

// -- You (the restyle, N09) -------------------------------------------------------------------

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "On Daash since Sep" (this year) or "On Daash since Sep 2025"; null when unknown. */
export function sinceWords(since: string | null | undefined, today: string): string | null {
  const m = /^(\d{4})-(\d{2})/.exec(since ?? '');
  if (!m) return null;
  const month = MONTHS[Number(m[2]) - 1];
  if (!month) return null;
  return `On Daash since ${month}${m[1] === today.slice(0, 4) ? '' : ` ${m[1]}`}`;
}

/** What asking to change (or set) the goal race puts in the Coach's box: the web app's words. */
export const goalQuestion = (goal: GoalRace | null): string =>
  (goal ? 'I\'d like to change my goal race.' : 'Help me set a goal race and build a plan to it.');

/** The avatar's letter: the name's first letter, upper case. */
export function initial(name: string): string {
  return (name.trim()[0] ?? '').toUpperCase();
}

/** The watch You shows: the first of the runner's own sources (their order), else the first listed. */
export function watchProvider(vm: Pick<ConnectionsVM, 'providers' | 'priority'> | null): Provider | null {
  if (!vm || !vm.providers.length) return null;
  return vm.providers.find((p) => p.key === vm.priority[0]) ?? vm.providers[0];
}

/** "Synced 07:02 today", "Synced 22:10 yesterday", "Synced Tue 1 Dec"; null without a time. Strings only: no timezone shift. */
export function syncedWords(syncedAt: string | null | undefined, today: string): string | null {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(syncedAt ?? '');
  if (!m) return null;
  const [, day, time] = m;
  if (day === today) return `Synced ${time} today`;
  if (day === addDays(today, -1)) return `Synced ${time} yesterday`;
  return `Synced ${dayDate(day)}`;
}

/** "Z1 98, Z2 128, Z3 145, Z4 160, Z5 172 bpm"; null unless all five are there. */
export function zonesWords(zones: number[] | null | undefined): string | null {
  if (!zones || zones.length !== 5 || zones.some((z) => !Number.isFinite(z))) return null;
  return `${zones.map((z, i) => `Z${i + 1} ${Math.round(z)}`).join(', ')} bpm`;
}

/** 252 -> "4:12 /km". */
export function paceWords(secondsPerKm: number | null | undefined): string | null {
  if (secondsPerKm == null || !Number.isFinite(secondsPerKm) || secondsPerKm <= 0) return null;
  const s = Math.round(secondsPerKm);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} /km`;
}
