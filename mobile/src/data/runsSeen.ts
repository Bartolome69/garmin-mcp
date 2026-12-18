// "A run the other screen hasn't got yet" (Dec 17). Today and Plan are fetched apart, so a run
// that synced after Plan was last read showed on Today (after a pull, say) while Plan still had
// its session as planned, until Plan was pulled too. Each screen says which runs this week it
// has; a run one has and the other doesn't makes the other fetch again, fresh. Each run is told
// about once, so two screens that count runs differently (Plan's extras include rides) never
// keep fetching each other.
export type RunsScreen = 'today' | 'plan';
type Listener = () => void;

const held: Record<RunsScreen, { week: string; ids: Set<string> } | null> = { today: null, plan: null };
const told = new Set<string>();
const listeners: Record<RunsScreen, Set<Listener>> = { today: new Set(), plan: new Set() };

/** The screen that should fetch again when the other one has a run it hasn't. */
export function onNewRuns(screen: RunsScreen, fn: Listener): () => void {
  listeners[screen].add(fn);
  return () => { listeners[screen].delete(fn); };
}

/** What a screen's latest answer holds: this week's Monday and the run ids recorded in it. */
export function sawRuns(screen: RunsScreen, week: string, ids: readonly string[]): void {
  held[screen] = { week, ids: new Set(ids) };
  const other: RunsScreen = screen === 'today' ? 'plan' : 'today';
  const theirs = held[other];
  // Nothing to compare with yet, or another week (the day turned over): that screen fetches anyway.
  if (!theirs || theirs.week !== week) return;
  const news = ids.filter((id) => !theirs.ids.has(id) && !told.has(id));
  if (!news.length) return;
  news.forEach((id) => told.add(id));
  listeners[other].forEach((fn) => fn());
}

/** Tests only. */
export function resetRunsSeen(): void {
  held.today = null;
  held.plan = null;
  told.clear();
  listeners.today.clear();
  listeners.plan.clear();
}
