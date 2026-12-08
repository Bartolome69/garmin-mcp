// Analytics (build prompt, section 11): privacy-respecting, named events only, and
// never a health value in a payload. Events go to a sink; tests swap it. In the app the
// sink is serverSink.ts, which sends app_opened, coach_opened and race_result_viewed (and nothing else) to
// Daash's own server, which sends them on to PostHog beside the connector's events.

export type EventName = 'share_session' | 'today_share_tapped' | 'app_opened' | 'coach_opened' | 'race_result_viewed';
// share_session: { source: 'today_card' | 'plan_row' | 'session', include_targets: boolean }. Where the share was started
// (Dec 7: `source`, in place of the old button names in `where`). Not "include_paces":
// the filter below drops any key with "pace" in it, which is the point of it.
// today_share_tapped: { source: 'today_card' }. The share icon on Today's next-run card was pressed: nothing else, so we can see whether anyone uses it.
// Fired when the system share sheet resolved without an error: a cancel resolves like a send, so it counts shares started.
// app_opened: { source: 'native' }. Once per cold start, and once per return to the foreground after 30 minutes or more away (appOpened.ts).
// coach_opened: { entry: 'today' | 'plan' | 'run' | 'tab' }. The Coach screen came into view, and where the runner came from.
// race_result_viewed: { beat_goal: boolean, has_goal: boolean }. Run Detail drew a race's result, once per view. Two yes/no answers: no name, time or pace.

/** What an event may carry: where it came from and what was chosen. Never a health value. */
export type EventProps = Record<string, string | number | boolean>;

type Sink = (event: EventName, props: EventProps) => void;
let sink: Sink = () => {};

export function setAnalyticsSink(next: Sink | null): void {
  sink = next ?? (() => {});
}

// Keys a payload may never carry: the readiness number, paces, heart rate and the like.
const HEALTH = /hrv|heart|bpm|sleep|readiness|pace|weight|vo2|load|score/i;

export function track(event: EventName, props: EventProps = {}): void {
  const safe = Object.fromEntries(Object.entries(props).filter(([k]) => !HEALTH.test(k)));
  try { sink(event, safe); } catch { /* analytics never breaks the app */ }
}
