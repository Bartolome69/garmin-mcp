// Analytics (build prompt, section 11): privacy-respecting, named events only, and
// never a health value in a payload. Events go to a sink; tests swap it. In the app the
// sink is serverSink.ts, which sends app_opened, coach_opened, race_result_viewed, run_purpose_seen, Progress's three and the launch funnel (and nothing else) to
// Daash's own server, which sends them on to PostHog beside the connector's events.

export type EventName = 'share_session' | 'today_share_tapped' | 'app_opened' | 'coach_opened' | 'race_result_viewed' | 'run_purpose_seen' | 'progress_seen' | 'progress_section_viewed' | 'progress_range_changed' | 'you_row_tapped'
  | 'native_first_open' | 'native_signin_started' | 'native_signin_result' | 'native_onboarding_step'
  | 'native_screen_viewed' | 'native_watch_send' | 'native_coach_message_sent'
  | 'build_opened' | 'build_step' | 'build_action';
// share_session: { source: 'today_card' | 'plan_row' | 'session', include_targets: boolean }. Where the share was started
// (Dec 7: `source`, in place of the old button names in `where`). Not "include_paces":
// the filter below drops any key with "pace" in it, which is the point of it.
// today_share_tapped: { source: 'today_card' }. The share icon on Today's next-run card was pressed: nothing else, so we can see whether anyone uses it.
// Fired when the system share sheet resolved without an error: a cancel resolves like a send, so it counts shares started.
// app_opened: { source: 'native' }. Once per cold start, and once per return to the foreground after 30 minutes or more away (appOpened.ts).
// coach_opened: { entry: 'today' | 'plan' | 'run' | 'tab' }. The Coach screen came into view, and where the runner came from.
// race_result_viewed: { beat_goal: boolean, has_goal: boolean }. Run Detail drew a race's result, once per view. Two yes/no answers: no name, time or pace.
// you_row_tapped: { row }. A row on You was tapped (Dec 23): one word from YOU_ROWS (serverSink.ts), never what the row says.
// run_purpose_seen: { kind }. A planned run's screen opened, and which purpose it showed (the server's purposeLabel), or 'none'. Never its name.
// progress_seen: { action: 'shown', has_confidence, has_volume, … }. Progress was drawn, and a yes or no for each section (sectionsSeen in
// features/progress/model.ts); { action: 'fitness_tab', tab: 'easy' | 'quality' | 'long' }: a Fitness tab was opened. Nothing the sections say.
// progress_section_viewed: { section, locked }. One of Daash Pro's sections on Progress came into view, open or as its locked row.
// progress_range_changed: { range: '6m' | '12m' | 'all' }. The range picker on the long-range trends.
// The launch funnel (Dec 15, BAR-75), known words only:
// native_first_open: { platform: 'ios' | 'android' }. Once, on the first launch after install (install.ts).
// native_signin_started, native_signin_result: { result: 'ok' | 'cancel' | 'error' }. signIn()'s own answer (api/auth.ts).
// native_onboarding_step: { step: 'welcome' | 'goal' | 'questions' | 'paces' | 'result' | 'landed' }. Which screen, never an answer.
// native_screen_viewed: { screen: 'today' | 'plan' | 'progress' | 'coach' | 'you' | 'session' | 'run' | 'confidence' }. Once per screen per app session (screens.ts).
// native_watch_send: { result: 'ok' | 'failed', where: 'session' | 'plan' | 'today' }. A confirmed send's first outcome; nothing about the workout.
// native_coach_message_sent: no properties, never the message.
// The plan builder (Dec 26), the web app's own three events and words (garmin_mcp/app/app.js, buildDid), so both count together:
// build_opened: { from, step, resumed, replace, typed }. build_step: { step, from, replace }, and on the preview what was picked, in known words.
// build_action: { action, step } and one detail: why it was blocked, which step a reason opened, how many weeks later it starts.
// Never a race's name or day, a distance run or a time.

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
