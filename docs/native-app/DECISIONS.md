# Native app: decisions

What was settled before and during the build, against the build prompt
(`daash-native-build-prompt.md`, 27 Nov 2026). Where the prompt and the repo
disagreed, this says which way it went and why. Newest last.

## Section 0

| Question | Decision | Why |
| --- | --- | --- |
| Stack | Expo SDK 58, TypeScript, expo-router, native tabs; native extensions for widgets and live notifications | The prompt's default, and the repo already had the scaffold (#23) |
| Backend | The existing Daash server and its `/app/api/*`, same sign-in; no second backend | The prompt says reuse it; it exists |
| Garmin access | **Password-access accounts, for now.** Garmin has locked Daash out of the official API, so the app works with accounts on Daash's existing Garmin sign-in (the private API the server already uses) | Bart, 27 Nov. Overrides the prompt's "official only" until access returns |
| Coach model | Server-side only, built on the chat pilot (#22) | The prompt; #22 already does it |

How the password route is handled, so it can be swapped for the official API
later without touching the app:

- The app never sees a Garmin password. Sign-in opens Daash's own Garmin page
  (`/authorize` → `/connect`, MFA included) in the system browser
  (`ASWebAuthenticationSession` / Custom Tabs); the app only receives Daash's
  OAuth tokens.
- Every Garmin read and every watch write stays on the server, behind the
  existing tool functions. The app's watch-operation queue calls Daash, never
  Garmin.
- TODO(official-api): when Garmin restores access, switch sign-in to
  `/official/*` and reads to Garmin's push data on the server; no app release
  needed. App Review notes must explain the current Garmin sign-in honestly.

## Defaults taken where the question wasn't answered

| Question | Default | Change it by |
| --- | --- | --- |
| Where the deterministic engines live | **The server is the one source** (Python, unit-tested), read by the app, the PWA and the Coach, so numbers match everywhere and Coach ON/OFF parity holds by construction. The app's `domain/` keeps what must run on the device: the text-to-workout parser (works before sign-up and offline), the instant back-to-back warning while dragging, and default paces for try-before-signup. The server re-checks before any write | Telling me to put all engines in the app |
| "On your watch · 20:14" | Shown only when Garmin reports the watch synced after the change; the time is that sync. Until then: "Changed · arrives at next sync" | — |
| The new readiness rule | Runs on the server behind a flag; when on, the PWA's readiness card uses it too | — |

## Conflicts between the prompt and the repo

- **Tokens.** All 23 approved values already existed in `app.css`, except
  `on-brand`, added as `--on-brand: #FFFFFF` (the PWA had it as a literal).
  `scripts/build_tokens.py` emits only the approved names;
  `tests/tokens_test.py` holds the prompt's table and fails on any drift.
- **Scrim.** `app.css` has black at 55% in dark; the prompt says bg at 70%.
  The app follows the prompt (derived in `theme/derived.ts`).
- **Fonts.** The PWA uses Geist; the app uses the system font for UI, Geist
  Mono for kickers and step targets, and Source Serif 4 for Coach prose, as
  the prompt says.
- **Widgets** are Plus (the prompt), not the free widget #23's plan suggested.
- **Providers.** Only Garmin exists on the server. Intervals.icu, Apple Health
  and Health Connect show as "Coming soon · Tell me when" until built.
- **Coach.** The prompt wants 10 free messages a day and no "New chat"; #22
  has a 500 cap and a New chat button. #22 changes to match in milestone 11.

## Milestone 1 (foundation), 27 Nov

- Tokens: `src/theme/tokens.ts` (generated, approved set only),
  `derived.ts` (zones, scrim, badge tints computed from tokens),
  `ThemeProvider` (follows the system, override kept on the device).
- Type: system font, Geist Mono, Source Serif 4; iOS text styles and the
  Material 3 scale; tabular numbers; text scales to 200%.
- Icons: `ui/Icon.tsx`, SF Symbols / Material Symbols by one name, at 17/22/25
  pt (iOS) and 24 dp (Android); filled symbol for the selected tab.
- Navigation: expo-router native tabs, Today · Plan · (Coach) · Crew · You;
  Coach hidden and unreachable without `coach_enabled`. Each tab is a stack
  with large titles on iOS.
- Local DB: every section 7 entity, migrations, expo-sqlite adapter;
  `watch_operations` only accepts add/replace/remove and the six send states.
- Flags: server-driven with a device cache; defaults coach off, limit 10,
  readiness and merge thresholds from the prompt (TODO: sports-science sign-off).
- Checks: `npm run check` (tokens in step, colour lint, typecheck, 54 tests run
  as iOS and as Android) and an offline Metro bundle for both platforms, all in
  `.github/workflows/mobile.yml`.

## Milestone 2 (domain engines), 27 Nov

Where they live, as decided above: the server's `garmin_mcp/domain/` is the one
source; the app's `mobile/src/domain/` holds only what runs on the device.

| Engine | Server (Python) | App (TypeScript) |
| --- | --- | --- |
| Readiness | `readiness.py` | reads the server's answer |
| Load and band, forward projection | `load.py` | reads |
| Life happened rules → day operations | `adjust.py` | reads |
| Back-to-back | `backtoback.py` | `backToBack.ts` (instant drag warning) |
| Pace targets, Easier / Harder | `paces.py` | `paces.ts` (try-before-signup) |
| Prediction and 12-week trend | `predict.py` | reads |
| De-duplication and source priority | `dedupe.py` | reads |
| Post-run takeaways | `takeaways.py` | reads |
| Text-to-workout parser | — | `parser.ts` (before sign-up, offline) |

- The twins are held to the server's answers by `garmin_mcp/domain/fixtures/`
  (106 back-to-back and 35 pace cases, written by `scripts/domain_fixtures.py`;
  CI fails if either side drifts). Both round halves up, as JavaScript does.
- Nothing is wired to a route yet: no server or PWA behaviour changes. The
  screens' milestones expose them through the API.
- Thresholds are in `garmin_mcp/domain/config.py`, overridable by
  `DAASH_DOMAIN_CONFIG` (JSON), with the same defaults as the app's flags.
- Choices made where the prompt left room (all TODO for the sports-science
  sign-off): "none low" is Push even when the load ratio is under 0.8; the
  intensity factors (easy 1.0 … race 1.8); the Life happened volumes; a
  recovery after repeats attaches to them only if it's 5 min / 800 m or less;
  the parser adds a 10 min warm-up and cool-down to any session with quality.
- `backtoback.py` follows the prompt (a long run is hard only over 25 km);
  the PWA's existing `plan_checks.py` treats every long run as hard. Left as
  is until the screens decide which the plan views use.

## Milestone 3 (Today), 27 Nov

- **Fixtures until the server exists.** Today reads `GET /app/api/v1/today`,
  which isn't built yet, and there's no sign-in until M9. Development builds
  (and the layout check's web build, `EXPO_PUBLIC_DAASH_FIXTURE=1`) fall back
  to the persona in `features/today/fixture.ts`; a store build shows the error
  state with Try again. The server endpoint is a separate backend PR.
- **Offline first.** Every screen-shaped response is cached in SQLite (`kv`)
  and shown at once on launch, then refreshed. A failed refresh keeps the
  cached data. Past 30 minutes the header says "Updated 2h ago" (iOS) or shows
  a stale chip in the app bar (Android).
- **Conflict, prompt wins: "On your watch" is text2, not success.** The Pass 3
  board draws it green; the prompt says the watch line is quiet unless it
  needs action (amber when changed, brand text when failed).
- **Conflict, prompt wins: no explanation line with Coach off.** The 200% (XL)
  board shows a one-line explanation under the readiness signals even with
  Coach off. The prompt says that with `coach_enabled` off nothing reads like
  a Coach, so Coach off shows the signals and their notes only. With Coach on,
  the line is the Coach's, clamped to 2 lines at 200%, with "Ask why".
- **Brand fill.** (Superseded: every primary is now the accent, see "Accent for every primary
  action" at the end.) "Make it easier" (or whatever the recommended action is) is
  the screen's one brand fill. It loses the fill whenever Today isn't focused,
  so the readiness and options sheets sit over a screen with none.
- **"Next" is a placeholder.** Choosing "Make it easier", "Swap a day" or
  "Rest and recover" opens `/today/next`, which says the step arrives with the
  diff and confirm sheet (M5) or the plan (M4). Nothing is written yet.
- **Above the fold, checked on a web build.** No simulators here, so
  `mobile/scripts/layout-check.js` measures a `react-native-web` export at
  390×844: the session card ends 428 pt and This week 599 pt below the top of
  the header, against 702 pt of room above the iPhone tab bar and home
  indicator. On web the native tabs render as a top bar over the title; on
  iOS and Android they're the system bar at the bottom. The check runs locally
  (it needs Chromium), not in CI.

## Milestone 4 (Plan), 27 Nov

- **Fixtures until the server exists.** Plan reads `GET /app/api/v1/plan` (a
  window of weeks around this one, the block and the trends, each planned
  session with its steps so the detail opens offline). It isn't built yet;
  development builds and the layout check's web build show the persona, as
  Today does. Cached in SQLite and drawn at once; pull to refresh; "Updated 2h
  ago" when stale.
- **Pace numbers come from the engine, not the board.** The boards' sample
  targets (4:22–4:30, 3:55–4:05, 5:30–5:50) aren't what the pace engine gives
  for the persona's 10K of 43:30. The fixtures use the engine's answers
  (threshold 4:23–4:28, VO2 4:03–4:10, easy 5:27–6:10), and Today's fixture
  now matches, so the two screens agree.
- **Block has no Pass 1 or Pass 3 board.** Built from the canvas's first-page
  Block board with the neutral phase bar from section 5.13 (steps of the text
  colour's opacity, labelled, never session colours; this week stands
  taller). The persona has 21 weeks (Today's "Week 4 of 21"), not the board's
  25. The board's "Pfitzinger-style" label is left out: a named method reads
  as an endorsement.
- **Conflict, prompt and privacy: the Plus preview is faded, not blurred.**
  The prompt asks for a blurred preview of the prediction trend. A blur over
  the person's own numbers would still send them to a Free account, and
  React Native has no blur without another native module. Free gets a faded
  chart drawn from placeholder data, with no figures, under "See Plus". The
  server leaves the trend out for Free.
- **Moving a session.** Hold and drag, or the "a day earlier / later"
  accessibility actions, or Move on the session detail (a sheet of the
  week's days). All three run the same check on the device (the shared
  back-to-back engine): a clash warns first with "Move anyway" and "Keep it
  on <day>"; a pass becomes a proposal drawn as "Waiting for your confirm",
  with Undo and "Review and send". Nothing is written. The confirm sheet and
  the watch queue are milestone 5; "Review and send" leads to a placeholder.
  Runs already done, rest days and moves into the past stay put, with words.
- **The drag uses React Native's PanResponder, not the gesture handler.** A
  long press lifts the row; the pan responder takes the moves that follow.
  The gesture handler needs Reanimated, whose Jest mock doesn't load with
  this SDK, and the drag needs no worklets. The test drives the real
  PanResponder (long press, grant, moves with touch history, release) and
  caught a bug a phone would have shown: the press ending as the pan took
  the touch put the row back down mid-drag.
- **Brand fill.** (Superseded for New workout: see "The plan model (app)"
  below, where it is the orange accent on both platforms.) iOS Plan had none
  ("Life happened" and "New workout" were outlines, as the board). Android's
  extended FAB was the one, and lost it behind a sheet. "Keep it on Fri", "Send to watch" and "Review and send" use
  a new text-colour fill (Button kind "emphasis"), as the boards do, not
  brand.
- **Status icons.** Done is the filled tick in success; On your watch is the
  outline watch in text2 (prompt, over the board's success); a session not
  yet sent shows no icon, and its row reads "Not on your watch".
- **Session detail.** The board's Edit (top right) opens the builder
  (milestone 6). Easier and Harder step pace targets 2% with the shared pace
  engine; a session already on the watch then offers "Send changes". With
  the Coach on, one "Coach · why this session" card; every number is the
  same.
- **Checked on a web build.** `mobile/scripts/plan-check.js` at 390×844: the
  seven rows end 519 pt below the switch (room 606 pt on an iPhone under the
  large title, 636 pt on Android), the FAB starts at 564 pt, after the last
  row, and 10 × 400 m ends at 640 of 658 pt. The web build draws the Android
  layout (Material 3 tabs, the FAB). Symbols don't draw on web (expo-symbols
  is native only), and the web version of native tabs stacks the other tabs'
  screens over the one shown, so the browser can't drag; the drag is tested
  in Jest.
- **New dependency.** `@react-native-segmented-control/segmented-control`
  2.5.7 (the SDK's pinned version) for the standard iOS segmented control.
  Its typings predate React 19's JSX types, so PlanTabs casts the component.

## Milestone 5 (diff, watch confirm, watch queue, Life happened, Remove from watch), 27 Nov

- **Correction to milestone 4: the boards' primary pill is a brand fill.** (Superseded: the one
  primary is now the orange accent and red is for destructive actions only, see "Accent for every
  primary action" at the end; "Remove from watch" is the one of these that stays red.) In
  the canvas CSS a later rule (`daash.css`, line 339) makes `.pill.primary`
  brand red, not the text-colour fill I read in M4. The text-filled "emphasis"
  button is gone. "Keep it on Fri", "Review and send", "Send to watch",
  "Review watch changes", "Confirm and send", "Remove from watch" and "Resend"
  are each their screen's one brand fill. On Android, Plan's FAB steps aside
  while a move waits for a decision, so the banner holds the brand fill
  alone.
- **One queue writes to the watch** (`features/watch/`). WatchProvider is the
  only code that calls a transport, and only for operations confirmed on the
  sheet. Operations are stored in `watch_operations` (M1's table) and sent in
  order. They move through sending, then "Changed · arrives at next sync", then
  "On your watch", or to failed. "On your watch" shows only once the watch
  syncs, the section 0 default. A failure that may pass (Garmin didn't answer,
  no connection) retries on its own after 30 s, 1, 2, 4, 8, 15 and 30 min,
  then waits for Resend; a refusal waits for Resend at once. The screen always
  shows the current state, in words.
- **Where proposals come from.** The engine's changes come from the server:
  Life happened, Make it easier, Rest and recover, Swap a day and Trim week N,
  made by the new `garmin_mcp/domain/proposal.py` view. The simple ones are
  built on the device and need no new number: a move, a skip, a swap of two
  days, sending one session, new targets, and Remove from watch. Every one
  goes through the same confirm sheet. Changes to the plan also go through
  the shared diff ("New week"), Today's "Make it easier" included.
- **Engine changes (pure, tested).**
  - `adjust()` takes `today`. A rule's window counts from `since`, but a day
    before today never changes: it's done. Before, "since Wednesday" could
    rewrite Wednesday's run.
  - New rules: `easier`, `rest`, `swap` and `trim`. Trim scales only the easy
    runs; the long run and quality sessions stay.
  - Titles follow distances: "Long 18 km easy" scaled reads "Long 9 km easy",
    and a hard session made easy reads "Easy 6 km".
  - "N sessions change" counts sessions, not watch operations: a move is a
    remove and an add of one session.
  - `tests/domain_test.py` has 94 checks.
- **Fixtures from the engine.** `scripts/domain_fixtures.py` writes
  `proposals.json` for the persona's weeks 4 to 7: every reason × "since"
  over the past 7 days, Make it easier, Rest, Swap and Trim week 7. It writes
  the same file into `mobile/src/features/watch/` because Metro bundles only
  what's inside `mobile/`. `--check` in CI keeps both in step. The persona's
  Python plan uses the app fixture's session ids.
- **The diff's chart is kilometres, not load.** The board labels its bars in
  km ("54", "37 km") with "Shaded: your target band". So the bars are planned
  kilometres a week, and the band is the engine's ±10% around the week as
  planned. Unchanged weeks have identical bars, and value labels appear only
  where a week changes. A week with nothing planned either way is left out.
- **Conflict: no "Edit days" yet.** The diff board has "Edit days", and its
  rule text ends "Edit any day before you confirm." Editing single days of a
  proposed week has no design beyond that button, and arrives with the
  builder (M6). Until then the button is left out, and so is that sentence of
  the rule.
- **Device-built summaries say only what changes.** A move reads "This week's
  kilometres stay the same"; a skip reads "10 km less this week". Adding up
  done runs at their actual distance gave 56.5 km against the week header's
  54 km.
- **Session detail's Swap** trades days with a session on a chosen day of
  the week, checked with the back-to-back engine. "Trouble connecting?" leads
  to Connections (M8).
- **E2E.** Maestro and Detox need a simulator; there's none here. The four
  flows run as Jest integration tests over the real routes, screens and queue
  against a scripted Garmin (`mobile/src/flows.test.tsx`), on iOS and Android.
  The same flows are written as Maestro files in `mobile/e2e/`, not run.
  Contract tests cover the send with success, timeout and failure, and the
  store runs against real SQLite.
- **Web.** The web version of native tabs draws the wrong screen inside a
  nested stack. The diff and confirm can't be viewed there; their structure
  is covered by the Jest snapshots and tests.
- **TODO(server), for the nightly deploys:**
  - `POST /app/api/v1/plan/propose`: `{kind: life|easier|rest|swap|trim,
    reason?, since?, week?}` returns `proposal.view(...)`.
  - `POST /app/api/v1/watch/ops`: one confirmed operation, `{id, kind,
    session_id, date}`. It must be idempotent by id, because a timed-out send
    can arrive late; it answers `{synced}` or `{refused: "<reason>"}`.
  - `POST /app/api/v1/watch/synced`: `{ids}` returns the ids the watch has.
  - These sit on the server's existing Garmin writes (schedule, unschedule,
    update). Until then a development build sends to a stand-in Garmin
    (`EXPO_PUBLIC_DAASH_WATCH=fail` makes its first send fail).

## Milestone 6 (builder and parser), 27 Nov

- **The parser reads more than the prompt's minimum, and refuses what it can't
  know.** On top of section 5.7's grammar it reads:
  - coach shorthand (`'` for minutes, `"` for seconds);
  - a zone without "at" ("5x1km threshold");
  - a recovery in the same clause ("6x800m at 3:50/km 400m jog");
  - the word first ("tempo 20 min", "jog 2 min");
  - strides, as reps with no pace target;
  - long runs ("16 km long run", easy);
  - "28 km with the last 8 at marathon", read as 20 km easy then 8 km at
    marathon;
  - "hr 150 for 40 min";
  - bracketed repeats ("4x(1km at 10k, 400m jog)").

  It refuses these, each with what to write instead:
  - "hard", "fast" and "quick";
  - "mile pace", 3K and half-marathon pace (5K pace is the fastest zone);
  - "parkrun" and "race";
  - fartlek;
  - a run with no length ("easy run");
  - a number with no unit ("Did you mean "200 m"?");
  - a unit one letter off ("1kn": "Did you mean "1 km"?");
  - repeats inside repeats (not yet).

  The corpus is `mobile/src/domain/parser.corpus.test.ts`: 31 readings and
  10 refusals. M2's 16 still pass, with one change below.
- **Added warm-up and cool-down.** Strides no longer count as quality. An easy
  run written first or last already does the warm-up's or cool-down's job, so
  nothing is added there. That changes one M2 reading: "20 min easy + 6 x 20 s
  at 5k + 10 min easy" no longer gets an added warm-up and cool-down. The added
  ones stay at 10 minutes. The board's "15 min easy (added)" is illustration;
  the prompt names no length.
- **The builder is the parser's reader, all the way down.**
  - Edit steps shows one text row per step. The rows become the builder's text
    and are read by the same parser, with the same fix-its. There is no second
    step editor to keep in step.
  - A planned session's Edit turns its step rows back into that text ("15 min
    warm-up, 3 x 2 km at threshold with 2 min jog, 10 min cool-down"). A
    session without rows uses its title when the title reads.
  - Strength, rest days and recorded runs have no Edit.
- **A "Did you mean …?" fix-it is a button** ("Use "threshold""). It replaces
  only the marked text, and the runner presses it. Other fix-its are words
  only, because the choice is the runner's.
- **Conflict: the board's numbers.** The board says "9.4 km · about 46 min"
  for 5 × 1 km with a 15 min warm-up. The estimate here is worked out:
  - zones at their middle;
  - a jog at the slow end of easy;
  - a walk at 10:00 /km;
  - a rest covers no ground;
  - the recovery after every rep.

  For the persona that comes to 10.1 km · about 52 min.
- **The type chip** follows the work:
  - 10K, 5K or VO2 (or repeats with no target) is Intervals;
  - steady, marathon, threshold, tempo or a heart rate is Tempo, which matches
    the board's "Tempo" for threshold reps;
  - a long run, or 18 km and over, is Long;
  - anything else is Easy.

  Editing a planned long run that reads as easy keeps it Long.
- **Targets.** The zones come from the runner's basis race, through the shared
  pace engine. Before a watch is connected they come from a 10K of 45:00, and
  the adjust row says so ("Threshold from a 10K of 45:00 until a watch is
  connected"). Easier and Harder re-step the zones by 2%. A pace or heart rate
  written out is kept as written, and the row doesn't show.
- **Save and send** stages one proposal, `source: 'build'`, and opens the
  watch confirm, which has a one-session shape for it. The shapes are:
  - a new workout is an Add;
  - Edit is a Replace;
  - Edit onto another day is a Remove from the old day plus an Add.

  Each op carries the `daash.workout.v1` it sends, as
  `garmin_mcp/providers/workout.py` defines it (PR #27). Its tests hold every
  corpus session to that file's rules. Once confirmed, Plan shows the session
  with its steps before the server has it, and the builder closes.
- **A day that already has a session** says "8 km easy is already planned that
  day. This adds a second session." Saving adds the new one alongside; it
  doesn't replace. Replacing is Edit's job, so a new workout never silently
  takes a planned one's place. Two hard days in a row are said with the
  back-to-back engine and never blocked.
- **Disabled primary buttons lose the brand fill.** A greyed "Save and send"
  in the fill looked pressable. This applies to every primary button (now the accent); no
  earlier screen's snapshot changed.
- **The steps card is shared** (`features/plan/StepsCard.tsx`) by session
  detail and the builder. Session detail's snapshots are unchanged.
- **Coach on** drops "parsed on your phone" and adds the Coach card, and every
  number stays the same (tested). The card's text is the server's.
  TODO(server): a Coach note for a built session. A development build shows a
  stand-in from the days around it ("Fits Friday. …").
- **Not yet:**
  - The diff's "Edit days" (M5) still has no design beyond its button, so it
    stays out. The builder edits sessions from the plan.
  - The "try-builder used" analytics event waits for the app's analytics layer.
  - Trying the builder before sign-up needs onboarding (M9). The builder already
    works with no plan and no account.
- **E2E.** Five builder flows run as Jest integration tests over the real
  routes and queue (`mobile/src/builder.flows.test.tsx`), on iOS and Android:
  - new workout to the watch;
  - a typo and its fix-it;
  - a refusal;
  - Edit steps;
  - editing a planned session.
- **TODO(server):** `POST /app/api/v1/watch/ops` takes the op's `workout`
  (daash.workout.v1) for an add or replace from the builder. The server builds
  it with `providers.current()`, so Garmin keeps building it as before.

## Milestone 7 (post-run), 27 Nov

- **The server works the run out; the app draws it.**
  `garmin_mcp/domain/postrun.py` `view()` turns a provider-neutral `Run` into
  what the screen shows:
  - planned vs actual, each row marked on plan or not;
  - pace, HR, cadence and elevation on the same 160 points by distance;
  - laps;
  - each chart's ticks, its screen-reader summary and its takeaway;
  - HR zones;
  - the route scaled to a box.

  Nothing in it takes a coach flag (tested), so every number is the same with
  the Coach on or off (also tested on the app's side). The app reads values at
  the scrub line and formats them; it computes nothing else.
- **Takeaways: two new templates in `takeaways.py`.** HR across reps ("HR
  drifted 4 bpm across the 6 reps.") and elevation ("48 m up, 46 m down.", or
  "Flat." under 15 m). Their thresholds are in `config.py`, alongside new
  on-plan tolerances: within 10% of the distance, and within 3 s of the pace
  range.

  Which template applies:
  - runs with reps use the rep templates;
  - steady runs use splits and HR drift at the same pace;
  - strides are their own laps ("Stride 1"), never reps, and the run's pace and
    splits leave them and their recoveries out.

  The first sentence is bold, as on the board. "Even", "Negative split" and
  "steady" carry a tick; the rest carry an info mark. Neither is colour alone.
- **The scrub line** is one line across every metric. It starts in the middle of
  the rep nearest halfway, which is "Rep 4 · 4:00 /km" for the persona, as on
  the board, and halfway on a run without reps. A finger on either chart moves
  it. For screen readers the charts are one adjustable element: its label is
  each chart's summary, its value is what the line reads, and swiping up or
  down moves the line lap by lap (or a kilometre at a time).
- **Conflict: Android's board** (Pass 1) shows one chart with Pace, HR, Cadence
  and Elev as pages. The prompt says stacked Pace and HR with Cadence and
  Elevation as further tabs, so both platforms use Pass 3's layout: "Pace +
  HR", "Cadence" and "Elev". The tabs are the board's pills.
- **Conflict: Pass 1's light debrief** says rep 6 was "in line with this week's
  short sleep", which states a cause. Pass 3 replaced it with an observation;
  that's the line followed here. The debrief is the server's (TODO(server)). A
  development build shows a stand-in whose numbers are all the run's own, which
  is tested.
- **The route map is the GPS line on the sunken tone**, with a hollow dot for
  the start and a solid one for the finish, and it says so to screen readers.
  Map tiles need a maps SDK and a key: an open question for the accessibility
  and polish pass, not a blocker.
- **Where post-run opens.** It opens from a done row on Plan and from a done day
  in Today's week strip. That makes those days buttons ("Opens the run"); the
  rest of the strip stays information only. Today's snapshots didn't change.
  Share sends the run in words: title, date, distance and time, and the two
  takeaways. "Ask about this run" opens the Coach with the run as its context,
  which the Coach milestone (M11) will read.
- **Thumbs up and down** are held on the screen for now. TODO(server): store
  them with the debrief.
- **Offline.** A run is cached on the device (`run:<id>`) and drawn from there
  first. A run doesn't change once recorded, so it shows no stale label.
- **Persona runs.** The development fixture (`runs.fixture.json`, written by
  `scripts/domain_fixtures.py` from the real engine and checked in CI) has this
  week's three runs, built so their numbers match the plan fixture's rows:
  - Tue: 8 km easy + strides;
  - Wed: 6 × 800 m, 11.2 km, reps 4:01 avg;
  - Thu: 9 km run club, 5:14 /km, faster than easy, so it's marked off plan.
- **TODO(server):** `GET /app/api/v1/runs/{sessionId}` returns
  `postrun.view(...)`, built from the provider's activity details and streams
  (Garmin first), with `coach: {debrief}` when coach_enabled.

## Milestone 8 (Connections, source priority, de-dupe), 27 Nov

- **The server words the connections.** `garmin_mcp/domain/connections.py`
  `view()` takes the runner's connections, source order, this month's runs from
  every source and any pairs kept apart, and returns each provider's card:
  - the state in words ("Connected to Garmin · Forerunner 965 · synced 07:02",
    "Reconnect needed · last synced Tue", "Reads only · synced 06:58");
  - capability chips, each on or off;
  - a reconnect link only where one is needed;
  - the merges `dedupe.merge()` made.

  It takes no coach flag (tested).
- **De-dupe has a twin on the device**, `mobile/src/domain/dedupe.ts`, held to
  the server's answers by `fixtures/dedupe.json`. That fixture covers every
  source order, a pair kept apart, the 60 s / 2% edges, one source never merging
  with itself, and a London run against its UTC copy. Reordering sources or
  pressing "These are different runs" re-merges at once on the phone, the same
  way back-to-back answers at once while dragging; the server stores the change
  and re-merges with the same rule. The device's merge rows are tested equal to
  the server's.
- **Hidden, not deleted.** A merge hides the lower source's copy. "These are
  different runs" keeps that pair apart, and a "Kept apart" list offers "Merge
  them again", so nothing done here is one-way.
- **The phone's health store has the phone's name.** The server sends the route
  `health`, and the app words it: "Via Apple Health" on iOS, "Via Health
  Connect" on Android. The development fixture has one persona per phone (Apple
  Watch, Pixel Watch).
- **Reconnect opens the provider's sign-in on the server.** The server names the
  URL per provider; Garmin's is the existing `/connect`. A provider needing a
  reconnect also comes first on You, in a card whose Reconnect is that screen's
  one brand fill ("Your plan is safe. Runs from here wait until it's back.").
  On Connections the button is secondary, as on the board.
- **Source priority** is a numbered list, reordered by dragging the handle
  (one row's height is one place). For screen readers each row has "Move up"
  and "Move down". The rule's numbers ("within 1 minute and ±2%") come from the
  server's config, so a flag change shows here without an app update. Advanced
  merge rules are Plus: shown, locked, never hidden.
- **Trust.**
  - "What Daash can and can't see" lists, per source, what it can and can't do,
    from its capabilities.
  - "Trouble connecting?" gives four steps and a Reconnect for anything needing
    one; session detail's "Trouble connecting?" opens it too.
  - "Don't see your device? Request it" takes a name.
  - "Tell me when" remembers it was asked.
  - The board's independence line closes the screen.
- **Offline.** The runner's order, kept-apart pairs and requests are kept on the
  device until the server has them, and re-sent with the next change.
- **You** shows only Connections for now. Coach memory or Training preferences,
  Plus, Notifications and Privacy arrive with their milestones.
- **TODO(server):**
  - `GET /app/api/v1/connections` returns `connections.view(...)` from the
    provider registry and `provider_connections` (PR #27 / #30);
  - `POST .../priority {order}`, `.../keep-apart {pairs}` and
    `.../request {device}` store the runner's changes;
  - a reconnect page for providers other than Garmin
    (`/app/connect/intervals`, with the Intervals.icu adapter once its API docs
    are reachable).

## Milestone 9: onboarding (try first, import or four questions, plan reveal, first workout lands), 28 Nov

- **The server works the paces and the plan out; the app shows them.**
  `garmin_mcp/domain/onboarding.py`:
  - `import_summary()` reads 12 weeks of runs: best recent race (by its Riegel
    10K), easy pace (the middle half of runs slower than steady), threshold
    from the race through the pace engine, the usual week over the last 8
    weeks, and the number of runs read;
  - `questions()` does the same from the four answers;
  - `reveal()` runs the existing plan builder (`plan_builder.py`, the PWA's) and
    returns the phases, predicted against target, week 1 and each session's
    `daash.workout.v1`.

  No function takes a coach flag (tested with the other engines). The Coach's
  "why this shape" note comes from the server and never carries a number of its
  own; the rule's line ("Phases follow from your 20 weeks…") always shows,
  because it carries numbers, and the Coach's note is added under it (the
  prompt's "Coach ON adds"). The numbers, the rule's line included, are tested
  equal either way.
- **The four questions work on the phone**, before sign-up, with the shared
  pace engine. `features/onboarding/model.ts` `questions()` is held to the
  server's answers by `onboarding.json` (no race, and a recent half marathon).
- **Nothing to read is said, not guessed.** An import with no runs in 12 weeks
  says "No runs in the last 12 weeks", uses a 10K of 45:00 and says so, shows
  no "0 km · 0 runs" usual week, and the result explains that Adjust goes to the
  four questions. Too few easy runs to read a range takes the easy zone from the
  race, or from the default 10K, and the note says which (it said "from the
  race" with no race before).
- **The goal step reads what people type.** A race day as "24 Apr 2027",
  "24/04/2027" (day first) or "2027-04-24", read back as "Sat 24 Apr 2027";
  days that don't exist and days not after today are refused in words. Targets
  are h:mm for a half or a marathon and mm:ss for shorter races, as
  `plan_builder.goal_secs` reads them, and must be a pace someone could run
  (2:30 to 15:00 per km), so "45:00" for a half isn't read as 45 hours. No date
  picker dependency was added; a native picker is a polish item.
- **Week 1 goes to the watch only through the confirm sheet.** "Send week 1 to
  my watch" stages one Add per session (each carrying its workout) and opens the
  same watch confirm as every other write. The reveal moves on to the landing
  only when the queue has a new batch for that proposal: Back on the sheet
  sends nothing and stays on the plan, and a batch left from an earlier attempt
  can't skip the sheet. The plan itself is saved by the server when it's made
  (`changesPlan: false`); the watch only gets the week.
- **The landing follows the send state**, from the watch queue:
  - sending, then "arrives at the next sync" once Garmin has it;
  - on the watch: the filled 56 pt success check (labelled "Done") and, only
    now, the notification ask (section 8). "Allow notifications" asks the
    system; the answer, or "Not now", is kept on the device, and the landing
    reads it: a runner who answered once (Plan's "Create a plan" later) gets
    "Go to Plan" instead of the ask;
  - Not sent: the send state's own card (words, Resend, Trouble connecting?,
    "Nothing changed on your watch").

  "Go to Today" leaves before it lands; the runner is onboarded either way.
  TODO(M12 or notifications): when the runner left before it landed, ask the
  first time a workout lands later (Today owns that; not built here to keep out
  of Today while M10 and M11 are in flight).
- **The app's first screen** (`src/app/index.tsx`) reads `onboarded` from the
  device's store: not set goes to the welcome, set goes to Today. It's runner
  data, so `signOut()` clears it and a signed-out phone starts at the welcome
  (with Sign in). A phone whose database fails to open starts at the welcome.
- **Garmin not connected.** Connecting is the account (sign-in is Garmin's own
  page, on the server). The import button reads "Connect Garmin" until the app
  has a token, then "Import my runs". Not connected (or an expired Garmin
  login), it opens Garmin's sign-in and says to come back and import. The four
  questions need no account, but making the plan does: the reveal says
  "Connect Garmin to make your plan", with "I've signed in" to try again.
  Offline at either step says so; the answers are kept and the four questions
  still work.
- **Plan's "Create a plan"** (the empty Plan) opens onboarding's goal step with
  `?from=plan`: Cancel goes back to Plan, and the landing ends on Plan ("Go to
  Plan") instead of Today.
- **Back on every step**, none before the welcome and none on the landing.
  Changing the goal or the paces drops a plan made from the old ones; coming
  back to a plan already made from the same answers doesn't remake it. A step
  opened with nothing before it (a link to `/onboarding/reveal`) goes back to
  the step it needs.
- **Copy.** The board's landing line "The rest of week 1 follows each evening
  before" is replaced by what actually happens: all of week 1 is sent at the
  confirm, so the landing says "The other 3 sessions of week 1 follow as the
  watch syncs", or "The rest of week 1 is on it too". Sessions that weren't
  sent are never in that count: they're said ("2 sessions of week 1 weren't
  sent. Nothing changed on your watch for those.") with Resend. Errors use the error
  colour with an icon and words, never colour alone, and no exclamation marks.
- **Conflicts with the boards** (the prompt wins):
  - the Pass 0 boards' "How do you train?" asks for a long run day; the prompt's
    four questions are experience, days a week, recent distance and a recent
    race, so no long run day (the plan builder's default, Sunday, is used);
  - the boards' welcome and try card go straight to the import; the prompt's
    goal is step 1 of 4, so both go to the goal first;
  - the Pass 0 "Connect your watch" and "Stay in the loop" steps are gone:
    connecting happens at the import (or at the plan), and notifications are
    asked only after the first workout lands. So the counter is "Step 1 of 3"
    (goal), "Step 2 of 3" (paces, the questions and the result) and "Step 3 of
    3" on the reveal (with the server's kicker), not the boards' "of 4";
  - the removed Connect board carried section 1's "Daash is independent and not
    endorsed by any watch maker."; it now sits wherever onboarding sends the
    runner to Garmin's sign-in: the paces step, the reveal's Connect and
    Reconnect states, and the welcome after Sign in;
  - the boards' try card says "Like it? Send it to your watch.", but the
    session tried isn't kept (Create free account goes to the goal), so it now
    says "Like it? Make a plan that goes to your watch." and "This try isn't
    saved".
- **Analytics (section 11): deferred.** The app still has no analytics layer
  (HARDENING.md). The events onboarding should send when it has one: each step
  viewed (welcome, try, goal, paces, questions, result, reveal, landed),
  try-builder used, import chosen (import or questions, and import failed by
  kind), first workout landed, notification permission result (granted,
  denied, not now). No health values (paces, races, kilometres) in payloads.
- **Not done here, to keep to M9:** the Sign out button in You (HARDENING.md
  put it with M9; `signOut()` is ready, but You is shared with M10 and M11), and
  keeping onboarding's answers across the app being closed during Garmin's
  sign-in (needed once the sign-in hands the app back a token).
- **TODO(server):**
  - `POST /app/api/v1/onboarding/import` returns `onboarding.import_summary()`
    for the signed-in runner's last 12 weeks;
  - `POST /app/api/v1/onboarding/plan {answers, basis, goal, coach}` returns
    `onboarding.reveal()` and saves the plan (with the Coach's note when
    `coach`);
  - Garmin's sign-in hands the app its token back (a `daash://` link after
    `/connect?app=native`), for Sign in, Connect Garmin and Reconnect.
- **Needs a device build:** `expo-notifications` 58.1.8 (the permission ask). It
  loads only when the ask happens; Jest mocks it. No config plugin is needed for
  the permission alone.
- **Tests:**
  - `features/onboarding/onboarding.test.tsx`: the twin against the fixture,
    race times, race days, the goal check, week 1's proposal, where week 1 is,
    the provider, and every step's states;
  - `src/onboarding.flows.test.tsx` over the real routes and watch queue: the
    first screen both ways, welcome → try → goal → paces → result → reveal →
    confirm → landed → Today, Back on the sheet, Not now, the Coach on, the four
    questions with Adjust and back, nothing to import, offline, not connected
    (import and plan), leaving before it lands, a failed send with Resend, and
    Plan's Create a plan both ways;
  - every onboarding route is in the smoke test's a11y checks, light and dark,
    with the landing on the watch as well;
  - `mobile/e2e/5-onboarding.yaml` for a device; flows 1 to 4 now open
    `daash://today` to start past onboarding.
- **Review fixes (28 Nov).**
  - *The easy pace the runner confirmed is the plan's.* The import's easy
    range (read from their runs) now travels in `basis.easy`, and `reveal()`
    uses it for week 1's easy and long runs, so the result and the reveal show
    the same range (tested in the domain checks and against the fixture).
  - *No race, no prediction.* With nothing imported, or no race answered,
    `basis.assumed` is true: the reveal shows the target but no "Predicted
    now", and its line says "No prediction without a recent race; paces use a
    10K of 45:00 for now." instead of "your 10K". An import with no runs says
    "Phases follow from your 20 weeks." rather than "recent 0 km weeks". New
    fixture cases `reveal_empty` and `reveal_questions`.
  - *Sentence case:* "from your half marathon" (race names inside a sentence
    are lower case, 5K and 10K as they are), in the engine and the twin.
  - *Targets of 10 hours or more* need h:mm:ss, as `plan_builder.goal_secs`
    reads two parts of 10 or more as mm:ss.
  - *Slow replies.* A plan made for paces or a goal that have changed since
    (Back, Adjust) is dropped by the provider (`revealFor`), never shown or
    sent; choosing the four questions, or leaving the paces step, makes a slow
    import stale so it can't push its result over them.
  - *Plan after "Create a plan".* `data/planChanged.ts`: the landing tells Plan
    and Today the plan changed and they refresh, so Plan shows the new plan,
    not "No plan yet".
  - *No back on the landing* on Android either: a `BackHandler` consumes it, so
    week 1 can't be staged twice from the steps.
  - *Sending* has the muted spinner and says "Sending to Garmin"; "next time it
    syncs" is only said once Garmin has it. The reveal's Reconnect state has
    its own words (no plan exists yet, so not "Your plan is safe") and "I've
    signed in", like the signed-out state. The days-a-week chips are
    MIN_TOUCH wide. The empty import's note uses the basis the server sent.
  - *Sign in.* After Sign in the welcome shows "I've signed in": with a token,
    the phone is marked onboarded and goes to Today; without one it says "Not
    signed in yet". The first screen also sends a phone that has a token
    (signed in before onboarding existed, or after Sign in) to Today.
    TODO(server): the token hand-back is still needed for any of this to work
    on a device.
  - *Flow tests and Maestro* type a race day five months from the real clock,
    not 24 Apr 2027.
- **Open questions for the owner (defaults taken):**
  - *Sign in for a runner with no plan on the server.* Default: Today, with
    Plan's "Create a plan"; the alternative is to ask the server whether
    there's a plan and send a runner without one to the goal step. Likewise a
    runner who connected Garmin mid-onboarding and closed the app lands on
    Today next launch (onboarding's answers aren't kept across closing yet).
  - *A prediction from an assumed 10K.* Default: none shown. The alternative is
    to show it labelled "from a 10K of 45:00", which is still a guess.
  - *The session tried before sign-up.* Default: not kept (the card says so).
    The alternative is to carry it in onboarding and offer it after the
    landing, through the watch confirm.
- **Needs a device build (added):** on Android the default notification
  channel is made before the permission ask (Android 13+ shows no prompt
  without one); check the prompt appears on a real Android 13+ phone.

## Milestone 10: Plus, entitlements and widgets

- **Free, trial or Plus, in one pure model.** `features/plus/entitlement.ts`
  holds the tier, when it ends, where it came from (the server, the App Store,
  Google Play or the web) and whether it renews. `resolve()` picks the best
  active answer from the server's, the features flags' `plus` (still honoured,
  so the server can switch someone on) and the purchases the phone's store
  holds: Plus over a trial, then the later end, then the more trusted source.
  An answer that has run out is Free, offline included; the last one is kept as
  `lapsed` so You can say "Your free week ended". A trial counts as Plus for
  every lock.
- **The provider.** `EntitlementsProvider` (in the root layout) opens on the
  answer cached in the kv table, then asks the server and the store, on launch
  and on coming back to the foreground. A purchase unlocks at once and is handed
  to the server to check (once per transaction); the server's checked answer
  then replaces it and is cached. `usePlus()` is what screens read; outside the
  provider (a screen's own test) it falls back to the flags' `plus`. Plan asks
  the server again when Plus changes, so the trend appears straight after the
  free week starts.
- **Plus isn't known until the cached answer is read (review fix).** Before,
  every Plus runner was Free for the first render after a launch: Plan fetched
  the Free plan (no trend) and saved it under the Plus key, and `WidgetSync`
  wrote the Plus message over the widgets. The provider now has `ready` (the
  cached answer read, found or not, or anything that unlocks already known);
  Plan doesn't read or fetch and the widgets aren't written until then.
  `useResource` takes the variant `key` (Plan's `plan:plain:plus`) and an
  `enabled` switch: when the key changes, that variant's cached copy draws, a
  fetch for the old one still on its way is saved under the old key only, and
  the new one is asked for as soon as it ends. The store's own purchases now
  count without waiting for a slow server. Source priority's lock can still
  show for a moment on a cold launch (its data and the cached answer are both
  kv reads); not worth a gate.
- **The store, behind an interface, with no library yet.** `features/plus/store.ts`
  is the `Store` interface (products with the store's own localized price
  strings, purchase, restore, current, listen), `FakeStore`
  for development and tests, and `UnavailableStore` for a release build until
  a store library is added: it offers nothing and says "Daash Plus isn't on sale
  in this version yet." No price is written anywhere in the app; a test scans
  the source for currency amounts (the fake store's sample data aside). Product
  ids: `run.daash.plus.monthly` and `run.daash.plus.yearly`.
- **Needs a device build, and the owner:** an in-app purchase library and the
  products in App Store Connect and the Play Console (a monthly subscription
  with a 7-day free trial introductory offer; the yearly is optional). The
  default recommendation is `react-native-iap` (StoreKit 2 and Play Billing,
  open source; the server checks receipts itself with the App Store Server API
  and the Play Developer API). The alternative is RevenueCat
  (`react-native-purchases`), which takes the receipt checking and the web
  subscriptions off the server but sees every purchase. Either one is a new
  class implementing `Store`, mocked in Jest; nothing else changes.
- **The paywall, value first (P3-Paywall-off/on).** Kicker "Daash Plus",
  "See where your training is heading.", a faded preview of the prediction
  trend (placeholder data, no figures, as on Trends), the Plus items with a
  lock, "Always free" with ticks, and "Try Plus free for 7 days" as the one
  brand fill. With the Coach on it adds "Coach without a daily limit · Free has
  10 messages a day", the number from the flags' `coach_daily_limit`; with the
  Coach off nothing mentions a Coach. Restore purchases is on the paywall and in
  You; the footnote says Plus renews until cancelled and where to cancel, which
  the stores require.
- **The free week sheet (P1-PaySheet).** "How your free week works", the
  timeline Today / Day 5 / Day 7 ("Everything in Plus unlocks", "We remind you
  the trial is ending", "<store price> a month starts, unless you cancel"), "No
  payment due today. Cancel anytime.", "Start free week" (brand) and "Not now",
  and "Plans, Today and sending to your watch stay free either way." Until the
  store answers it says it's asking and Start waits; if the store can't answer
  it says so with "Try again"; without the store's price it never makes one up.
  Cancelled at the store: nothing happens. Ask to Buy: "Waiting for approval.
  Plus unlocks as soon as it's approved." Failed: "The purchase didn't go
  through. You haven't been charged." Someone who has had the free week sees
  "Get Plus" and the price from today instead. Started: the sheet and the
  paywall close, back on the feature that was locked, now open.
- **The day 5 reminder is Daash's (review fix).** The sheet says "We remind
  you", and the stores don't reliably send one. `features/plus/reminder.ts`
  sets a local notification (expo-notifications, already a dependency) two
  days before a renewing free week ends: "Your free week ends in 2 days · Plus
  starts Sat 5 Dec unless you cancel in the App Store." It's set when the free
  week starts (from this phone or the server), taken away once Plus is bought
  or the free week is cancelled or over, and never set or cleared before the
  cached answer is read. It never asks for permission (that stays after the
  first workout lands), so it shows only for runners who allowed
  notifications. Needs a device build to see it fire.
- **Open question for the owner: the reminder without notifications.**
  Default taken: a local notification only, plus TODO(server) a day 5 email
  to the account's address, so "We remind you" holds for runners who said no
  to notifications. Until the email exists, someone who declined
  notifications gets no reminder; the copy stays as on the board.
- **Restore says what it found (review fix).** "Purchases restored." only when
  Plus or a running free week is back; purchases that have all run out say
  "Your free week has ended." or "Your Plus has ended."; nothing at all says
  "No purchases found for this account."
- **Never mid-flow.** The paywall is a root screen opened only by
  `openPaywall()`, from a lock (Trends, Block, Source priority, Widgets) or
  You's Plus row. A test lists exactly those callers, that only the free week
  sheet buys, and that Today, the watch confirm and queue, the builder, post-run
  and onboarding never read Plus or open the paywall. A flow test sends a
  session to the watch as a Free runner.
- **Conflict, board and routes: the paywall opens over the tab that asked.**
  The board draws it inside You's stack with the tab bar. A lock on Plan would
  then jump to You, so it's a modal on iOS (a full screen on Android) over
  whichever tab asked, with a close button, and the free week sheet over it.
- **Plus locks, visible but locked.** A shared `LockedPreview` (faded, hidden
  from screen readers, a lock with "See Plus" and the words) and `PlusRow`
  (lock, words, "Plus"; plain once unlocked):
  - the prediction trend and race-day projection on Plan · Trends (as before,
    now through the shared component);
  - advanced plan styles: a new row on Plan · Block;
  - advanced merge rules on Source priority, with the board's words "Pick the
    source per metric, tune match windows" and today's rule;
  - widgets: a Widgets row in You opens the setup screen, whose previews are
    faded behind a lock for Free.
- **Conflict, board and earlier decision: no named training methods.** The
  paywall board says "Pfitzinger, Daniels and Hansons shapes"; milestone 4 left
  out named methods because they read as an endorsement. The paywall says "More
  shapes for your training block".
- **Conflict, prompt and boards: what Plus holds.** P1-PaySheet and Plus-ios
  list "More than one watch" and "Deeper analytics" as Plus; the prompt says
  connecting all watches and apps is free and lists advanced merge rules
  instead. The prompt wins (as on the P3 boards). Plus-ios's "Continue on the
  web · handled on daash.run" gives way to the in-app trial (the prompt asks
  for StoreKit and Play Billing); a web subscription still counts, as source
  `web`.
- **Owner decision: two Plus features don't exist yet.** Advanced plan styles
  (the server's plan builder has steady, balanced and faster) and advanced merge
  rules (per-metric sources, custom windows) have no engine. Free sees them
  locked as the prompt asks; on Plus the rows open "…come with your Plus and
  arrive in an update." Selling them before they exist is the owner's call;
  the default keeps the locks so the designs hold.
- **Review fix: the paywall doesn't sell them as there.** The paywall items,
  Block's row and Source priority's row now say "Coming in an update", so
  nobody pays for something that isn't built (store review also asks that
  what's sold is delivered). Merge rules' placeholder for a Plus runner is
  `/you/coming`, in You's own stack, rather than jumping into Plan's. Leaving
  them off the paywall entirely is the other option; the owner decides when
  the engines are scheduled.
- **Plus in You (You, YouPlus boards).** A Plus section below Connections.
  Free: "Daash Plus · Prediction trend, plan styles, widgets" (plus "Coach
  without a daily limit" with the Coach on) and "Get Plus". Trial: "Free week ·
  Plus starts Sat 5 Dec" with a Trial badge. Plus: "Since Nov · manage in the
  App Store / in Google Play / on daash.run" with an Active badge. Then
  Widgets, and Restore purchases (Free) or Manage subscription.
- **Conflict, prompt and boards: where Plus sits in You.** The Plus-ios and
  YouPlus boards put Plus above Connections; the prompt (section 4) orders You
  as Connections, Coach memory or Training preferences, then Plus. The prompt
  wins: Plus is below Connections (and goes below Training preferences or
  Coach memory when they arrive).
- **Manage goes where the money goes (review fix).** `manageLink()` picks the
  place from the entitlement's source: a web subscription opens the daash.run
  account page, an App Store or Play subscription that store's subscriptions
  page (whichever phone it's opened on). A grant from Daash (the flags'
  `plus`, or a server answer that names no source) has nowhere to manage it:
  no Manage row or button, and You says "Since Nov".
- **Widgets read a snapshot, never the server.** `features/widgets/snapshot.ts`
  builds what every widget draws from the phone's cached Today (with the watch
  queue's state applied) and the cached plan's block: the readiness word,
  number and decision; today's session ("Today · Tempo", "3 × 2 km", "on
  watch"); the countdown ("London", 148 days, "Sat 24 Apr", and the race day,
  so the widget counts down without the app); the week strip ("Week 4 of 21 ·
  Base", "This week · 28 of 54 km"); and the lock screen's circular and
  rectangular lines. Old data says "Updated 07:02", "Updated yesterday" or
  "Updated 26 Nov" (times, not "2h ago": a widget isn't redrawn every minute),
  and a session from an earlier day is named by its day. Free gets "Widgets come
  with Daash Plus. Open Daash to try it free." and no data, or "…Open Daash to
  see Plus." once a free week or Plus has run out (the store won't give the
  free week again); nothing cached gets "Open Daash to load today." Never a
  blank.
- **`WidgetSync`** (under Today's provider) rebuilds the snapshot whenever Today,
  the queue or Plus changes, and every 15 minutes, and writes it through the
  `WidgetBridge` only when it draws something different, then reloads the
  widgets. It doesn't overwrite a good snapshot with "Open Daash" while Today is
  still loading. The setup screen draws its previews from the same builder.
- **Native widgets: written, not built.** `mobile/native/widgets/` holds an Expo
  module (`DaashWidgets`: write the JSON to the App Group's shared defaults or
  to shared preferences, then `reloadAllTimelines` / Glance `updateAll`), the
  WidgetKit extension (Today small and lock screen circular and rectangular,
  Countdown small, Week medium) and the Glance widgets (2×2 Today, 4×2 week,
  countdown). Each reads the same snapshot and works out "Updated" and the
  countdown at draw time with the app's rule. A config plugin adds the App
  Group and writes the widgets' colours from the design tokens at prebuild
  (`DaashTokens.swift`, `DaashTokens.kt`, git-ignored). None of it is in the
  build yet, and all of it is marked UNVERIFIED. Jest checks the plugin's pure
  parts, that every colour the widgets name is a token, that no colour is typed
  by hand, and that both sides use the app's key and 30-minute rule. The app
  side does nothing when the module isn't there.
- **Needs a device build** to switch the widgets on: move `native/widgets` to
  `modules/daash-widgets` (autolinked), add `@bacons/apple-targets` and copy
  `ios-extension/` to `targets/widgets/` for the extension target, add the
  plugin to app.json, and register the App Group `group.run.daash.app` for the
  app and the extension in the Apple developer account. Then check every widget
  in light and dark, at large text, with old data and with none.
- **Conflict, prompt and platform: no At a Glance.** Android's At a Glance has
  no public API for other apps' content, and phones have no lock screen widgets;
  Android gets the three home screen widgets. Glance has no arc, so the 2×2
  shows the number and the word in the decision's colour instead of a ring.
  The setup screen, the paywall and You say so on Android (review fix): "home
  screen" rather than "home and lock screen", no At a Glance instructions, and
  no lock screen preview; a test checks the Android copy names only those.
- **Analytics.** `analytics/analytics.ts` is a small `track()` with two events,
  `paywall_viewed {from, coach}` and `trial_started {product, trial}`; any key
  that looks like a health value is dropped. Nothing is sent yet: a later
  milestone points the sink at PostHog.
- **TODO(server):**
  - `GET /app/api/v1/entitlements` answers `{tier, expires_at, source, since,
    will_renew, product_id}` from checked receipts and web subscriptions, and
    always names the `source` (app_store, play or web) when there's a
    subscription behind it, or Manage has nowhere to go. The features flags'
    `plus` stays a plain boolean (a grant); the flags parser drops anything
    else, so the full answer comes only from this endpoint;
  - the daash.run account page (`https://daash.run/account` in the app) where a
    web subscription is managed, before anything is sold on the web;
  - a day 5 email for a renewing free week (see the open question above);
  - `POST /app/api/v1/entitlements/verify {platform, product_id,
    transaction_id, receipt}` checks a purchase with Apple or Google and answers
    the entitlement it records;
  - App Store Server Notifications and Play real-time developer notifications,
    so renewals, refunds and cancellations reach the server;
  - the plan endpoint keeps leaving the trend out for Free, now for an expired
    trial too;
  - Today could send the race as `{name, date}` instead of the app reading
    "London in 148 days" for the countdown.
- **Development.** A development build is Free (so the locks show) with
  `FakeStore`, whose free week works; `EXPO_PUBLIC_DAASH_PLUS=1` makes it Plus.

## Milestone 11: Coach

The thread, context tags, inline charts, proposals, memory, limits and the reply
guard, 28 Nov. Built on `claude/native-app-m9`, alongside M10 (Plus).

- **Built against the live chat pilot, as it is on `main`** (`chat_pilot.py`,
  not changed and not copied here). `features/coach/api.ts` uses its real
  shapes:
  - `GET /app/api/chat` gives `{messages: [{id, role, text, status, feedback?,
    tool?}], starters}`;
  - `POST /app/api/chat/send` streams server-sent events: `start`, `delta`,
    `tool`, `pending`, `done`, `error`;
  - `POST /action`, `/feedback` and `/new`;
  - `GET /app/api/features` answers `{"chat": true}`, which `parseFlags` reads as
    `coach_enabled`. The root layout now asks it; before, only a dev stub did.

  The client follows `api/client.ts`: the same token and typed errors. Two
  errors are added: `CoachLimitReached` (the 429) and `CoachUnavailable` (the
  404). Reads retry. A send is one try, never retried by the app, because a
  second try could ask the model twice. The stream is parsed by a pure function
  (`sse.ts`), tested with the bytes cut every way, in CRLF, and with a last frame
  that has no blank line after it. It streams over `expo/fetch` (part of `expo`),
  loaded only when a message is sent.
- **The phone never confirms through the pilot's `/action`.** The pilot's
  Confirm runs the stored call on Garmin directly. That would skip the watch
  confirm sheet and the queue. So:
  - "Not now" is the only call to `/action`, as a decline;
  - a Coach proposal opens the shared diff (`/coach/new-week`), then the same
    watch confirm, then the queue;
  - the card follows that batch: Sending, "Changed · arrives at next sync", On
    your watch, or Not sent with Resend and "Do it in Plan".

  The decision type has no `confirm`, and `src/states.test.tsx` checks the
  source for it. A pending event may carry `request` (a `ProposalRequest`:
  easier, rest, swap, trim, life) or a whole `proposal` (`proposal.view`'s
  shape). The pilot sends only `tool` and `text` today. Such a card is finished
  in Plan (the prompt: a proposed change can always be finished in Plan), and
  `inPlanFor(tool)` says where and what to do: a new or changed workout opens
  Plan's builder ("Build it in Plan"); a move, schedule or removal opens Plan
  with "open the session above and use Move, Swap or Skip". It also offers Not
  now.
- **One thread.** There's no New chat, and since Dec 26 no Clear conversation
  either (Bart: nobody needs it, and it makes for a poor experience). Messages go
  after 90 days or with the account. `/new` stays on the server for older
  builds. The thread is
  cached on the phone (`coach:thread`), so it opens offline. **Changed Dec 26:**
  it opens on the latest message with every day above it, under its own
  separator, and holds what the server sends (the last 100 messages). Before,
  days before today folded into "Earlier · N messages since Wed · Show" and the
  phone kept 14 days, so a day with nothing said yet opened on an empty screen.
  The header's "New conversation" pill went too.
  A message with no time (`at: null`, never "now") sits under "Earlier" and
  keeps the server's order.
- **Context tags** come from four places:
  - Today's "Ask why": "From Today · Back off";
  - post-run's "Ask about this run": "About · Wed 25 · 6 × 800 m";
  - session detail's new "Ask about this session", in its Coach card;
  - a run with no debrief and a session with no Coach note still show "Ask
    about this run / session" in their own Coach slot (`coach-ask`): no server
    sends debriefs or notes yet, so without it most runs and sessions had no way
    in;
  - the diff's "Ask about this".

  The tag sits on the composer, removable, until sent. It's sent as `context`;
  the pilot ignores keys it doesn't know.
- **Source chips** come from the `tool` events the pilot already streams:
  get_readiness becomes "Readiness · Garmin", get_sleep_data "Sleep · Garmin",
  and so on. The phone keeps them with the message.
- **Inline charts.** The app draws them (`InlineChart.tsx`, a line with the
  runner's range shaded, or bars per rep) from a `chart` that comes with the
  reply. The server builds it from what its tools returned, never from the
  model's words. The summary is what a screen reader says, and marked points are
  said in it too. A marked point is drawn with a shape as well as a colour: a
  ringed point on a line, an outlined bar with a dot above it and a bold value. The pilot sends no chart yet. The development stand-in builds
  its charts from the persona's fixtures: HRV from Today, peak heart rate per rep
  from Wednesday's run's series.
- **Prompt chips** are the server's `starters` (the pilot's five fixed ones). They
  sit docked above the composer, outside the thread's scroll, so they never
  cover it. The send button is the up arrow on iOS and Material send on
  Android. It's neutral (the Coach has no hue) and disabled when the field is
  empty, while a reply streams, offline, or at the limit.
- **The daily limit.** Free gets `flags.coach_daily_limit` (10); the composer
  says "7 left today". Today's sends are counted apart from the thread, in kv
  (`coach:sent`, `{day, count}`), one per server `start` event (the server
  stored the question). Clear conversation keeps the count; signing out clears
  it with the rest of kv. Used today is the larger of that count and the
  thread's messages known to be from today (once the server sends `at`, that
  includes another device's). An undated message never counts. The server's
  429 counts too, for the rest of that day. At the limit:
  - the banner opens a sheet ("That's today's 10", "See Plus", "Tomorrow is
    fine");
  - a proposal already made can still be reviewed and sent.

  Plus, or a running free week, has no limit and no count: the Coach reads
  M10's `useEntitlement()` (see "Integration with milestones 9 and 10" below).
  "See Plus" opens M10's paywall with `from=coach`.
- **Offline.** A banner says "Offline · the Coach needs a connection. Your plan
  and runs still work", with Try again; sending is off and the cached thread
  shows. A send that never left is marked "Not sent. No connection." with "Send
  again". **Chose disabled over queued**: a queued message would go later without
  the runner seeing it go, which is a retry by another name.
- **Errors** use the app's words, by code. The pilot's own words say "The AI
  service isn't answering", and section 12 keeps "AI" to the Coach's name and
  settings. What was written before the error stays, and Try again asks the same
  question again (it's the runner's press, and it counts toward the limit). A
  connection drop or timeout after the server's `start` is the same: the
  question stays sent (the server has it), the words so far stay, marked cut
  off, with Try again. Only a send that failed before `start` is "Not sent"
  with Send again.
- **Signed out, or Garmin needs a new sign-in.** The sign-in banner
  (`FailureBanner`, with Sign in or Reconnect) shows over the thread, cached or
  empty, and sending and Send again are off until it's fixed. Before, a cached
  thread showed nothing and Send again failed in a loop.
- **The reply guard** (`garmin_mcp/domain/coach_guard.py`, with its twin
  `mobile/src/domain/replyGuard.ts`). It flags four kinds:
  - causes ("because your HRV dropped, you are…", "in line with your short
    sleep", "that's why");
  - medical advice ("ice it", "take ibuprofen", "run through the pain");
  - diagnoses ("sounds like shin splints", "you're overtrained");
  - prescriptive certainty ("you must", "definitely", "will be fine").

  `unmatched_numbers` returns the numbers in a reply that aren't in the payload.
  The corpus has 22 good replies, 30 bad ones and 7 number cases, each labelled
  by hand, in `scripts/domain_fixtures.py`. After review the rules were
  narrowed and widened: "treat" is medical only next to a body part or injury;
  "explain" and "leads to" alone aren't causes; "if you need to" is an offer,
  not an order (the match takes the word before "you" with it, as there's no
  lookbehind in the shared subset); "never do" is an order only at the start of
  a sentence. Causal verbs after a body signal ("your short sleep made…", "is
  why"), "from the alcohol" and hedged diagnoses ("probably getting ill", "a
  sign of a stress fracture") are caught. Each example is a labelled case. That script writes
  `fixtures/coach_replies.json` with the rules in it. The app's twin reads those
  rules from its copy (`mobile/src/domain/replies.fixture.json`), so the two
  can't drift; both are tested against the hand labels. The twin is called
  `replyGuard` because `domain/pure.test.ts` keeps the word "coach" out of the
  app's engines.

  The phone runs the check on every reply it shows. It marks a failing reply
  with a note: "Read this as an observation…" for a cause, or the medical line
  for medical advice or a diagnosis. It never rewrites a reply or its numbers.
  The check is conservative, so it will sometimes mark a fine sentence (a
  planning "because" next to a body word); a reply with no finding passes as is.
- **The Coach ON/OFF parity check** (in `src/smoke.test.tsx`, so it uses the one
  list of screens):
  - every screen renders with the Coach on and off, and every number drawn
    (text and screen-reader labels) must be identical once the Coach's blocks
    are set aside;
  - those blocks are `coach`, `coach-line`, `ask-why`, `coach-note`,
    `coach-ask`, `debrief` and `diff-coach`. Native tabs draw every tab, so the
    Coach tab is one of them;
  - every number in a Coach block must be on its screen or in what the server
    sent that screen (its own fixture, not every fixture at once); the Coach
    tab's numbers must be in its thread's data (the run asked about, the plan
    and proposals, charts and tags, the runner's own words), never a reply's
    words. A negative case shows the check fails an invented number;
  - `coach.flows.test.tsx` 13 checks the Coach tab's replies, charts, cards and
    memory notes against the data the stand-in Coach read and the structured
    parts of what it sent; the streamed reply text is not its own payload, and
    a reply with an invented number fails.
- **Changes to earlier milestones, to hold that:**
  - the diff now keeps "Rule used" with the Coach on and adds the Coach's card.
    The prompt says "Coach ON adds an observation card". M5 replaced the rule,
    which dropped its numbers ("about 60% of the time") with the Coach on;
  - post-run's development debrief now uses only the run's own numbers ("Reps
    averaged 4:01, the fastest and slowest 6 s apart…"). Before, it said "3:58 to
    4:04", which aren't in the payload. The two post-run snapshots with the
    Coach on changed for this;
  - You's memory row carries no count.
- **Memory and Training preferences** (`features/coach/memory.ts`, in SQLite's
  `memory_items`; since Dec 6 the server's list, see "Coach memory merged into
  What the coach knows" below): the same items with the Coach on and off. The items are goal,
  training days, injuries you mentioned (on) or niggles to plan around (off),
  preferences, travel, and notes. Tone and "Clear memory" are the Coach's only:
  with it off they're hidden, not lost. With the Coach on, an item saved from
  the chat says "you said in chat". The thread shows "Saved to memory: …" with
  Edit (the `memory` event; TODO(server)). Items can be viewed, edited, deleted
  and added in You, with clearing behind a confirm. Nothing in memory is a number
  any screen uses. Two memory events in one reply both stay (changes build on
  the current items). Training preferences say "Kept on this phone. Edit or
  delete anything." and the row "What you've told Daash": the board's "Daash
  plans around these" isn't true until the server reads them (see For the
  owner).
- **Turning the Coach off.** You has a Coach switch, only when the server offers
  the Coach. It's the one place that says "AI" ("AI, run on Daash's server").
  The choice is kept on the phone (`coach:off`, runner data, so sign-out clears
  it). `FlagsProvider` gives `coach_enabled` as the server's flag unless the
  runner switched it off. Off hides the tab and every Coach block, and You shows
  Training preferences. No number changes; the parity test and coach flow 12
  check that.
- **Conflicts with the boards** (the prompt wins):
  - the Pass 1 thread boards have a "New chat" pill: gone (no New chat);
  - CoachEmpty's Today card (readiness, the run done, tomorrow) isn't built. It
    repeats Today, the prompt doesn't ask for it, and the Coach tab doesn't have
    Today's data. The empty thread says what the Coach reads, with the medical
    line and the chips;
  - CoachThread, CoachOffline and CoachError say "Friday was easy, so your legs
    will be fine", which is a cause and a certainty. The corpus has it as a bad
    reply;
  - P3's "If you go, cap reps at 4:30 /km" uses a number that isn't in the plan
    (4:23–4:28), so the fixtures don't use it;
  - ComponentsCoach says "Red is the Coach's colour on controls", but the prompt
    gives the Coach no hue;
  - YouCoach's "Delete chat history" cleared the thread and memory together. The
    prompt splits these into Clear conversation (in the menu; memory stays) and
    Clear memory (in You);
  - the memory board's footer ("Not medical advice. For pain or injury, see a
    physio or doctor.") is the prompt's sentence instead. The memory boards'
    "sub-2:40" goal is the persona's 3:15;
  - the composer's dictation button isn't built: it needs a speech module, so a
    device build.
- **Analytics (section 11): deferred.** The app still has no analytics layer.
  Events to send when it does:
  - Coach message sent (starter or not, the context kind, no text);
  - thumbs;
  - proposal reviewed, declined or sent;
  - limit reached;
  - Coach switched off.
- **TODO(server), for `chat_pilot.py` on main (not changed here):**
  - run `coach_guard.check` on each finished reply, and `unmatched_numbers`
    against the tool results the model read; regenerate once on a finding;
  - the `pending` event carries `request` or `proposal`, and `/action` takes
    `{decision: "applied", batch}` once the phone has sent it;
  - read `context` from the send body into the model's context, and store it
    with the message;
  - messages carry `at`, `context`, `sources` and `chart`, with a `chart` event
    built from tool results and a `memory` event when something is saved;
  - `starters` generated from today's data;
  - the daily cap is 10 for free and none for Plus (the pilot's
    `CHAT_DAILY_MESSAGE_CAP` is 500 for everyone), with the free limit in the
    features answer;
  - the model reads the last 14 days plus memory (the pilot reads the last 20
    messages);
  - `GET/PUT/DELETE /app/api/v1/memory` (done Dec 6 as `/app/api/chat/memory`, see below), and Training
    preferences feeding plans;
  - the Coach switch stored per person;
  - the pilot's error words without "AI".
- **Needs a device build:** streaming over `expo/fetch` (tested here with a
  stand-in body that streams), and the keyboard pushing the composer up
  (`KeyboardAvoidingView` on iOS).
- **For the owner** (defaults taken):
  - Clear conversation uses the pilot's `/new`, which keeps the old thread on the
    server. It could delete it instead;
  - the free count runs on the phone's local day; the server's runs on London
    midnight;
  - the guard marks a reply but doesn't hide it;
  - the free count is kept on the phone, so a reinstall or a second phone starts
    at 0 until the server enforces 10 a day (TODO(server) above). Default: the
    phone's count, plus the server's 429;
  - Training preferences: the board says "Daash plans around these"; the app
    says "Kept on this phone" until plans read them. Default: the neutral copy;
    switch back when `GET /app/api/v1/memory` feeds the plan. "Niggles to plan
    around" (the board's category name) is kept;
  - an undated pilot message folds into Earlier on first open (the whole web
    thread, until the server sends `at`). Default: fold, rather than call it
    today.
- **Tests:**
  - `coach.test.ts`: the thread model, the stream, the client against the
    pilot's answers (no retry on send), the stand-in's numbers, memory labels;
  - `coachView.test.tsx`: dark and light snapshots on both platforms, the one
    brand fill, every state;
  - `coach.flows.test.tsx`: 13 flows over the real routes and queue, plus,
    after review: a pilot thread with no times (10 left, folded into Earlier),
    send 10 then clear (still locked), a stream that drops after `start`,
    signed out over a cached thread, a clear the server refused, Ask from a run
    with no debrief and a session with no note, and a workout proposal finished
    in the builder;
  - `replyGuard.test.ts`, and `tests/domain_test.py`'s guard checks;
  - every new route in the smoke test's SCREENS, light and dark, with the a11y
    checks.

### Integration with milestones 9 and 10 (28 Nov)

M10 and M11 were built in parallel off an early M9 commit; M9 was finished
afterwards. The stack is now hardening → M9 → M10 → M11, each branch merged
into the one above it.

- **The Coach's limit reads the real entitlement.** M11's local stub
  (`features/coach/plus.ts`, `isPlus()` over `flags.plus`) is gone;
  `CoachProvider` reads `useEntitlement()`. Plus or a running free week: no
  daily limit and no count. Free, or a free week that has ended: 10 a day (the
  flags' `coach_daily_limit`). Until the cached entitlement is read no limit is
  applied, so a Plus runner never sees the banner flash up; the server's 429
  still stops a free runner's eleventh message.
- **The limit sheet and the paywall point at each other.** "See Plus" on the
  limit sheet opens Daash Plus (`openPaywall(router, 'coach')`, the runner's own
  tap, never mid-flow) with the Coach's row, "Coach without a daily limit · Free
  has 10 messages a day", first; both read the same flags number. The
  paywall's opener check (`src/plus.flows.test.tsx`) now lists the limit sheet.
- **You** has, in the prompt's order: Connections, then the Coach switch and
  Coach memory (or Training preferences), then Plus. `YouView` takes the Coach
  section as children and Plus as `plus`.
- **The root** nests `FlagsProvider` (with the Coach choice store and the live
  features fetcher from M11) → `EntitlementsProvider` → `WatchProvider`.
- **Coach ON/OFF parity:** the paywall's Coach row exists only with the Coach
  (like the tab), so its "10" is set aside in the parity check as chrome, not a
  number that changes.

## Milestone 12: accessibility, performance and polish

Built on `claude/native-app-m11` (which holds every earlier milestone), 28 Nov.

### Expo Go (the owner's next test)

- **The app runs in the store Expo Go app on sample data.** `src/data/sample.ts` decides it:
  sample data is on with `EXPO_PUBLIC_DAASH_FIXTURE=1`, or in Expo Go when no token was on
  the phone at launch (read once, before the providers mount). Every source's fixture
  fallback now asks `fixturesOn()` (development builds, as before, or sample data) instead
  of a constant fixed at import time. A signed-in phone in Expo Go uses the real paths.
- **Sample data says so.** A small neutral "Sample data" label (an outline and an info
  mark, no colour of its own; spoken as "Sample data. These numbers are from a sample
  runner, not yours.") on Today and at the top of You. The first screen skips the sign-in
  wall and goes to Today; You has "Try onboarding" to walk the steps on the persona's
  answers (moved to You › Debug, development builds only, in milestone 14). Sample data has the Coach on, talking to its stand-in, the stand-in Garmin for
  sends (nothing reaches a real watch) and the fake store for Plus.
- **Only Expo Go's native modules.** `src/expoGo.test.ts` checks every dependency and every
  import under `src/` against a list kept in the test (each expo-* package by name, react-native-svg, reanimated,
  worklets, gesture-handler, screens, safe-area-context, segmented-control, expo-updates,
  JavaScript-only packages), that native code outside Expo Go is only loaded through
  `requireOptionalNativeModule` (just `DaashWidgets`, which falls back to writing nowhere),
  and that the store is the fake or the unavailable one (no purchase library).
- **Notifications in Expo Go:** permission and local notifications only. Push tokens are
  asked for in one place (`features/settings/push.ts`, uncalled until TODO(server) `POST
  /app/api/v1/push-token` exists), which
  returns nothing in Expo Go, because Expo Go on Android has had no remote push since SDK 53
  (asking throws there).
- **Widgets setup in Expo Go** says widgets need the App Store / Google Play build.
- **Publishing from GitHub.** `app.json` has `runtimeVersion: {policy: "appVersion"}`, the
  project's `updates.url` and `extra.eas.projectId`; `expo-updates` 58.0.22 is a dependency
  (Expo Go ships it; nothing in the app calls it). `eas.json` has development (needs
  `expo-dev-client`, not installed), preview (APK) and production profiles.
  `.eas/workflows/expo-go-preview.yml` publishes an update to branch `preview` on each push
  to `claude/native-app-m12`. This container can't reach expo.dev, so the workflow hasn't
  been seen to run. `npx expo config --type public` shows the three fields offline, and
  `npx expo export` for both platforms succeeds.
- **Smaller updates.** The fonts are imported by face, so a bundle carries three font files
  instead of about sixty (the Material Symbols font comes with `expo-symbols`).
- **Android preview APK on sample data:** the `preview` build profile and the update workflow both
  set `EXPO_PUBLIC_DAASH_FIXTURE=1`. Outside Expo Go the app only shows sample data with that
  switch, and native sign-in can't hand the app a token yet, so without it the APK would stop at
  sign-in. Updates on `preview` carry the switch too, or the first update would turn it off.
  Remove both once sign-in works.
- **Slug and owner:** the slug is `daash` and the owner is `bartolome69s-team`, matching
  the Expo project the owner linked (`expo.dev/accounts/bartolome69s-team/projects/daash`).
- **Docs:** `docs/native-app/EXPO_GO.md` (from a computer, from the phone, sample data on
  and off, what needs a development build) and `mobile/.env.example`.

### The Coach and the keyboard

- **The screen never moves.** The Coach's composer sits directly on the keyboard; the header
  stays; the thread shrinks and stays on the newest message; the tab bar hides while the
  keyboard is up. `ui/keyboard.ts` keeps one keyboard state from the same events in Expo Go
  and a store build (`keyboardWill*` on iOS, `keyboardDid*` on Android). The dock is padded
  by how far the keyboard actually covers the screen, measured in the window, so it works
  whether Android shrinks the window (`softwareKeyboardLayoutMode: "resize"`, now explicit
  in `app.json`) or draws edge to edge under the keyboard. `KeyboardAvoidingView` (iOS only
  before, and measuring against its parent rather than the window) is gone.
- **The native tab bar can hide:** `NativeTabs` takes `hidden`, set while the keyboard is up
  (with the hide animation off so the composer doesn't jump). Expo Go uses its own Android
  manifest, so `softwareKeyboardLayoutMode` only applies in a build of our own; the overlap
  measurement covers both.
- **Kept scrolled to the end** with a normal `FlatList` that scrolls to the end on layout
  and content changes while the runner is at the bottom, rather than an inverted list:
  inverted lists have had reading-order problems with TalkBack and VoiceOver.
- **Tests:** `src/keyboard.test.tsx` sends the real Keyboard events and checks the dock's
  padding, the tab bar's hidden state, that the screen itself gets no offset, and that the
  thread scrolls to the end when it shrinks. **Needs a device** (WALKTHROUGHS.md, flow 6).

### The snapshot matrix and the walkthroughs

- **Every screen × light/dark × iOS/Android × 100%/200% text × Coach on/off.** `src/matrix/`
  (four suites, split by tab so Jest runs them side by side; the cases are in
  `src/testing/screens.tsx`). Each cell is written as what a screen reader finds, in reading
  order (role, name, value, state, live region), plus the brand fills and any clipped or
  line-capped text, into one file per screen in `src/__matrix__/` (cells that read the same
  are written once, listing every cell they stand for). 58 screen cases and 10 state cases (review fixes), about 1,000 cells; the
  files are about 130 KB together. Rewrite with `npx jest src/matrix -u`.
- **What every cell must hold:** one filled primary where the screen has a primary action (pinned
  per screen as `primary: 'accent'` or, for a destructive confirm, `'danger'`), none otherwise, none behind a sheet; no
  scalable text in a box of fixed height; every control at least 44 pt / 48 dp; with the
  Coach off, none of its blocks and no mention of it; the same numbers with the Coach on and
  off. **The screen list comes from the routes on disk**: a route with no case fails.
- **The test window is now a phone.** React Native's Jest preset reports a 750 × 1334 window
  at 200% text, so every route test so far drew Today's large-text layout. `testing/setup.ts`
  starts every test at 390 × 844, 100%, in UTC; the matrix sets 200% itself. Times are frozen
  in the matrix (Fri 27 Nov, 12:18) so the files are the same on every run.
- **Focus order:** `src/focus.test.tsx`, per screen: what it is before any action (a modal's
  Close aside), nothing focusable unnamed, no two controls with the same name, the primary
  action reachable, and each sheet a native form sheet (from its stack's options: the system
  keeps VoiceOver and TalkBack inside it and closes it with Escape or back).
- **`docs/native-app/WALKTHROUGHS.md`**: the VoiceOver and TalkBack script for the seven key
  flows, with what a tester should hear, the keyboard check and reduce motion. All of it
  needs a device run.
- **Line caps at 200% are recorded, not failed.** Plan's week rows cap each line at two
  lines (so the week still fits), the Coach card's and the diff's day rows likewise, and
  the matrix lists them under "cut to lines". Everything is said in full to screen readers.

### Accessibility fixes the matrix and walkthroughs found

- The readiness sheet said "…with or without the Coach" with the Coach off. With it off it
  now says "Readiness is worked out by fixed rules from your own data."
- Clear memory was reachable with the Coach off (a link to `/you/memory-clear`); it now goes
  to Training preferences, which has no Clear.
- Section titles (Connections, Always free, Rule used, Steps, Week 1, the Coach's kickers…)
  are headings, so heading navigation works.
- Send status is announced when it changes (sending, accepted, on the watch, not sent), on
  both platforms, once per change, by the watch queue (`WatchProvider`), not by each status
  on screen: Today, a session and the Coach's card can all show the same send, and native
  tabs keep them mounted. The status views carry no live region, so TalkBack doesn't say it
  twice. An automatic retry that fails the same way isn't said again (review fix).
- The Coach's reply had a live region on its text, which would read every streamed word.
  The "Reading your data" / "Writing" status is the live part now, and the finished reply is
  announced once.
- The "Changed your mind? · Remove from watch" toast doesn't time out while a screen reader
  is on (8 seconds wasn't enough to reach it).
- Reduce Motion: the Plan week changes in place instead of sliding.
- The welcome's example structure bar said "Session structure:" with nothing after it.
- Repeats are read as "Repeat 10 times" (the label already there; the matrix now reads Text
  labels as a screen reader does).
- The diff printed a server rule's full stop twice ("…like rest..").
- `ui/motion.ts` (reduce motion, announcements, screen reader on) and `ui/List.tsx`
  (grouped rows, section headings, switch rows) are shared.

### Large layouts

- **The "L" boards are light-mode boards, not landscape.** TodayL, PlanL, SessionL-android and
  YouL-android are 390 × 844 light variants of Today, Plan, Session and You (the matrix covers
  light on every screen). None shows two columns, so none were added. P3-Today-xl is Today at
  200%, which the matrix covers (Today's stacked layout above 150%).
- **Wide windows keep one readable column**: content is capped at 680 pt and centred
  (`READABLE` in `ui/Screen.tsx`) on tablets, foldables and Android in landscape; phones are
  unchanged. iOS is portrait, phone only (`supportsTablet: false`). `src/layout.test.tsx`
  checks nine screens at 1024 × 768, 844 × 390 and 390 × 844. Plan's week pager is full width
  by design (it pages by the window's width). A two-column tablet layout needs design.

### Performance

- **`docs/native-app/PERFORMANCE.md`** has the detail and the device checklist. Pinned by
  `src/perf.test.tsx`: Today doesn't redraw on a watch-queue tick that doesn't touch what it
  shows; a streamed token redraws only its reply; scrubbing a post-run chart doesn't redraw
  the map or rebuild the lines. The Coach thread is virtualised. Nothing was timed on a
  device.

### Polish

- **Sign out** (deferred from M9) is in You, behind a confirm sheet ("Sign out?", what goes,
  "Nothing changes on your watch.", Sign out / Stay signed in). It uses `api/session`
  `signOut` (the token and every runner table and kv key go; appearance stays) and ends at
  the welcome.
- **Appearance** (the prompt's dark-mode override in You, section 3): Same as the phone,
  Light or Dark, kept on the device.
- **You** now reads, after Plus: Runs (Activities), Settings (Units and zones,
  Notifications, Appearance), Privacy (What Daash uses, Help), Sign out, the version and
  "Daash is independent and not endorsed by any watch maker."
- **Notification copy** for the four kinds of section 8 is in
  `features/settings/notifications.ts`, with the boards' examples as tests ("Run done · 9.2 km
  at 5:14 /km", "Sent to your watch", "Plan updated … Nothing sent to the watch yet."). With
  the Coach on, the run summary's line is the debrief; its title and numbers are the same.
- **Conflict, boards and prompt:** the Notifications boards have a "Missed: Full body (runner)
  v4 · Yesterday's strength did not happen" notification. The prompt's four kinds don't
  include it and rule out guilt copy, so there's no missed-session notification.
- **Removed** `today/next`, a placeholder route nothing linked to ("Coming in a later
  milestone").

### Sketched routes

Each is a real screen with the shared UI, the board's title and structure, reachable from
where the Sitemap puts it, and a `// SKETCH:` line at the top. None writes to the watch.
All are in the matrix, the focus test and the smoke list.

| Route | Board | Still needs |
|---|---|---|
| `/crew` | Sitemap (Crew: This week · nudge · invite) | It was an empty screen. TODO(server): `GET /app/api/v1/crew` (this week's easy and long runs, the invite link, nudges); then the This week list, Invite (share the link) and Nudge. The crew itself stays the web feature (out of scope to redesign). |
| `/you/activities` (and `/you/run/[id]`) | Sitemap ("Activities is reached from Today, Plan and You") | TODO(server): `GET /app/api/v1/runs` (12 weeks, each with the session id post-run opens by). Development builds and sample data list the persona's runs. A board for the list. **Open: reached from You only.** Today's week strip and Plan's done days open single runs; an "All runs" entry on Today and Plan waits for the list's board (where it sits on each is a design call), so it isn't guessed in. |
| `/you/training` (Units and zones) | You-ios (Training) | TODO(server): `GET /app/api/v1/profile` (units, week start, heart rate zones, goal race from Garmin). Shows where each comes from, never the board's sample values. |
| `/you/notifications` | Notifications-ios / -android, prompt section 8 | The four switches are kept on the phone (`notify:prefs`). TODO(server): the pushes themselves and `POST /app/api/v1/push-token` with these choices; a device build to see them. Doesn't know yet whether the system permission is off (the "off in your phone's settings" line is ready). |
| `/you/privacy` | You-ios (Privacy) | TODO(server): `DELETE /app/api/v1/account` (disconnects Garmin, deletes the crew data too), then a confirm. Export stays Garmin Connect's. |
| `/you/help` | You-ios footer ("Privacy · Help") | No board. Holds the trust sheets, the medical line and the version. Needs design and a support contact the owner chooses. |
| `/plan/next` | Block-ios (plan styles) | Where a Plus runner lands on a locked plan style: "comes with your Plus and arrives in an update". Needs the plan-styles engine, which is the owner's decision (milestone 10). Its "Coming in a later milestone." fallback is gone (review fix). |
| `/you/coming` | P1-Priority-ios (advanced merge rules) | The same for advanced merge rules, from Source priority. Needs the merge-rule engine (owner's decision, milestone 10). |

Not sketches: `/you/appearance` and `/you/sign-out` are finished.

### Flows (prompt section 13)

- The five end-to-end flows each have a flow test over the real routes and queue
  (`src/flows.test.tsx` 1 to 4, `src/onboarding.flows.test.tsx` 2) and a Maestro flow in
  `mobile/e2e/`; `src/e2e.test.ts` ties them together. **Maestro (or Detox) needs a device
  and a development build**: a follow-up.

### Review fixes (after the milestone 12 review)

Each says which milestone the code came from.

- **The matrix kept every app alive (M12).** Each cell mounted a new app without unmounting
  the last, so up to eight trees per test kept re-rendering (expo-router's "mounted a second
  time", and "not wrapped in act" from window changes). `openScreen` now unmounts first and
  only then changes the window. Jest still needs `workerIdleMemoryLimit`: without it a worker
  grew past 4 GB over the suite and the container killed one, so it stays.
- **Nothing was drawn behind a sheet (M12).** The test app map kept only each route's
  `default`, losing the layouts' `unstable_settings.anchor`, so a sheet opened by link was
  drawn alone and "no brand fill behind a sheet" checked nothing. The map keeps whole
  modules, the free week sheet opens over the paywall, a form sheet (`RNSModalScreen`) counts
  as a screen, and the matrix and focus test fail when nothing is behind a sheet.
- **Send status announced once (M5, M9, M12).** See the Accessibility fixes list above. On
  iOS the session's card, the onboarding landing and the toast weren't announced at all; on
  Android each change could be said twice.
- **Every control is checked (M12, H2).** The checks only counted controls with a role and a
  press handler, measured height only, and skipped unnamed role-less elements. Now anything
  that answers a press, any switch and any text field is a control; width counts where it's
  set; unnamed focusables are flagged; names are checked in every matrix cell; smoke uses the
  same helpers (`testing/a11y.ts`, pinned by `testing/a11y.test.tsx`). They found the
  composer (about 40 tall: now `MIN_TOUCH`), the iOS segmented control (32: now `MIN_TOUCH`
  tall, taller than the system's) and the native switches (31: a switch row is now the switch,
  56 tall, the native one inside hidden from screen readers; the Coach's switch in You too).
- **Switch contrast (M11, M12).** The off track was the button grey, 1.7:1 on the row, and in
  dark mode the off thumb matched the row. It's muted now (`ui/List` `switchColors`); the
  pairs are in `tokens.source.test.ts`.
- **Read once (M3, M4).** The structure bar's legend was read again after its label; Plan's
  week pager read the weeks either side under this week's heading (14 extra days). Both
  fixed; WALKTHROUGHS flows 1, 2 and 6 match the matrix again.
- **Sign out (M12).** The root providers kept the last runner's watch queue (whose pump
  saved operations back into the cleared database), Plus and flags. Each has a `reset`, called
  before the data goes; a send under way is dropped, not saved.
- **The tab layout redrew on every keyboard frame (M12):** it now selects only `visible`.
- **Coverage (M12).** Plan · Block, Plan · Trends and Plan · Trends (Plus) are matrix, smoke
  and focus cases; `STATE_SCREENS` adds Today and Plan loading, offline, with an expired
  Garmin sign-in and empty, and the Coach empty, offline and streaming. A labelled chart is
  now an element in the matrix files (Trends' load chart was missing). **The 200% cells
  check what the code does at that size** (layouts that switch on `fontScale`, scalable text,
  nothing scalable in a box of fixed height); the test renderer doesn't measure or wrap
  text, so real wrapping and clipping at 200% is a device check.
- **Foreground refresh (M3, M4).** Today and Plan ask again when the app comes back to the
  foreground (`useResource`'s `foreground`), so a phone left overnight shows today.
- **Stop (M11).** The Interaction board's "Send becomes Stop while streaming" wasn't built:
  it is now (the reply keeps what it had written, "You stopped this reply.").
- **Smaller things.** `linePoints` counts its calls through the Jest-only `countCall`, not a
  property in production code (M12). One lazy `expo-notifications` loader
  (`data/notifications.ts`) for the permission ask, the free week's reminder and the push
  token (M9, M10, M12). The notification copy (server's words) moved to
  `settings/notificationCopy.ts`, which nothing in the app imports (M12). The Expo Go allowlist
  names each `expo-*` package instead of a prefix (M12). `perf.test`'s header and
  PERFORMANCE.md say what is and isn't pinned (M12).

### Completeness fixes (after the completeness review)

- **The layout checks run every milestone, and in CI.** `npm run layout` (`scripts/layout.js`)
  exports the web build with sample data (the persona, Coach on) and runs
  `scripts/layout-check.js` (Today above the fold) and `scripts/plan-check.js` (the week fits,
  the FAB covers no row, a 10-rep session fits). Nobody had re-run them since M4, so M11's
  Coach card had pushed the session past the fold unseen. Playwright is now a pinned
  devDependency (1.63.0, the version whose Chromium this container has), and `mobile.yml`
  installs Chromium and runs `npm run layout`. The CI step hasn't run yet: check its first run.
- **Session detail: the Coach's block comes last.** With the Coach on, "Coach · why this
  session" pushed the watch row and Move / Swap / Skip off the screen (10 × 400 m ended at
  829 of 658 pt). It now follows Move / Swap / Skip, so turning the Coach on adds a block
  below and moves nothing above it (section 1). The board puts it above the watch row; the
  prompt's "fits without scrolling" wins. Collapsing it to one line wasn't enough: even
  collapsed, the card took about 84 pt and the screen ended near 726 pt. `plan.test.tsx`
  checks the order. Measured with `npm run layout` at 390×844: 10 × 400 m ends at
  **640 of 658 pt with the Coach on and off** (M4's figure).
- **Today: "Sample data" sits in the kicker row, inside the scroll view.** It was drawn
  above Today's ScrollView. On iOS (header hidden, no safe-area inset outside the scroll
  view) it sat under the status bar, and it added 36 pt above the fold that layout-check
  couldn't see. It now takes the place of the fetch time in the kicker row (for sample data
  that time means nothing; Android's stale label in the header hides with it), so it adds
  no height. The failure banner (Reconnect, signed out) moved inside the scroll view too,
  above the header. `layout-check.js` now measures from the first thing drawn in the scroll
  view, not the header. Today at 390×844, from the top of the first thing drawn: This week
  ends at **700 of 702 pt with the Coach on** (sample data) and **599 with it off**; the
  session card at 529 and 428. The Coach on leaves only 2 pt: a longer Coach line on a
  phone with a larger system font may need the "Ask why" link beside the line rather than
  under it (needs a device).
- **The Coach with sample data talks only to its stand-in.** With
  `EXPO_PUBLIC_DAASH_FIXTURE=1` and a token on the phone, the Coach tried the server first
  and could have answered from the real account while every screen showed the persona.
  `defaultCoachApi()` now returns the stand-in alone whenever sample data shows
  (`coach.test.ts`).
- **expo-notifications 58.1.9**, the version SDK 58 expects (`npx expo start` warned about
  58.1.8). `expoGo.test.ts` now fails when any SDK package is behind
  `expo/bundledNativeModules.json`.
- **EXPO_GO.md** says that linking the GitHub repo to the Expo project (base directory
  `mobile/`) is a one-time owner step, and that no run of the workflow has been seen yet.
- **One wording per status, and one medical line.** The Remove from watch sheet now says
  "marked Not on your watch", like every status line after it. Help shows the shared
  `MEDICAL` line, so the app now spells it one way everywhere. That spelling is the server
  engine's (`garmin_mcp/domain/adjust.py`), with straight apostrophes, because the diff
  shows the server's disclaimer verbatim. The rest of the app's copy uses curly
  apostrophes, but every string the engines send uses straight ones. *Owner decision:*
  move the engines' copy to curly apostrophes in one pass (Python, the fixtures, then the
  app's `MEDICAL`). Default: leave it as it is.

### Not built: recorded with the default taken

- **Analytics (prompt section 11; HARDENING's deferred item).** Only `paywall_viewed` and
  `trial_started` exist, and the sink does nothing (`analytics/analytics.ts`): no event
  leaves the phone. Still missing: onboarding steps, try-builder used, import chosen, first
  workout landed, notification permission result, readiness option chosen, life-happened
  reason, diff confirmed / backed out, watch send success / fail / retry, remove from watch,
  Coach message sent / thumbs. TODO(server): `POST /app/api/event` (PLAN.md's choice, the
  PWA's route; it isn't on `main`'s server yet). Default: nothing sent until it exists; the
  events go in with the sink, in one change, so names are reviewed together.
- **Background refresh (prompt section 7).** Foreground refresh is built (above). BGAppRefresh
  / WorkManager need `expo-background-task`, which Expo Go doesn't ship: **needs a
  development build**, and TODO(server): `GET /app/api/v1/glance` (PLAN.md), so a background
  wake reads the cache, never Garmin.
- **Android dynamic colour for surfaces (prompt section 3).** Not built. `PlatformColor` for
  surfaces would bypass the token lint and the contrast tests (every pair is checked against
  fixed tokens), and the wallpaper's tint can't be checked in Jest. Default: fixed tokens on
  both platforms. Building it means surface tokens that resolve per platform, with the
  session and status colours fixed, and a device check (P1-OpenQuestions asks for one).
- **Notifications (prompt section 8).** The four kinds' switches are built; none is delivered,
  even locally. TODO(server): the pushes (and `POST /app/api/v1/push-token`; `push.ts` is
  ready and uncalled). Also not built: **opening the screen a notification names when it's
  tapped** (the Interaction board; needs a `data.url` on each push and a response listener),
  and **scheduling "Session heads-up" and "Sent to your watch" locally** (Expo Go allows local
  notifications). Default: none, so a runner doesn't get one locally and the same one again
  from the server once pushes exist; the owner decides whether local ones come first.

### TODO(server) also in the code (review)

- `GET /app/api/v1/features` (prompt section 10): `coach`, `plus`, `coach_daily_limit`,
  readiness and merge thresholds and the rule tables (`app/_layout.tsx`; PLAN.md,
  API_INVENTORY.md). Today only the chat pilot's `GET /app/api/features` answers
  (`{"chat": true}`).
- API errors carrying `{code: "reconnect_needed", provider}` for an expired Garmin login
  (`api/client.ts`; HARDENING.md). Until then the app can't tell it from other failures.

### Open questions for the owner (defaults taken)

- *An offline banner.* The Offline and Interaction boards show a banner under the title
  ("Offline · showing Garmin data as of 11:53. Sending to the watch waits for a
  connection."). The prompt says stale data shows "Updated 2h ago". Default: the "Updated"
  label, plus the send state's own words when a send can't go. A banner is small to add.
- *Sync progress.* The Syncing board shows "Syncing with Garmin… 2 of 7 sessions checked".
  The app polls the queue but has no progress count from the server. Default: not shown.
- *You's profile header and Assistants.* The You boards open with the runner's name, device
  and sync line, and an Assistants section (Claude, ChatGPT connected). Neither has an
  endpoint (TODO(server): profile; connected MCP clients). Default: not shown; Connections
  carries the device and sync.
- *Text above 200%.* Still capped at 200% (HARDENING's question 2). The matrix shows every
  screen holds at 200%; larger sizes need the stacked layouts designed.
- *Sample data in Expo Go.* Default: on whenever nobody's signed in, with the label. The
  alternative is only with `EXPO_PUBLIC_DAASH_FIXTURE=1`.

### Needs a device

The VoiceOver and TalkBack walkthroughs (WALKTHROUGHS.md), the keyboard on both platforms,
the performance checklist (PERFORMANCE.md), Maestro, the EAS workflow's first run and
opening its update in Expo Go, and the notification permission on Android 13+.

### Tests

`src/matrix/*` (the matrix), `src/focus.test.tsx`, `src/keyboard.test.tsx`,
`src/perf.test.tsx`, `src/layout.test.tsx`, `src/sample.test.tsx`, `src/expoGo.test.ts`,
`src/settings.test.tsx`, `src/e2e.test.ts`. `src/smoke.test.tsx` now takes its screens and
app from `src/testing/screens.tsx`, whose route map is read from `src/app`. Component
snapshots changed for the header roles, live regions and the readable column (coach, today,
plan, run, connections, plus, watch). Jest restarts a worker over 1.2 GB: the full suite
reached the container's memory limit once, and still does without it (review fixes).
`src/matrix/states.test.tsx` and `src/testing/a11y.test.tsx` came with the review fixes.

## Milestone 13: a fresh install signs in and runs against the live API, 29 Nov

### Why the preview APK opened on sample data

- `mobile/eas.json`'s `preview` profile set `EXPO_PUBLIC_DAASH_FIXTURE=1` on purpose (the
  app had no working sign-in), so `sampleData()` was always true: `/` went straight to Today,
  skipping onboarding and the sign-in wall, and every source fell back to the persona.
- The Expo Go workflow published an update with the same flag to branch `preview` on every
  push. The preview APK's channel `preview` follows that branch, and `runtimeVersion` is the
  app version, so even an APK rebuilt without the flag would have downloaded the sample-mode
  update on its next launch.
- And sign-in couldn't work anyway: `openGarminSignIn()` opened `/connect?app=native` in a
  browser, which never hands a token back, and nothing called `setAccessToken`.

### What changed

- **Builds.** `preview` has no flag. A `sample` profile (channel `sample`) keeps it for when
  someone asks for sample data. The workflow publishes to its own branch `expo-go`, which no
  build channel follows, with no flag (Expo Go falls back by itself when nobody is signed
  in). Belt and braces: a build on the `preview` or `production` channel ignores the flag
  (`data/sample.ts` reads the channel from expo-updates), so neither a mistaken build nor an
  update can open a fresh install on the persona. The app version (the runtime version) is
  0.1.1, so the runtime-0.1.0 sample-mode updates that `claude/native-app-m12`'s old
  workflow still publishes to `preview` can't reach a new APK. `src/expoGo.test.ts` checks the profiles
  and that the workflow's branch is no build's channel; `src/firstLaunch.test.tsx` checks a
  fresh preview build opens on the welcome and that no source falls back.
- **Sign-in** (`api/auth.ts`, `api/tokens.ts`): Daash's own OAuth, as the web app does it.
  PKCE verifier (32 random bytes) and state (16) from expo-crypto; the pending sign-in is
  kept in SecureStore (`daash.pkce`) so it can finish if Android stops the app while Custom
  Tabs is open. `/authorize` for `daash-app` with redirect `daash://oauth/callback` in
  `WebBrowser.openAuthSessionAsync`; the code and verifier go to `/token`. Tokens in
  SecureStore (`daash.access`, `daash.refresh`, `daash.expires`) with a copy in memory.
  `expo-web-browser` and `expo-crypto` at 58.0.8 (what SDK 58's Expo Go ships), not
  `expo-auth-session`: two calls are enough.
- **Refresh** (`api/client.ts`, `features/coach/api.ts`): a token with under a minute left
  refreshes before the request; a `401` refreshes once and retries once (a `401` means the
  server read nothing, so a POST may go again). One refresh at a time, shared, because
  rotation retires the refresh token. A refused refresh (`400`/`401`) clears the tokens and
  is NotSignedIn; a refresh that can't reach the server is Offline and signs nobody out.
- **The link back.** `+native-intent.tsx` keeps the router still when the sign-in waiting in
  this process takes the link itself. When Android restarted the app for it,
  `app/oauth/callback.tsx` finishes the exchange from SecureStore (single use: the pending
  entry goes before the POST) and goes back to the step that asked (`/today`, which also
  marks the phone onboarded, `/onboarding/paces`, `/onboarding/reveal`,
  `/you/connections`). Onboarding keeps its goal and paces in kv (`onboarding.draft`) while
  it runs, so a restart doesn't lose them; finishing and signing out remove it.
- **Call sites.** Welcome's Sign in (then onboarded, Today), the import step (signs in when
  not connected or Garmin's login expired, then reads the runs without another tap), the
  reveal's Connect Garmin (then makes the plan), Connections' Connect Garmin and Reconnect,
  and the signed-out and reconnect states (`LoadState`, `FailureBanner`; then a reload).
  A cancelled sign-in says "Sign-in cancelled."; any other failure "That sign-in didn't
  complete. Try again." "I've signed in" stays as a fallback.
- **Sign out** revokes the refresh token (best effort, 5 s) before clearing the phone.
  **Delete account** (You › Privacy) is the web app's existing `POST /app/api/you/delete
  {confirm: "delete"}` behind a confirm, then a local sign out; a refusal keeps the account.
- **Sources** already called the contract's `/app/api/v1/*` routes with its shapes;
  `src/api/contract.test.ts` pins each one (method, path, query, body, bearer, the answer
  as read) as a release build, and `src/live.flows.test.tsx` runs a fresh preview install
  end to end against a stand-in of the live API, from the welcome to week 1 on the watch.

### Defaults taken

- *One client id.* The native app is `daash-app` too, so `issue_for_app`, "app opened"
  checks, analytics and the handoff and email-code sign-ins treat it as the app unchanged.
- *A restart mid sign-in from Welcome* lands on Today, onboarded (a sign-in is the account).
- *Expo Go can't sign in*: it doesn't own the `daash` scheme. Sign in from the APK.
- *Not wired:* `X-Daash-Fresh: 1` on pull to refresh (`getJson(..., { fresh: true })` sends it;
  the resource hook doesn't say which refresh is a pull yet).

### Review fixes

- *A preview APK could still be switched to sample data over the air.* The base branch
  `claude/native-app-m12` keeps the old workflow, which publishes an update with
  `EXPO_PUBLIC_DAASH_FIXTURE=1` to branch `preview` for runtime 0.1.0 on each push there,
  and that update's JS predates the channel check in `data/sample.ts`. `app.json`'s version
  (and so the runtime version) is now 0.1.1, so no update from that workflow matches a new
  build; `src/expoGo.test.ts` fails if the version goes back to 0.1.0 or below.

### Depends on the server half

The redirect registration and first-party skip (`garmin_mcp/oauth.py`, `hosted.py`) and the
`/app/api/v1/*` routes are the server stage of this milestone, in their own PR. Until it's
deployed, Sign in in the APK ends on the server's invalid-redirect page and the app says the
sign-in didn't complete; once signed in, a route that isn't there yet shows its screen's
error state, never sample numbers.

### The Coach's lines and Easier / Harder, on the live API

The server now fills the Coach fields and takes Easier / Harder (API_INVENTORY.md, "Native
v1"). The app already sent `?coach=1` / `"coach": true`, drew each field when present and
hid Easier / Harder unless `detail.adjustable`; what changed here:

- **A second guard on every Coach line** (`features/coach/lines.ts`, `coachText`): Today's
  `coachLine`, a session's, a proposal's and the reveal's `coachNote`, and a run's
  `debrief` draw only when they pass the reply guard the Coach's chat replies get. Null,
  absent or flagged draws nothing extra: the rule line and "Ask about this …" show as they
  do with no line, with no gap and no spinner. It hides words only, so parity holds.
- **Today's line is two lines at most at every size** (it was only at xl): the server allows
  160 characters and the fold has 2 pt spare with the Coach on (the matrix now records the
  line as cut to 2 lines).
- **After Easier / Harder goes through**, the server has a new version of the session on
  Garmin under a new id. Plan and Today fetch the plan again once the queue sees the op
  accepted (`PlanProvider`), and the session screen follows the session to the new version
  (`watch/apply.ts` `replacedBy`: same day, the change's title, else the one session of that
  type that day) instead of saying it's gone. The new version comes back not adjustable (an
  already-stepped copy is changed with Edit).
- **No "Remove from watch" toast after new targets**: removing the new version wouldn't put
  the old targets back. Send the targets you want instead.
- **One Easier / Harder at a time** (review fix): while one is sending or waiting to retry,
  and once it's through until the plan has the server's new version, the session screen
  shows no Easier / Harder row, so a second change can't follow the first onto the watch
  (the server also refuses or ignores it; this stops it being sent at all). A refusal ends
  the change and the row comes back.
- Tests: `api/contract.test.ts` (the five Coach fields as string or null with the same
  numbers; `adjustable`; the adjust op's exact body for steps −3 to 3, no workout; a
  refusal), `live.flows.test.tsx` (Easier → confirm sheet → the one `/watch/ops` call a
  stand-in server checks as the real one does → the new version on the same screen; no row
  without `adjustable` or a basis; a refusal shown, not retried, and the row back; no second
  change while the first is sending or before the plan catches up), `watch/queue.test.ts`
  (`replacedBy`), `coach/lines.test.ts` (the server's labelled corpus).

Not changed: the builder's Coach note has no server endpoint and stays development-only.
The `paces.json` fixtures cover steps −2 to 2; the TypeScript twin handles any step, and
`domain/parity.test.ts` reads whatever cases the server writes, so ±3 joins it with no app
change. A refused send still reads "Not sent. Garmin said no: …" even when Daash refused it
(the queue's wording, unchanged here).

## Milestone 14: fixes to the test build, 30 Nov

The owner's list of 30 Nov, in four sections. Sections 2 (remove or hide) and 3 (visual) come
first below, then section 1 (data coherence, "Section 1: data coherence"). Section 4 (the
workout builder) is a separate stage and adds its own part.

### Remove or hide

- **Crew is parked.** The tab was a sketch with no data behind it. Its route, icon, matrix
  files and entries in the test app maps are gone; the bar is Today · Plan · Coach · You
  (three tabs with the Coach off). It comes back when the app can read crew data
  (`TODO(server): GET /app/api/v1/crew`). The server's `/app/api/crew` and the web app's
  crew are untouched. Copy that only mentions a crew (Delete account, the Coach's limit
  sheet, a sample memory item) stays: it is still true of the account.
- **A debug menu, development builds only.** You › Debug has "Try onboarding" (walks the
  steps over whatever the phone has) and "Reset to new user". The row and the screen exist
  only when `__DEV__` (`data/sample.ts` `devBuild()`): a preview or store build, and an
  update opened in the store Expo Go app, has neither, and a link to `/you/debug` goes back
  to You. `src/debug.test.tsx` checks all three kinds of release build.
  - *"Reset to new user" did not exist anywhere in the code, on any branch; only "Try
    onboarding" did (a button on You whenever sample data showed).* It was built here: Sign
    out without the confirm (the token and everything the phone keeps for the runner go,
    `features/settings/forget.ts`, shared with Sign out), sample data is decided again, and
    the app starts at the welcome. The device's appearance setting stays, as on Sign out.
    Nothing is written to the watch or the account.
  - *The published test build loses "Try onboarding".* In Expo Go from a published update
    (`__DEV__` false), onboarding is reached through Sign out, which ends on the welcome.
- **Connection banners only for connected providers.**
  - A provider counts as the runner's when it is one of their sources (`priority` in the
    connections answer). `needsReconnect(vm)` (connections `model.ts`) is the one rule: You's
    trust cards, the Connections card's Reconnect and Trouble's buttons use it. A provider
    the server lists in state `reconnect` that the runner never linked has its card on
    Connections and nothing else.
  - On You only the first such card has the brand fill; a second is a plain button.
  - The reconnect banner (Today, Plan, the Coach) and the "why not" state name the provider
    the server's 409 named (`code: reconnect_needed`, `provider`), carried through
    `useResource` as `provider`, instead of a hardcoded "Garmin". It shows for nothing but
    that 409 or a missing sign-in.
  - *(Done in section 1's stage: the persona's COROS is live now.) The sample persona had COROS in state "Reconnect needed"*, so sample mode showed that card on You. The persona's connections come from a generated fixture
    (`scripts/domain_fixtures.py`), which changes on the server branch first; see "Waits on
    the server branch" below. With real data the server only lists Garmin.

### Visual

- **Red is the single primary action, and nothing else.** (Superseded: the one primary is the accent and red is for
  destructive actions only; see "Accent for every primary action" at the end. The rest of this entry stands: no other red.)
  - `ui/Button` has a third kind, `tonal`: the button grey behind the text colour, with the
    muted outline a secondary has (the fill alone is under 3:1 on a card). Today's
    recommended action is tonal when the server says `recommended.kind: "easier"` ("Make it
    easier") and primary when it is `as_planned` ("Go as planned").
  - *So a back-off day has no red on Today.* If Today should have a primary every day, name
    the action (for example "Send to watch" when today's session isn't on the watch).
  - *"The today ring" could mean two things, and both are neutral now.* The red ring in the
    code was around today's date in the week strip (it is the text colour now, and the date
    is bolder). The readiness ring was never red (green, grey or amber by decision); it is
    the muted token now and its number the text colour. The decision word beside it keeps
    its colour and says the decision.
  - Other red that wasn't a primary action is the text colour: today's weekday and date in
    Plan's week (bolder instead), the "Trim week N" link, "Edit" on a memory note (now
    underlined), "Clear memory", "Clear conversation" in the Coach's menu, the welcome mark.
  - *Problems are amber, not red:* "Not sent", a reply that failed, a sign-in problem, a
    failed send's card and status. Each keeps its own icon and its words (`error` or
    `warning`), so it is never colour alone and stays distinct from "Changed · arrives at
    next sync" (the sync icon). If errors should stay red, it is a one-token change back in
    eight places and one exception in `redMarks`.
  - Session-type colours keep their tokens. Race has the same red as brand-text (they are
    one value in `app.css`), so a race day's bar or dot is still red: it is a type colour,
    always with its label.
  - Tests: `testing/a11y.ts` `redMarks` finds red words, a red icon or spinner, and a red
    outline round words, and the snapshot matrix fails any cell that has one (each file
    records "red outside the primary: none"). A type's bar, dot or square has no words
    inside, so it isn't taken for a ring. `scripts/check-colours.js` fails when `brandText`,
    `colors.brand` or the race colour is named outside `ui/Button`, `ui/Fab` and the theme.
    Today's tests cover a back-off day (no brand fill, tonal button) and a day to go (one).
- **Tab labels always show.** Android's Material 3 bar shows only the selected tab's label
  from four tabs up unless told otherwise; the tabs ask for `labelVisibilityMode="labeled"`.
  iOS always shows them. `shell.test.tsx` reads the prop off the native tab screens.
- **Type: the system sans, and the serif only for the Coach's own words.**
  - The serif (the `coach` text variant) is drawn in seven places, all words the Coach
    wrote: a reply in the thread, Today's coach line, a session's note, a proposal's note,
    a built session's note, the reveal's note and a run's debrief. The Coach tab's
    empty-state intro was the eighth; it is app copy, so it is body text.
  - *"Everything else is the system sans" was read strictly: the mono face is gone too.*
    Kickers (every section header) and step targets were Geist Mono. Kickers keep their
    size, caps and tracking and gain weight 600; step targets keep tabular figures; the run
    charts' axis labels follow. The package `@expo-google-fonts/geist-mono` and the unused
    serif italic are removed: the app loads one font file.
  - `theme.test.ts`: only `coach` has a font family on either platform; no file but
    `theme/typography.ts` sets one; the `coach` variant appears only in those seven places.
- **Truncation.**
  - *Which line "the onboarding threshold source line" is could not be confirmed* (Jest
    doesn't lay text out), so both candidates are fixed. On the result step each row is
    stacked: label, value, then where it came from ("from your half marathon") on a
    full-width line that wraps. In Try it and the builder, "Threshold from a 10K of 45:00
    until a watch is connected" has a line of its own instead of sharing one with the
    Easier and Harder buttons. (Section 4 replaces that row; its paces line must stay a
    full-width line.)
  - The Coach's suggestion chips wrap onto lines instead of scrolling sideways, where the
    chip at the edge was always cut. A chip is never wider than the row and its words wrap
    inside it (the server's longest starter is 47 characters). Over a conversation they keep
    to three rows and scroll for the rest; an empty conversation shows them all. They step
    aside while the keyboard is up or the composer has words, so the dock stays short.
  - `scripts/text-check.js` (in `npm run layout`) measures both in a browser at 360 and
    390 pt, at 100% and 200% text. It runs on the stand-in's four short starters; the
    server's five long ones are covered by the structure tests in `coachView.test.tsx`.
- **Coach replies lead with the reason and end with the choice.**
  - The stand-in's readiness reply was "Your call. HRV has been under your range…". It is
    now the reasons (HRV, then sleep) and ends "Keep the tempo or make today easier."
  - A Coach line from the server that opens with "Your call" isn't drawn
    (`coach/lines.ts`), so a server from before the rule shows the screen's rule line
    instead. A streamed chat reply can't be held back for its first words: that side is the
    server's prompt.
  - The same opener is gone from app copy: Other options and the Move sheet say "Any change
    to the watch is confirmed first."
- **A send ends on what was sent.**
  - Onboarding's landing screen lists week 1 under the check: each session with its own
    date ("Mon 7 Dec", printed from the session's date), its title and size, and its watch
    status with its icon ("On your watch · 07:02", "Changed · arrives at next sync",
    "Sending", "Not sent"). The list is there in every state, in place of the empty spacer.
  - The New week screen, when it can't go back by itself after a confirm (opened from a
    link), lists the changes it sent the same way with "Back to the plan", instead of the
    line "Sent to the watch queue."
  - The status is the queue's own, worded as on every other screen (`queue.opWatch`).
    Every other send ends in the toast, as before.
- **The Coach switch.** *Not the Compose Material 3 switch; see below.* What changed:
  - The switch drawn in a switch row (`ui/NativeSwitch.tsx`) is React Native's `Switch`:
    UISwitch on iOS in the system green, and on Android the platform switch in Material
    3's colour roles from the tokens (on: the text colour as the track, the background
    colour as the thumb; off: muted and surface). No red and no green on Android.
  - It only shows the state and takes no touches. The row is the one control: the touch
    target, the switch role, the name and the on/off state, so a tap anywhere toggles once.
    The same row is used for the four notification switches.

### Not done, and why

- **The Compose Material 3 switch (`@expo/ui`) was not added.** `@expo/ui` is in SDK 58's
  `bundledNativeModules.json` at `~58.0.28` and reads as stable, but:
  - the installed `expo-router` (58.0.33 in the lockfile) accepts only `@expo/ui`
    `^58.0.30` as its optional peer; 58.0.30 was published on 26 Nov, four days before this
    work, and new dependencies must be at least two weeks old. 58.0.28 (19 days old) fails
    npm's peer check;
  - whether the store Expo Go app ships the `ExpoUI` native module could not be confirmed
    from here (the Expo docs were unreachable, and that file also lists modules Expo Go
    does not ship).
  So this is the fallback decided for the milestone: the platform's `Switch` with Material
  3's colours. On Android that is still AppCompat's switch shape (the thin track). To add
  the Compose switch later: `@expo/ui` at an exact version once 58.0.30 is two weeks old
  (10 Dec), on the Expo Go list in `src/expoGo.test.ts`, and in `ui/NativeSwitch.tsx` draw
  its `Switch` on Android when the optional native module is there (value only, the same
  colours), keeping React Native's as the fallback. Nothing else changes: the row is
  already the control.

### Waits on the server branch (both done in section 1's stage)

`garmin_mcp/domain/**`, `scripts/domain_fixtures.py` and `tests/domain_test.py` are never
edited on the app branch; they are taken from `claude/native-fixes` once the change is
there. That branch did not exist when this part was built, so two things wait for it:

- **The persona's COROS card.** Server: `_persona_connections` gives COROS state `live`.
  Then on the app branch: take the files, run `scripts/domain_fixtures.py` for the mobile
  copy, remove `primary: true` from the You entry in `src/testing/screens.tsx`, regenerate
  the You, Connections, Trouble connecting and Source priority matrix files, and add a test
  that the persona's You has no `trust-*` card and no brand fill. The connections tests
  already build their own reconnect data, so they don't change.
- **The sample reply that opens "Your call."** (`REPLIES_OK`, the reply fixture). Server:
  reword it and add the rule to the prompts (`chat_pilot.py`, `coach_lines.py`). Then on
  the app branch: take the files and add to `coach/coach.test.ts` that no reply in
  `domain/replies.fixture.json` with an empty label opens with it. `coach/lines.test.ts`
  already passes either way.

### Needs a device check

None of these can be shown in Jest or on the web build (the web tab bar and switch are
different views); `WALKTHROUGHS.md` has the steps.

- Android: every tab shows its label, selected or not, with four tabs and with three.
- Android: the Coach switch's colours in light and dark, and that a tap on the switch
  itself toggles once (it takes no touches; the row does).
- Both: the Coach's chips with the live server's five starters, at the largest text size.

### Snapshots and matrix files changed on purpose

- Matrix (`src/__matrix__`): every file gains the "red outside the primary: none" line.
  Beyond that line: `today`, `today-nothing-planned` (brand fills 1 to 0), `you` (the Debug
  row), `other-options`, `move-sheet` (the opener), `onboarding-landed-sending` (week 1
  listed). New: `debug`, `onboarding-landed`. Removed: `crew`.
- Tree snapshots: `today`, `coachView`, `builder`, `connections`, `plan`, `plus`, `run`,
  `watch` (type without the mono face, the tonal button, neutral rings, amber problems,
  the chips' layout, the reworded reply).

### Section 1: data coherence

The owner's first point: after onboarding with a real connection every screen is the runner's
own, the dates are the device's, and the Block tab, Trends, Today and the onboarding reveal
tell one story. The server half (one plan object, one time formatter, the generator held to
its own band, Trim only for edits, `planStart`, the race's own weekday) is on
`claude/native-fixes`; the app takes `garmin_mcp/domain`, `garmin_mcp/plan_builder.py`,
`scripts/domain_fixtures.py` and `tests/domain_test.py` from it unedited, and its fixture copies
are regenerated by that script. Every new server field is optional here: an older server shows
the strings it sends and the honest fallback, never a sample number.

- **Sample data is one switch, decided again on every sign-in change.**
  - `data/sample.ts`: sample data is *no token on the phone* and a build that may show a
    sample (a development build, the `sample` profile, the store Expo Go app); never on the
    `preview` or `production` channels. `api/tokens.ts` announces every token that arrives or
    goes (sign-in, sign-out, a refused refresh); `useSampleData()` and `subscribeMode()` follow
    it. `fixturesOn()` is gone: with a token there is no fixture fallback on any screen, in a
    development build too.
  - Every source is `sampleData() ? sample : server`, with no catch-and-fall-back. A failure
    is that screen's own error or empty state (`today-error`, `plan-error`, ...).
  - Nothing the sample shows is kept on the phone: `useDb()` answers no database while it
    shows. So no cache entry, no watch queue row, no Coach thread, no memory item, no flag copy,
    no widget snapshot is written under any key (the providers already have in-memory
    stores for no database). Signing in therefore has no sample cache to clear.
  - `ui/SessionGate.tsx` remounts everything under the root layout on each change, so no
    provider keeps the other mode's state (the stand-in Garmin, the Coach's thread, a cached
    VM in `useResource`). Going back to the sample also clears what the phone kept for the
    runner. The route is kept by the navigator (checked in `src/dataMode.flows.test.tsx`). A
    one-time purge (`cache.schema` in kv, a device key) drops what an earlier build cached
    under the runner's keys with sample answers.
  - *The sign-in's own screen survives the remount.* `app/oauth/callback.tsx` joins the
    exchange under way instead of starting a second one when it is mounted again (a code works
    once); `src/signInReturn.test.tsx` covers it. A sign-in started from a sample phone is only
    ever from the welcome or You: the sample's onboarding never asks to connect mid-way.
  - **The badge.** One "Sample data" strip drawn once at the root (`AppFrame`), above the
    stack, on every screen while the sample shows (tabs, pushed screens, onboarding), and
    nowhere once a token is on the phone. The inline labels on Today and You are gone. The strip
    has its own `SafeAreaProvider` below it so a native header isn't pushed down twice; it
    costs one line of height (about 30 pt) on every screen: see "Needs a device check".
- **Dates come from the device.**
  - `data/today.ts`: `localToday()` (the phone's own calendar day), `mondayOf`, `daysBetween`.
    Every sample builder and the goal step read it; the app sends it as `X-Daash-Today` on
    every app call (the server uses it within a day of its own clock).
  - `features/sample/`: the sample is built from the device's day. One generated plan
    (`plan.fixture.json`, written by the engines, no dates in it) is laid on the calendar so
    its last week is the race's week; Today, Plan (Week, Block, Trends), the onboarding import
    and reveal, "Make it easier" / "Rest" / "Swap" are all read from it. Fixtures the engines
    dated to the day they were made (runs, connections, the import: an `_anchor` Monday in
    each) are moved by whole weeks (`rebase.ts`), so a Tuesday stays a Tuesday.
  - **The sample race is London on its real date and weekday**: Sunday 25 Apr 2027 from a
    small table, else the last Sunday of April; the day after it has passed it is next year's
    (30 Apr 2028). Countdown days are the difference between dates, never a number.
  - *Consequence the lead asked to accept:* the generator capped a plan at 20 weeks (it is 26 now, and
    the sample plan is pinned to its 20-week start, Mon 7 Dec 2026, `SAMPLE_STARTS` in
    `scripts/domain_fixtures.py`), so for most of a year the sample's plan is "starts later" (this week: Mon 7 Dec). Today then shows that
    state, which is the point of section 1's fifth bullet; screenshots of a mid-plan Today and
    Plan are taken by moving the clock (the tests' own day is Fri 22 Jan 2027, week 7).
  - **Change proposals in the sample.** The engine's proposals (`proposals.fixture.json`) are
    for the persona's frozen week, so with a device-dated sample they cannot be used. Make it
    easier, Rest and Swap are built on the device from the sample plan; Life happened and Trim
    week need the engine and say "Changing your own plan needs a connected Garmin account".
    The fixture stays as the engines wrote it, for the tests.
  - *Not changed:* the sample's readiness (a Back off morning, its series), the sample's
    "11 active weeks" and the Plus prediction trend points are the persona's numbers, with no
    date in them.
- **One plan source of truth.**
  - `features/plan/summary.ts`: `PlanSummary` (what the server sends as `plan` on the reveal,
    Plan and Today) and the only words for it. The reveal (`revealWords`), Block (`blockFor`, replaced by `planModel` in `features/plan/planModel.ts`: see "The plan model (app)"),
    Trends' prediction (`predictionWords`) and Today's kicker (`kickerFor`) read it when the
    payload has it, and the strings they are given otherwise.
  - **One predicted-time format**: `domain/format.ts` `finishTime` (h:mm from an hour up,
    m:ss below), held to `times.json` (`domain/parity.test.ts`); the chart's target label uses it
    too. The summary's `predictedSeconds` is what is written; the text only when there are none.
  - Block's phase starts are formatted from ISO ("18 Jan") and its header says no date when the
    plan has no dated race. A week's kilometres on Block, Today and the Week tab are the same
    per-week total in the sample.
  - `src/planTruth.test.tsx` loads the four surfaces from one plan (the sample on seven days,
    the server's `plan_surfaces.json`, a server with no plan object) and compares weeks, phases,
    peak, start and predicted time, each in the form `m:ss` or `h:mm`.
- **Trim week N only after the runner's edit.** `LoadWeek.edited` is optional; `trimWeek()` and
  `flagged()` (plan `model.ts`) take a week as over only when `edited !== false`, so a plan nobody
  edited never warns (Trends draws no warning, no warning colour, no Trim link), and an older
  server's own `trim` still stands. The sample has no edited week. The generator staying inside
  its band is the server's property test.
- **"Your plan starts Mon 7 Dec"** (`features/today/PlanStartCard.tsx`): when `planStart` is on
  Today. It says when, that nothing is planned before then, and offers "Fill this week", a
  secondary button (the readiness action keeps the one brand fill). The offer stages
  `fillProposal` (`sessionsProposal` in `onboarding/week1.ts`, one Add per session with its
  workout, id `fill:<date>`) and opens the New week screen, then the watch confirm; nothing is
  sent before it (`src/planStart.flows.test.tsx`). A fill is drawn on Today and Plan at once and
  is not counted as one of the runner's own edits. With no `planStart` (an older server) Today
  shows its title and the rest-day card without the offer. On a rest day "Go as planned" opens
  the other options.
- **The race weekday is printed from the race's own date**: Block's header, the reveal's title,
  the goal step's example and read-back, the memory item and the widgets' countdown. The
  widget snapshot takes the race date from `plan.raceDate` (days counted from today's date);
  with no date it counts the days in the title and says no day or date (the native widgets
  drop the empty line). No source file holds a calendar date of its own (`src/dates.test.ts`); the
  owner confirmed London 2027 is the two-day edition, Sat 24 and Sun 25 Apr, and the default sample stays on the Sunday.
- **The tests.**
  - The tests' own day is Fri 22 Jan 2027 (`testing/sample.ts`, set in `testing/setup.ts`):
    week 7 of the sample plan, Intervals 5 × 1 km today, this week's Tuesday to Thursday runs
    done. Every harness screen (`SCREENS`, smoke, the matrix, perf, settings) runs on the
    real sample, with ids from `SAMPLE_IDS`. A state case may set its own `day`
    ("Today · plan starts later" is Mon 30 Nov 2026).
  - The flows that read exact words off a frozen week (send, Coach, run, builder, connections,
    Plus) run on the persona's week: `testing/persona/mocks.ts` swaps the three plan-dependent
    sample builders for it and sets the clock to Fri 27 Nov 2026, the engines' anchor, so
    their runs and connections need no moving. `testing/persona/` is test data only; the app
    never reads it (the old `features/today/fixture.ts` and `features/plan/fixture.ts`).
  - Tests that give providers a database say they are a runner's phone
    (`setSampleDataForTests(false)`), because the sample has none.
  - The sample's reveal on the engines' own day is deep-equal to the engines' (`sample.test.ts`):
    the one difference is the plan's id, which the engines don't give yet.
  - New: `dataMode.flows` (a sample phone signs in: no sample number, cache entry or badge on
    any tab; a failing endpoint shows its error; signing out brings the sample back and keeps
    nothing of the runner), `planTruth`, `features/sample/sample.test.ts` (twelve clock moves
    from the turn of the year to a day after the race, moved fixtures, parity with
    `sample_plan.json` / `times.json`), `planStart.flows`, `dates.test`, and cases in
    `today.test`, `plan.test`, `snapshot.test` and `coach.test`.
- **Waits on the server branch: done.** The persona's COROS card is live (You has no reconnect
  card and no brand fill: `src/sample.test.tsx`), and no reply fixture opens with "Your call"
  (`coach/coach.test.ts`).

### Section 1: needs a device check, and what is not done

- Android and iOS: the "Sample data" strip sits under the status bar and the native headers
  start under it, not twice below it (the nested `SafeAreaProvider` in `AppFrame`). If it
  doesn't, the strip moves into each stack's header.
- Sign in from the Welcome in a development build or Expo Go (the sample's phone): the app
  starts again under the new mode and ends on Today with the runner's own data.
- Edits made outside the app (in Garmin Connect, by a Coach tool) are not recorded as edited
  weeks by the server, so they never raise Trim (server side).
- (Fixed in the review pass, below.) The sample plan's first week was in the past when the device
  date was mid-plan: onboarding tried from the debug menu showed a "week 1" that was already over.
- Snapshot and matrix files rewritten on purpose: every file under `src/__matrix__` that draws
  Today, Plan, You, Connections, the Coach, a post-run or the onboarding reveal (the dated words,
  the generated plan's weeks, the strip), new `today-plan-starts-later`; the `today` and `plan`
  tree snapshots (London in 149 days, Sun 25 Apr).

### Section 4: the workout editor in place of the text builder

The owner's request: no free-text parsing for the MVP; two routes to a workout (ask the Coach, or a
structured editor); one quiet guardrail line; validation before sending; the confirm sheet lists exactly
what Garmin receives; round-trip tests over 15+ real sessions. Server half: `garmin_mcp/domain/workout.py`
(`validate`, `received`, `garmin_steps`, `from_garmin`, `step_lines`) and the shared fixtures, taken from
`claude/native-fixes` and never edited here.

- **The parser is gone.** `domain/parser.ts`, its corpus tests, `EditSteps`, `BuilderView`, `useBuilder`,
  the "Type a session" input and "Read as … parsed on your phone" are deleted. `src/noParser.test.ts` keeps
  them out: nothing imports a parser, the words are gone, no `TextInput` in the editor, Try it or the builder
  route, and nothing under `features/coach` turns the Coach's words into steps. The Python parser on the
  server is not the app's and is left alone (decision 16).
- **Easier / Harder** are out of the builder, the editor and Try it (decision 15). The session screen's
  server-driven row is behind one flag, `session_adjust` (default off, `flags.ts`; the server can turn it
  on). `SessionDetailView` takes `adjust`; `session/[id].tsx` passes the flag and keeps the step at 0 when it
  is off. The server support, `sendProposal(step)` and the tests for the row stay, run with the flag on
  (`live.flows`, `plan.test`); one test checks the row is absent by default. Editing a session's targets goes
  through the editor.
- **Two routes** (decision 17). New workout shows the six types, each with its template's own words, then
  "Ask the Coach" (Coach on) or one muted line, "You can also make workouts in Claude or ChatGPT with the
  Daash connector" (Coach off; no button). Ask the Coach opens the Coach with `Make me a workout: ` in the
  composer, not sent. The Coach's `create_workout` proposal carries `workout` (daash.workout.v1, received
  form) and `date`; the card's "Review the workout" opens the editor (`/plan/builder?coach=<message id>`):
  the chips when the editor can hold it, else the steps listed as they are ("The editor can't change this
  one. It goes to the watch as it is."), the day picker and Save and send, through the same confirm sheet.
  Once Garmin has it (`CoachSettle`, in the tabs layout) the card is settled and the app tells the server
  `decision: "applied"`; an older server answers 404, which is ignored. The app still never calls the
  pilot's Confirm. The stand-in Coach (`fake.ts`) answers a request for a workout with 3 × 2 km at threshold.
- **The editor's shape is fixed**: warm-up, one continuous run, one set of reps with its recovery, an
  optional faster finish (long run only, off until added), cool-down. No add-a-step, no reorder, one repeat
  level, so drag-to-reorder, nested repeat sets and a custom step-builder screen are not buildable from
  here (all deferred, as asked). Sessions outside that shape (pyramid, fartlek, progression, race-pace
  blocks with a recovery at a pace) come from the Coach or the connector, are listed read-only and sent
  unchanged.
- **Templates** (`features/builder/editor.ts`): Easy 8 km; Tempo 1 × 20 min at threshold; Intervals 10 min
  warm-up, 5 × 1 km at threshold with 2 min jog, 10 min cool-down (the owner's example); Long 20 km, with an
  optional 5 km at marathon pace; Strides 6 km easy then 6 × 20 s by feel with 60 s walking; Hills 8 × 60 s
  by feel with 90 s jog. Warm-up and cool-down are on for Tempo, Intervals and Hills and addable for the
  others. Strides and Hills default to **by feel** (no alert on the watch): a pace alert cannot be met on a
  20 s stride or an uphill. That is a fourth target choice beside the five efforts, heart rate and custom pace.
- **Chips and pickers.** Every value is a button that says what it holds ("5 ×", "1 km", "Threshold" with
  "4:32–4:37 /km" under it) and opens one inline panel under its row (no modal, so it works in Try it, behind
  the confirm sheet and on the web build). Ranges (exported and tested): reps 1 to 20; rep length by distance
  100 m to 5 km or by time 10 s to 60 min, with a toggle; the long run 1 to 50 km or 5 min to 4 h; recovery
  by time 15 s to 10 min or by distance 100 m to 1 km with jog, walk or stand (standing is by time only);
  warm-up and cool-down 5 to 30 min or 0.5 to 5 km, removable and addable; target: Easy, Marathon, Threshold,
  Interval, Rep (the word, the runner's pace under it), heart rate (top 90 to 200 bpm, with an optional lower
  limit, or a cap only), custom pace (2:30 to 9:00 /km in 5 s steps, "goes to the watch as 5 seconds either
  side"), by feel. Steppers are plus and minus buttons at `MIN_TOUCH` with the value in a polite live
  region; chips carry `accessibilityState.expanded`. Totals (distance and time) at the top change as the
  chips do. One brand fill per screen: Save and send (the type picker has none; Try it's is Create free
  account).
- **Recovery at 1 rep** is the one place a recovery can be none: a repeat of 1 is never sent (the server
  refuses it), so the steps go flat, and a recovery after a single hard run is an option, off in the Tempo
  template. It comes back when reps go to 2 or more.
- **Paces.** Efforts come from the runner's basis race (`vm.basis`) or a 10K of 45:00, and one line under
  the steps says which: "Paces from your 10K of 43:30 (12 Oct)", "Paces from a 10K of 45:00. Yours come
  with your plan." and, in Try it, "… until you connect a watch." Interval is the 3K to 5K zone and Rep is
  mile pace (`efforts()` in `paces.py` and `paces.ts`, held by `paces.json`): sports-science placeholders. A
  runner with a connected watch and no stored plan has no basis, so gets the 10K of 45:00 paces with that
  line; real paces for them would need a new optional server field. Paces are per km only.
- **Heart rate** has no server data (no HR zones reach the app), so the picker starts unset and validation
  says "Set a heart rate for the reps." Nothing is made up.
- **Validation, three gates, each all or nothing** (`validate` in `domain/workout.ts`, the twin of the
  server's, held by `workouts.json`'s 22 cases): the editor (the first problem as a line, tapping it opens
  the chip; Save and send stays tappable and says why); `WatchProvider.confirm` (`confirmProblem`: any
  problem and no operation exists for the whole proposal; the sheet says "Not sent. <fix>" with Confirm
  off); and `serverTransport.send` (refuses without a call, which also covers an operation restored from
  the device's queue). **The owner's rule "every step needs a duration and a target" is read as**: strict
  for what the editor or the Coach made (a warm-up, cool-down or run has a pace, heart rate or power, or
  says by feel; a recovery needs none); structural only for server-issued plan steps (the generator issues
  target-less easy runs and zone-string heart rates, and week 1 is compared to the issued steps byte for
  byte on the deployed server).
- **The confirm sheet lists exactly what Garmin receives** (decision 18). `received()` (the TS twin of the
  server's one function) is applied to the workout an operation carries; the sheet lists its steps, one
  line each ("Run · 1 km · 4:30–4:40 /km", "6 ×", "Recover · 2 min · jog"). Threshold 4:32–4:37 in the
  editor is 4:30–4:40 on the sheet and on the watch: a range under 10 s/km goes on as its middle, 5 s either
  side. The built op carries the received object itself, so the deployed server passes it through unchanged
  and the new one widens nothing again. A send of a plan session lists `detail.workout`
  (`OpDraft.listed`, shown and never sent) when the server sends it, else the one-line targets as before. A
  batch (week 1, a fill) folds each operation's steps behind "Show steps".
- **Edit** opens a planned session in the editor only when `fromWorkout` gives it back exactly (it checks
  `received(toWorkout(state))` against the input), so opening Edit can never change a session by itself. It
  needs `detail.workout` from the server; the deployed server sends none, so there is no Edit until the
  server half is deployed (Move, Swap, Skip and New workout still work). In sample mode the sample plan
  carries it.
- **The guardrail** (`guardrail.ts`, no AI, the same with the Coach on or off): one muted line with an info
  icon, absent when nothing stands out, never blocking. First match wins: the back-to-back check (the
  existing words); the hardest effort's volume against the median of the same effort in the plan's sessions
  that carry steps plus what this phone sent in six weeks ("About half as much again as / About double /
  About three times / More than three times your usual threshold volume", at 1.4, 1.75, 2.5 and 3.5 times,
  needing two sessions); the whole distance against the longest run lately ("About a quarter longer than /
  half as long again as / About double your longest run lately (26 km)", at 1.25, 1.5 and 1.9); and with
  nothing to compare against (Try it, no plan) a lot of one effort in one session (threshold over 60 min,
  interval over 30, rep over 15). "Usual" is what is planned and sent, not what was run (done sessions carry
  no steps). The numbers are placeholders in one `GUARDRAIL` object (`TODO(sports-science)`).
- **Try it** opens on Intervals, with the six types, the 10K of 45:00 line, live totals, no day picker, no
  Coach row; its one primary is "Create free account". Nothing is saved or sent from it.
- **The builder's Coach note card** (a sample-mode stand-in for a server note) went with the text builder;
  the Coach's part in building a workout is Ask the Coach. The Welcome copy and button are now "Pick a
  session, tune it and see the steps. No account needed to try." and "Try the workout editor".

### Section 4: tests

- `domain/workout.test.ts`: the 18 sessions of `workouts.json` (the 15 asked for plus continuous tempo,
  HR intervals and lap-button recoveries) go authored to received, to Garmin's JSON and back in
  TypeScript, equal to the Python answers field for field; 22 validation cases; the pace-bounds table.
  `paces` parity gains the five efforts.
- `features/builder/editor.test.ts`: every range, each template's steps, reps 1 never a repeat, totals, and
  `fromWorkout` on every fixture session (held by the editor and comes back exactly; the ones the editor
  can't hold are `null`). `guardrail.test.ts`: each rule and each wording boundary. `builder.test.tsx` (per
  OS, dark and light, Coach on and off): chips, pickers, live totals, the fix line, one brand fill, every
  control named and at `MIN_TOUCH`.
- Flows: `builder.flows` (the editor through the confirm sheet to the one watch operation, an invalid
  workout, Edit, Ask the Coach and the connector line), `coach.flows` (Coach workout to editor to sheet to
  Garmin, then "applied"), `onboarding.flows` (Try it), `features/watch/confirmSteps.test.tsx` (the
  sheet's list, `confirmProblem`, the queue refusing a bad proposal), `contract.test.ts` (the transport
  refuses a bad workout without a call).
- Smoke, matrix and focus walk the new states from `testing/screens.tsx`: Builder (the types), Builder ·
  intervals, Builder · edit. Persona sessions carry `detail.workout` (tempo and 10 × 400 m).
- Snapshots and matrix files changed on purpose: `builder`, `builder-edit`, `onboarding-try`,
  `onboarding-welcome`, `session-detail` (the Easier / Harder row is off), new `builder-intervals`; tree
  snapshots `plan` (the persona's `workout`) and `watch` (a wrapper around each confirm line). The old
  `builder` tree snapshot is replaced by the editor's. `scripts/text-check.js` replaces its Try it case with
  the editor, and a picker open, at 360 and 390 pt and 200% text.

### Section 4: needs a device check, the server, and the owner

- Needs a device: the pickers with a screen reader on both platforms (the chips announce "expanded" and
  the stepper's value is a live region); the confirm sheet's step list scrolling inside the sheet at the
  largest text size; the Coach composer taking the draft and its keyboard.
- Waits on the server (deployed): `detail.workout` (no Edit until then), `workout` and `date` on the
  Coach's pending event, and `decision: "applied"` (404 on an older server, ignored). Notes (Walk, Strides,
  Uphill) are listed on the sheet; the deployed server drops a note on a running step, so the watch may not
  show the word until the server half is deployed.
- For the owner: the guardrail's ratios and caps; whether "usual" should mean what was run (a server
  computation); Material bottom sheets for the pickers on Android (inline panels were chosen for the web
  build, Try it and the tests).

### Review fixes (the second pass)

- **Onboarding in the sample is dated from the device.** A runner who sets up a plan is given one that
  starts next Monday and runs to the race's week (`onboardingPlan`, `features/sample/plan.ts`). With the
  sample's whole 20 weeks still ahead that is the sample plan itself; once it has begun, its remaining
  weeks, renumbered from 1 (phases, start, first week's distance and peak week read from what is left; the
  race, the peak, the predicted time and every session's date are the same plan's); with fewer than 8 weeks
  to the race, next year's. Taking the plan ("Looks right" in `onboarding/source.ts`) makes it the plan the
  sample is on every screen until the app restarts, or "Reset to new user" or Sign out (`clearSamplePlan`), so
  Today, Plan, Block, Trends and the reveal stay one plan after onboarding, and Today says "Your plan starts
  Mon 25 Jan" the way it does for any new plan. Nothing is written to the phone in sample mode, so a restart
  goes back to the sample's own mid-plan day. `src/testing/after.ts` clears it after every test.
- **The import says the month of the first run in the last 12 weeks** ("Found 56 runs since November"),
  the server's own rule, from the device's day. The stand-in Coach's travel memory is the three days from
  tomorrow on the device's calendar (`travelWords`), not "1 to 3 Dec".
- **Today's button.** With nothing planned today there is no "Go as planned" (nor "Make it easier"): only
  "Other options". On a back-off day with a hard session the recommended action is tonal, so Today has no
  brand fill. That stays as decided: the owner asked for "Make it easier" to be secondary, and the one
  action left to fill, "Go as planned", would contradict the word beside it. The rule is at most one fill
  per screen, not exactly one.
- **The Coach's chips** say the decision in lower case ("Why back off?") and name today's session
  ("Should I still do the intervals?"; none when nothing is planned), and the reply ends with the choice for
  that session (`starters`, `readinessChoice` in `coach/fake.ts`).
- **Heart-rate steppers** keep the top at least 1 bpm above the bottom, and "Add a lower limit" starts
  10 bpm under the top (never equal to it). The editor also says so (`problemsOf`: "Make the heart rate range
  for the reps wider") for a state that came from elsewhere, so a zero-width range is never sent from the app.
  **Done in the third pass (below):** `validate()` on both twins now refuses `[150, 150]` too.
- **A 1-rep Strides or Hills workout opens in the editor.** A repeat of 1 is flattened to its steps, so
  `fromWorkout` also reads the run, the one stride (its note is what tells it from a faster finish) and its
  recovery, and hills with one rep and no recovery. Held by a round trip of every template at 1 to 20 reps.
- **Text at 200%.** `scripts/text-check.js` now covers Today (mid-plan and before week 1), the onboarding import,
  reveal and landing, and the send toast, and fails a word broken across lines, a clamp or an ellipsis that
  cuts, and anything off the screen. Each word is zoomed up to its own cap (`ui/Text.tsx` writes
  `maxFontSizeMultiplier` as `data-maxscale` on the web), as a phone does. Changed to pass it: the readiness
  card's header wraps (so "How it works" drops under the word); the Coach line is never clamped; the week strip
  wraps, seven in a row, four and three when the text is large (a day is as wide as its words on the web);
  the reveal's phase names are a legend under the bar, not squeezed into it; large onboarding titles are
  capped at 1.5; the send toast wraps and the watch status shrinks to its room.
- **The device checks.** `scripts/pin-day.js` pins the page's date (Fri 22 Jan 2027, mid-plan; Mon 30 Nov 2026,
  before week 1), so `layout-check.js` (both days) and `plan-check.js` (this week's rows by their dates, not the
  first seven in the page, which are last week's) no longer depend on the day they run. In a worktree the web
  export needs a real `node_modules` copy (a symlink makes Metro lose the routes).
- **The Maestro flows and the walkthroughs hold no date.** Ids and words are matched by their shape (Maestro
  reads them as regular expressions), the weekday is the race's own, and `src/dates.test.ts` scans
  `e2e/` and `WALKTHROUGHS.md` as well as `src/`. Flow 1 needs a day with a hard session, flow 4 a day with a
  session planned.
- **The server twin of `validate()` takes names** (`names`: "the faster finish"), from the re-taken engine files;
  the app's `validate` takes the same option and is held to the same `validationNamed` cases.

### Review fixes (the third pass: a checklist against the owner's request)

- **A heart-rate range as wide as nothing is refused by `validate()` on both twins.** Re-taken from
  `claude/native-fixes` (`garmin_mcp/domain/**`, `scripts/domain_fixtures.py`, `tests/domain_test.py`): the
  shared `workouts.json` has the case `hr_range_flat` ("Make the heart rate range for the run wider."), and
  `src/domain/workout.ts` says the same, so the confirm gate (`confirmProblem`), the editor chip and the server's
  last gate agree. A cap (`{max: 150}`) and a real range (150 to 151) are fine. The editor keeps its own check only
  for a flipped pair (160 to 150), which the validator reads the other way round, and does not say anything twice.
  The server's confirm path is strict too on that branch (a run with no target is refused there, except a session
  the server itself issued, which goes as issued), so the last gate on both sides is the same.
- **Chart labels are the system sans.** An SVG `<text>` with no family is the browser's serif on the web, so the
  Trends chart's "Done" and "Planned" were a serif there. Every chart label (Trends, the run charts, the diff's
  bars, the Coach's inline chart) now goes through one wrapper, `ui/SvgText.tsx`, which names the sans stack on the
  web and leaves native to the platform font (SF Pro, Roboto). `ui/SvgText.test.tsx` fails if a screen draws SVG
  text straight from `react-native-svg`. The Coach variant stays the only serif.
- **Not changed: the Coach switch** stays React Native's `Switch` in Material 3 colours. `@expo/ui` 58.0.28 (in
  `bundledNativeModules.json`) is 19 days old, but the installed `expo-router` accepts only `^58.0.30` of it, which is
  not two weeks old until 10 Dec, and the store Expo Go's `ExpoUI` module could not be confirmed here. Steps to add it
  are in "Not done, and why" above.
- **Not changed: the confirm sheet for a plan session the deployed server sends without `detail.workout`** lists the
  session's one line of targets, not steps. The app cannot know the steps Garmin would receive without the server's
  `workout.received`; inventing them in the app would break "exactly what Garmin receives". The server on
  `claude/native-fixes` sends them (and keeps Walk, Strides and Uphill notes); the sheet lists them as soon as it is
  deployed, with no app change.
- **Screenshots** (web export at 390 x 844, light, Fri 22 Jan 2027): `docs/native-app/screenshots/m14/before`
  (the base, `claude/native-app-m12`) and `.../after` (this branch) for Today, Plan Block, Plan Trends, You and the
  workout editor (before: the "Type it how you'd say it" text builder). Android-only details (the Material 3 tab
  bar with labels, the native switch) cannot be shown on the web build. The web build draws the tab bar over the
  top of the screen; that is the browser's, not the phone's.

## Milestone 15: share an upcoming workout as an image

The owner asked for a share button on upcoming workouts that sends a clean image of what they are doing, for when
friends ask "what run are you doing tomorrow". The web app has the same feature on its own branch
(`claude/share-session-web`); the two follow one spec for the words and the layout.

- **What it shares.** One upcoming session as a portrait 1080 x 1350 PNG (4:5): the day ("Tomorrow · Tue 1 Dec",
  "Today · ...", or the weekday and date), the title, the type chip (colour and its word), distance and time ("11 km",
  "about 56 min"), the shape bar, and up to six step lines in plain words ("Warm-up 15 min easy", "5 × 1 km hard",
  "2 min jog between", "Cool-down 10 min easy"), and a small "Daash" wordmark. No name, email, account, place,
  readiness, health data or watch status. A race is shared as the race ("Race: " is dropped from the title); a rest
  day, a recorded run and a day that has passed have no Share.
- **Where the buttons are.** Session detail: "Share" in the header row, beside the type chip (it did not need a row of
  its own, so the 10-rep session still fits). Today: see "Today tidy-up" below (one ghost share icon on the next-run
  card; the "Share" pill and "Share tomorrow's run" were removed). Nothing in the confirm or send flows.
- **One route, in the plan stack.** `(tabs)/plan/share` (`?id=` a session, or `?date=` the planned session that day,
  and `?where=session|today|tomorrow`). It lives in the plan stack because it reads the plan the stack holds; Today
  reaches it the way it reaches `/plan/session/[id]`. A modal on iOS and a card on Android, because the content is
  tall and scrolls (a fit-to-contents sheet would collapse its ScrollView). Missing sessions say "This session isn't
  in your plan any more", a plan that has not loaded shows the skeleton.
- **The picture is drawn from a captured view, on the phone.** `features/share/ShareCard.tsx` is plain View and Text
  at a fixed 360 x 450 pt (a third of the spec, every spec number times 1/3), captured by `react-native-view-shot` at
  1080 x 1350 and handed to the system share sheet with `expo-sharing`. No server draws it and nothing is uploaded:
  only what the person picks in the share sheet leaves the phone.
- **The card does not follow the phone.** Fixed-size text (`allowFontScaling={false}`, `maxFontSizeMultiplier={1}`):
  at 200% text the screen reflows and the picture does not. This is deliberate; the smoke test's fixed-height check
  treats a multiplier of 1 as such. Its colours come straight from `theme/tokens` by the Look chosen (Dark by
  default, Light as the alternative), so the picture is the same under either phone appearance and needs no new
  colour literal. Intervals use the tempo amber here (all hard sessions share one colour, as on the web image), not
  the pink the app's own bar uses for intervals. The bar and the chip are the card's own, not `StructureBar` and
  `TypeChip` (those use the app's text and 10 pt bars) and follow the same colour story: work in the type colour,
  easy, warm-up and cool-down in the easy colour (the long colour in a long run), recoveries in the button grey.
- **The sheet.** The card scaled to the window's width by a transform on a wrapper (the card itself, which is what
  is captured, stays 360 x 450), "Include paces" (a switch row; only when the session has pace, heart-rate or power
  targets; default on; off removes every pace, heart-rate and power number from the lines, the title and the
  accessibility label), Look (Dark, Light; a radio group), Share (tonal, icon), Close. Neither choice is remembered.
  The card is one image to a screen reader, labelled with its words ("Tomorrow, Tue 1 Dec. Intervals 5 × 1 km.
  Intervals. 11 km. About 56 min. Warm-up 15 min easy. ...").
- **Quiet failures.** Cancelling the system sheet says nothing (the platforms resolve a cancel and a send the same
  way, so a cancel counts as a share started in analytics; the event measures shares opened, not delivered). A failed share: "Sharing didn't work. Try again."
  A capture that fails: "Couldn't make the image." No share target (web export, a simulator without one):
  "Sharing isn't available on this device." in place of the button. Nothing throws.
- **Behind one interface.** `features/share/io.ts`: `ShareIO { available, capture, share }`, `DeviceShareIO`
  (`native.ts` loads `expo-sharing` and `react-native-view-shot` on first use, in a try, so a build without them still
  starts; `native.web.ts` answers null so the web build never bundles the capture library, which needs html2canvas
  there), `FakeShareIO` and `ShareIOContext`. `testing/screens.tsx` `app()` takes `share` to swap it; both native
  modules are mocked in `testing/setup.ts`.
- **Dependencies.** `expo-sharing` 58.0.23 and `react-native-view-shot` 6.1.1, exact. Both are in
  `node_modules/expo/bundledNativeModules.json` (`~58.0.23` and `6.1.1`), so Expo Go ships them, and neither needs an
  `app.json` plugin. 58.0.23 is the newest `expo-sharing` over two weeks old. `src/expoGo.test.ts`'s list has both.
- **Analytics.** `share_session` with `{ where: 'session' | 'today' | 'tomorrow', include_targets: boolean }`, fired
  when the system sheet resolved without an error, which includes a cancel (it counts shares started). Not `include_paces` as first asked: `track()` drops any key with "pace" in it (the
  health filter), so the name is `include_targets`, on the web build too. No words, ids or dates. The sink is still a
  no-op.
- **Typeface.** The system sans on native, Geist on the web image: the two share their layout and numbers, not their
  letterforms. Owner decision, if an exact match matters: bundle Geist with `expo-font` here. Not done because
  milestone 14 settled on the system sans.
- **Units.** The image is built for km or miles (`features/share/units.ts`, the same rule as the share page: km /
  1.609344 to one decimal, a pace per km as round(seconds x 1.609344) per mile; amounts in km convert, metres and
  minutes do not). The app is km-only until the profile carries the Garmin setting, so `shareUnits()` returns 'km'
  and is the one line to change. TODO(server): the profile's distance unit.
- **Time.** There is no numeric minutes field on `PlanSession`, so the card reads the "about ..." words from
  `detail.meta` (the session's own line). TODO(server), optional: numeric minutes on `PlanSession.detail`.
- **Sundays.** (Superseded: the "Share tomorrow's run" shortcut is gone, see "Today tidy-up".) Tomorrow's run is
  shared from its own session detail.
- **Tests.** `features/share/model.test.ts` (the golden examples in both units, paces on and off, race, strength,
  rest, done, past, the six-line cap, title pace stripping, alt text), `ShareCard.test.tsx` (both looks under both
  appearances, fixed text, the image role and label, no red but the type dot, nothing about the runner),
  `share.flows.test.tsx` (the sheet from Session detail, Today and tomorrow's shortcut; the switch and the Look; a
  share, a cancel, a failure, a capture failure and no share target; the device's own path over the mocked modules;
  the analytics event). "Share session" is in `SCREENS`, so the smoke, matrix and focus suites cover it in light and
  dark, with no brand fill.
- **Needs a device build or check.** None of this can run here (no Xcode, no Android SDK, no Expo Go):
  - the PNG is exactly 1080 x 1350 on a 3x phone and on a 2x phone (`captureRef` takes pixels on Android and points
    on iOS, which draws at the device scale, so `captureSize()` asks iOS for 1080 / scale x 1350 / scale points; read
    the PNG header from a share on a 2x and a 3x iPhone and on an Android phone);
  - the captured fonts (the system sans in the weights drawn) and the tabular figures;
  - Android capture of a view whose ancestor carries the preview's scale transform (the capture is of the card
    itself; if Android returns the scaled bitmap, draw an unscaled copy off-screen instead);
  - the system share sheet to Messages, WhatsApp, Photos and Instagram, with a PNG file;
  - cancel behaviour on both platforms (the sheet should close with nothing said);
  - no crash when Sharing is unavailable (the web export shows the quiet line, and the card still draws);
  - Expo Go loads both modules (they are in its bundled set), and a build without them still starts.

## The plan frame (server): one table of weeks that every surface reads

- **One function.** `garmin_mcp/domain/plan_frame.py` builds the frame: for every week 1..M its Monday, number, phase,
  planned km, peak flag and race-week flag. Phases are the runs of equal labels, so they tile 1..M with no gap or
  overlap. A plan made in the app (`from_built`) and a plan read from Garmin (`from_garmin`) both go through
  `build_frame`; the Plan payload's week titles and numbers, `block`, the plan object (Plan, Today, the reveal),
  Trends' week numbers, the watch diff's week labels and the Coach's context lines all read it.
- **Race week is a flag, not a phase.** It is the last Taper week (the week holding the race day): the title says
  "Week 20 of 20 · Race week", the phase stays Taper. A plan with no dated race has no race week and needs no Taper.
- **The peak** is the week with the most km in Peak (in Build when there is no Peak, in any training week otherwise),
  never the race week; a tie goes to the latest. It was the first week at the top distance, which put the 20-week
  plan's peak in Build. A Garmin plan has no peak until every candidate week's distance is read.
- **Garmin plans.** The weeks come from the first week read (or the plan's own start when its phase line names an
  earlier one). A week's phase, in order of trust: the plan's own phase line (`phase_map`, additive on get_plan),
  the calendar's bands laid on their real Mondays, the sessions' phase, then the weeks around it. A plan whose
  workouts name no phase has none.
- **Race day.** `race_day()` reads the first ten characters of a date; no time zone is ever applied. A timestamp
  with a zone is refused by the plan inputs, never shifted. The wrong-weekday bug was not reproduced anywhere in
  the server; it is held by tests under UTC, Europe/London (BST and GMT, Saturdays and Sundays), Los Angeles and Auckland.
- **Wire shape (additive).** `plan.frame`, `plan.raceWeek`, `plan.calendar [{n, start, phase, km}]`, and per phase
  `ends`, `kmLow`, `kmHigh`, `purpose`; `block.phases[].purpose`. Corrected in place: `peakWeek`/`peakKm`, a Garmin
  plan's phases, `block.phases[].focus` (now the one line of purpose, not the phase name), the week `title`
  ("Week 7 of 20 · Build", "Before your plan", "After your plan") and Trends' `number` for past weeks.
- **Purpose lines** live in `plan_frame.PURPOSE`; the app keeps an identical fallback table.
- **The Coach, the Monday email and the web app read the same frame (after review).** The Plan, Block and Today read
  the leading plan's frame (`native.Plan.frame`): from the stored plan for a plan made in the app, from the Garmin
  calendar when a Garmin plan leads. The Coach's chat context (`chat_pilot._plan_head`), the run review's phase line
  (`coach_review._Block.phase`) and the Monday email's "week 2 of 20" (`weekly._block`) now take that frame from
  `native.leading_frame` (no Garmin read: the plan already read plus the stored plan), so a plan made in the app
  that is only partly on the calendar says "week 2 of 20", not "week 2 of 4". Where no frame can be had they count
  the Garmin calendar's own frame, as before. The web app (`app.py`) counts weeks from `plan_frame.season_of`,
  which now also starts at the plan's own start when its phase line names an earlier one (the rule `from_garmin`
  had), and takes a week's phase and the Block bars' phases from the frame: "Week 23 of 25", not "Week 17 of 19".
  Corrected in place on the web app (it was the bug). Not changed: Garmin's own block count on the MCP `get_plan`
  card (`training_plan.current_week`, `weeks_total`), which counts the block Garmin holds and is not a plan surface.
- **No peak without a phase.** `choose_peak` returns none when no week has a phase (and the app's twin the same): a
  peak sits inside a phase.

## The plan model (app): Week, Block, Today, the widgets and the sample Coach say one thing

- **One module.** `mobile/src/features/plan/planModel.ts` is the twin of the server's plan frame. From the plan
  object it works out every week's Monday, number, phase, planned km, peak and race-week flag, the phases with
  their days, weekly km range and one line of purpose, "Week 7 of 20 · Build", "Week 20 of 20 · Race week",
  "Before your plan", "After your plan", the legend rows' words, the timeline's spoken summary and "14 to 20 Dec".
  Nothing else computes a week number or a phase: the Week header, Block, Today's kicker, the widgets' week title,
  the sample data and the sample Coach's "Week 7 of 20, Build." all read it. It is held to the server's answers for
  every Monday of a 12-, 20- and 25-week plan by `planFrames.fixture.json` (written by `scripts/domain_fixtures.py`)
  and its invariants are tested (`planModel.test.ts`, `planCoherence.test.tsx`).
- **Three sources, in order of trust.** A server with the plan frame sends `plan.calendar` (frame source). An older
  server's plan object has phases only: the weeks are counted from the start, kilometres are not known, and a peak
  that lies outside Peak (Build when there is no Peak) is dropped, not drawn. A server with no plan object at all
  gets the block's own strings, with no dates. Nothing is invented: what is not known is left out of the words. A
  phase's `focus` equal to its name (an older server wrote the name there: the "Base · Base" echo) is no purpose;
  the fallback table, identical to the server's `PURPOSE`, fills it.
- **Week header.** Title from the model for the week shown, the server's own title only when there is no plan
  object. Second line: "Next week · 30 Nov to 6 Dec · ..." or "Last week · ...", any other week its range (the
  range is said once). Third line: on this week an inert "This week" status (disabled, with a dot), away from it a
  "Back to this week" target at least 44 pt tall with a chevron toward this week. The title wraps, never truncates.
- **Block.** One card with the title, "Race day · Sun 25 Apr", the timeline and three facts (this week, planned km,
  peak week); one card of phase rows (name, "Weeks 7 to 13 · 18 Jan to 7 Mar", "53 to 77 km/week", one line of
  purpose, "Race week is week 20, Sun 25 Apr." on the Taper row, "● Now" and the sunken tone on this phase).
  The timeline (`PlanTimeline.tsx`) is one segment per week in neutral steps of the text colour by phase, the one
  accent on this week (taller), a dot above the peak week and a caret under this week, no words, one image to a
  screen reader with the whole picture in a sentence. Segments are at least 6 px wide at 360 pt up to 40 weeks.
- **The accent.** `--accent` / `--on-accent` are new tokens in `app.css` (dark #FF8A3D with #161614, light #B04F0A
  with #FFFFFF so the fill keeps 3:1 on the card and the label 4.5:1). Named only in `ui/Button`, `ui/Fab` and
  `PlanTimeline` (the colour lint). "New workout" (the Android FAB and the iOS button) is the accent: Plan · Week
  has no brand fill at rest, and the matrix counts the accent as the screen's one primary. Send to watch, Review
  and send, Keep, Today's primary and the paywall kept the brand red here; the next section moves them to the accent.
- **Race date.** No formatter turned out to be wrong: `dayDate`, `shortDate`, `addDays` and `weekday` are UTC
  arithmetic on the calendar date. It is held by `dates.tz.test.ts`, run in UTC, Europe/London, America/Los_Angeles
  and Pacific/Auckland (`npm run test:tz`; Jest cannot change zone inside a process), and by a source guard that
  bans `new Date(<date>)`, `toISOString().slice` outside `domain/format.ts` and the platform's locale formatters.
- **Fixture mode.** `?weeks=12|20|25` on the web page (or `EXPO_PUBLIC_DAASH_SAMPLE_WEEKS` at export) sets the
  sample plan's length, for tests and screenshots only. `scripts/block-check.js` (part of `npm run layout`, which CI
  runs) measures the Week header and Block in a real browser at 360 and 390 pt for 12, 20 and 25 weeks.
- **After review.** The three facts wrap whole (two across at 360 pt, the third on its own line, `flexBasis` 120) and
  draw "of 25" and "77 km" with a no-break space (`glue()`, drawn only: the spoken and tested words keep plain
  spaces). Each legend row has a 12 pt swatch in its phase's tone on the timeline, so the four near-grey tones can be
  matched to a row; the line between two rows is a View of its own (a border on a rounded row drew an arc). The
  timeline's spoken summary names the phase of this week ("You are in week 12, Build."; "Taper, race week" in the
  last). A swipe is announced once (`useAnnounce`: "Week 8 of 20, Build. Next week"), the title carries no live region
  (TalkBack would say it twice). The sample plan of 12 and 25 weeks takes each week's sessions from the same place in
  the same phase of the engine's 20 weeks, so a phase's weekly range is its own (it was Base, Build and Peak all
  "58 to 77 km/week" in a 12-week sample); the engine's own plateaus of 77 km in a 20-week plan are the engine's.


## Today tidy-up (share icon, tappable week strip, accent primary, "This week")

Branch `claude/today-tidy`, stacked on `claude/plan-coherence`. App only; `features/run/` (the Run Detail) and the
server are untouched.

- **Share.** The "Share" pill on the next-run card and the full-width "Share tomorrow's run" button are removed
  (`TodayActions.shareTomorrow`, `tomorrowOf` and their tests with them). One ghost icon button, `ui/IconButton`
  (no label, no fill or border at rest, the quiet text colour, the pressed tile is `sunken`, `MIN_TOUCH` square: 44 on
  iOS and web, 48 on Android, `accessibilityLabel` "Share run", role button) sits at the card's top right: the chip and
  the watch status wrap in a row of their own beside it, so they never run under it, and its margins (-12 above and
  below, -10 to the right) add no height to the card and line its glyph up with the card's edge. It never takes the
  accent or red. It runs the same handler as the old pill (`/plan/share?id=<session>&where=today`, same sheet, same
  fallbacks). Only the next run has it: on a rest day there is no card to put it on, so Today has no Share then (the old
  button sat under the rest card). Tomorrow's run is shared from its own session detail. The share route keeps its
  `date=` and `where=tomorrow` support for links; Today no longer uses it.
  The icon's 44 pt target hangs a few points below the card's first row, into the gap above the title, where the
  title link's hit slop begins; the icon has `zIndex: 1` so that overlap is the icon's (a tap there shares, never opens
  the session). Not checked on a device.
- **Analytics.** `today_share_tapped` is added to `EventName` and fired through the same `track()` as the other events,
  once per tap, before the share route opens, with the payload `{ where: 'next_run' }` and nothing else (no ids, dates,
  names, places or numbers; `where` is a key the server already keeps). It is separate from `share_session`, which
  still fires when the system sheet resolves. The app has no analytics backend wired (the sink is a no-op, as for
  `share_session`) and the server's `APP_EVENTS` (garmin_mcp/app.py) does not list the name, so it is recorded in tests
  and goes nowhere yet. TODO(server): add `today_share_tapped` to `APP_EVENTS`, and point the sink at
  `POST /app/api/event`; neither is in this change (no server change). Until both land the event cannot be seen in
  PostHog, so this change alone does not yet answer "does anyone use it": it is the app half only.
- **Week strip.** Every day is a whole column (the pressable is the column: letter, date, mark and word), at least 44
  wide (the card's 14 pt padding is given back 10 pt a side to the strip so seven fit the 298 pt inside a 360 pt card;
  columns are 45 pt at 360, 49 at 390; the width is a literal 44, not `MIN_TOUCH`, because seven 48 dp columns cannot fit
  a 360 dp phone) and 105 tall, with a pressed state (the `sunken` tile; today's own tile is already sunken, so it goes to
  `button`). Labels are "<Weekday D Month>, <session>, <state>" ("Tuesday 1 December, Tempo, done"), with the strip's
  existing state words (done, planned) and ", today" after them, and "<Weekday D Month>, rest day" for a rest day (`longDate`
  in `domain/format.ts`). There is no "missed" state in the model (the server deliberately has none), so none is used.
  - A done day with a run opens that run's Run Detail (`/today/run/[id]`, as before).
  - Today's planned day and any later planned day open the planned session, the screen the Plan tab opens
    (`/plan/session/[id]`). The strip carries no session id, so the next session's own id is used when it is that day
    and any other day goes through `/plan/day?date=`, a route in the plan stack that finds the day's first planned
    session in the plan and hands over to `/plan/session/[id]` (same route and params; where Back lands is not asserted by a test and not checked on a device). A day with
    two sessions opens the first (the strip's own rule: it shows the first non-rest session of the day). Nothing planned
    that day: the session screen's own "This session isn't in your plan any more.".
  - A rest day opens nothing: not a button (role summary, still in the reading order, still a full column), no pressed
    state.
  - A done day with no recorded run (the server can mark a session done with no activity to point to) opens that day's
    session by date through the same `/plan/day` route, so no done day is a dead end and none looks tappable while
    being inert. The session is shown as it was planned.
  - Plain: a planned day that has passed without a run, because the Plan tab opens no such row either (the server
    sends no steps for it). It says "planned" and has no pressed state. TODO(server), optional: a `sessionId` on each
    week day would replace the date lookup.
- **Fixture mode only.** The sample strip gave a done day the run's own id where the run screen looks runs up by key, so
  tapping it said "That run isn't in the sample"; it now carries the key (`features/sample/today.ts`).
- **"Go as planned"** is `Button kind="accent"` (the orange primary), not the brand red: red is for destructive actions
  only. It is Today's one primary at rest (the matrix has a new case, "Today · go as planned", with `accent: true`); a
  back-off day still has none ("Make it easier" is tonal). The single-word change, so the pass that makes every
  primary the accent merges cleanly.
- **"This week" in full.** The header row was a wrapping, baseline-aligned row of two Texts with nothing holding the
  title's width. It could not be reproduced in the web build (where "This week" is 84 pt wide at 360), so the cause on a
  phone is not confirmed; the row is now hardened at the root: the title keeps its own width (`flexShrink: 0`), the
  figures take what is left and wrap below it (`flexShrink: 1`), no baseline alignment, no line limit. Tests assert the
  string, no `numberOfLines` and the wrap. Not checked on a device.
- **Checks.** `scripts/today-check.js` (part of `npm run layout`): Today at 360 and 390 pt, 100% and 200% text, dark and
  light, in a real browser on the web export: "This week" whole on one line, the share icon at least 44 square at the
  card's top right and clear of the chip, status and title, no Share pill or "Share tomorrow", "Go as planned" in the
  accent, seven days at least 44 wide and tall that do not overlap, buttons and plain days by role, nothing cut,
  ellipsised or scrolling sideways, and a tap on a rest, a planned and a done day. Jest: `features/today/todayTidy.test.tsx`
  (both platforms), `today.flows.test.tsx` (the three day types over the real routes), `share.flows.test.tsx`, the matrix
  and the 200% snapshot.
- **Screenshots.** `docs/native-app/screenshots/today-tidy/` (before from 61d87b7, after from the branch, the same way: a
  git-archive copy, `EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web`, Playwright Chromium, dark, 2x,
  date pinned to Wed 20 Jan 2027, sample data). They are the web export of the native app, not a phone. The web build
  draws no SF Symbols or Material icons (`SymbolView` has no web renderer, as for the ticks in the done days), so the
  share icon is an empty 44 pt target in them: `today-check.js` measures it, and Jest asserts its label, size and place.
  `mobile/scripts/today-shots.js` re-makes them (`node scripts/today-shots.js <web export> docs/native-app/screenshots/today-tidy before|after`).

## Plan tab, round 2: server (the owner's answers to PR 54)

- **Plans run to 26 weeks** (`plan_builder.MAX_WEEKS`, was 20). Phase lengths scale by share as they did, so 21 to 26
  weeks tile 1..M with Taper last and the race week last (a 26-week marathon is Base 1-8, Build 9-17, Peak 18-23,
  Taper 24-26). Nothing else read the old number; `MAX_WEEKS_AHEAD` (30 weeks, the Garmin calendar's horizon and the
  goal's limit) is a different limit and is unchanged. `MAX_SESSIONS` is 170 (26 weeks at six days is 156). A race 27 to
  30 weeks away is still accepted and the plan starts 26 weeks before it; the reveal says so in `startsNote`
  ("Your plan starts Mon 4 Jan, 26 weeks before the race.", only when the cap shortened it).
- **Weekly distance for a plan of more than 20 weeks** (a decision beyond the answer, easy to revert in
  `plan_builder.volumes`): the build is the 20-week one, started late. The first `weeks - 20` weeks hold the starting
  distance (the easier week still every fourth), then the progression runs as it does for 20 weeks. Without it a
  26-week half or 10K reached its top distance in week 10, inside Base, and held it for eleven weeks. With it the top is
  first reached in Build or Peak (week 18 of 26) and the plateau is no longer than a 20-week plan's. A plan of 20 weeks
  or fewer is unchanged (pinned by test and by the fixtures).
- **A plan already made keeps its length.** `native._built` rebuilds a stored plan from its answers, and now from its
  stored `starts` too (`onboarding.build(..., starts=)`). A plan made when the cap was 20 and the race 21 to 26 weeks
  away began 20 weeks before it; rebuilt with the new cap it would have grown and moved, shifting every session id and
  date already sent to Garmin.
- **The race date is the date typed.** The goal step is typed text, there is no picker; the string goes to the server
  as `YYYY-MM-DD`, is stored as that and printed from that with calendar arithmetic only. The server reads a race date
  with one strict reader (`native._iso_day`: four digits, two, two): a timestamp, `20270424` and `2027-W16-6` are
  refused ("Choose the race's date."), and the confirmed race's date in `basis` is stored normalised. Tests hold Sat 24
  Apr 2027 and Sun 25 Apr 2027 (both BST), the clock changes and the days around them in UTC, Europe/London,
  America/Los_Angeles and Pacific/Auckland: the date entered is the date stored, on the reveal and the plan object, with
  the weekday its calendar day has, and Today's kicker counts to it (`tests/plan_model_test.py`).
- **One week at a time, on demand.** `GET /app/api/v1/plan/week?start=YYYY-MM-DD[&count=1..4][&coach=1]` is a
  sub-route, not a parameter on `/plan`: an old server answers it 404 (detectable), where an unknown parameter on
  `/plan` would answer 200 with the wrong weeks. `/plan` is unchanged (five weeks, -1 to +3), bar `status: "ok"` on each
  week. The week is built by the same function as a window week (`native._week_view`), so it is the same bytes. Status:
  `ok`; `outside_plan` (before week 1 or after the race week: no days, no rest rows, no km); `not_read` (a week the
  Garmin calendar read never reached, before today minus 16 weeks or after today plus 31, and the stored plan holds
  nothing for: no days, no km). A stored plan's future weeks are built in full, so they read nothing from Garmin. A week
  that is in the scan with workouts not yet read stays `ok`, with the distances it has (as the window shows it). The
  Garmin answer the weeks read is remembered 60 seconds in the person's own session memory, so a swipe through several
  weeks costs one `get_plan`; a write to Garmin or a pull to refresh forgets it with the rest of the session.
- **A Garmin-led plan with no phase** frames as `phases = []`, every week's phase None, `race_week = M`, no peak, and a
  distance only for the weeks read. `plan.source` (`garmin` | `daash`) says whose plan it is, for the words. What "Garmin-led"
  means today is a Daash-labelled block read from the Garmin calendar: a genuine untagged Garmin Coach calendar makes no
  plan at all (`frame` None, Block "No plan yet"), and detecting one is a new feature, not built.
- **A Garmin plan's week numbers count from its real first week.** The calendar is scanned back as far as the longest plan
  Daash makes (`server.PLAN_SCAN_BACK` = `plan_builder.MAX_WEEKS`, 26 weeks; it was 16), so the plan's first session is
  always inside the read, with or without the plan's own phase line, and "week 20 of 25" is never "week 12 of 17" late in
  a long plan. The scan only finds the plan and its start (calendar months, kept in the session's memory): the weeks'
  sessions are still those of `get_plan`'s window, and a week's `status` is still judged from today minus 16 weeks
  (`native.SCAN_WEEKS_BACK`). The limit: a plan made elsewhere that began more than 26 weeks before today is counted from
  the first week read (its phase line, when it has one, still gives its start). Daash makes none that long.
- **Weeks fetched on demand belong to one plan.** A held week (in memory and on the phone) is keyed by the plan's identity
  (`planKey`: id, start, weeks, race date). When the plan is replaced every held week is dropped (not kept as stale), and a
  copy on the phone from another plan is never read back. The same plan fetched again keeps its weeks drawn (stale) and asks
  again. A refresh of the plan also forgets that the server lacked the route, so an upgraded server (or one 404 from a proxy)
  is picked up without restarting the app. The calls nearest the week shown go first; a queued call for a week the person has
  swiped past is dropped (it is asked for again if they come back). `/plan/week` is not counted as a Plan screen opened.
- **The week shown settling is said out loud, once.** Loaded, failed, offline and "not on this server yet" are announced
  (with the header when a swipe caused them) on both platforms; the state text carries no live region. A week gone by that
  was not read says "Sessions from this week aren't shown.", a week to come "This week's sessions aren't available yet."
- **Phase lengths are not monotone at every length.** Phases are rounded shares of the weeks (Taper first, then Peak and Build
  rounded, Base the rest), so one more week can give one week less Base (marathon 24 to 25 weeks: Base 8 to 7, Build 8 to 9,
  Peak 5 to 6). Every length tiles weeks 1 to M with Taper last, the peak inside Peak, and the Block header equal to the plan
  object; the step in Base is cosmetic and left as it is (changing it would move the phases of plans up to 20 weeks).
- **A very low weekly distance and a big-jump note.** A runner at 14 to 18 km a week gets "a big jump" from Daash's own plan
  check in a plan of any length (12 and 20 weeks too), because every run has a least length (`week_target`'s "minimum" rule)
  and the first growth week lands 5 km above the held one; 20 km a week crosses the same line at 22 weeks and more. Not a
  new fault of the longer plans, and not changed here: smoothing it needs the builder to plan from the realised distance
  of its weeks, which moves every low-mileage plan.
- **km only.** `TODO(miles)` marks the server's km text (`app._km`, `native._km_words`); a miles setting is later
  (`docs/native-app/OPEN_QUESTIONS.md`).

## Plan tab, round 2: app (the owner's answers to PR 54)

- **The Week tab is one week at a time across the whole block.** The pager is one page per Monday from week 1 (or the
  window's first week) to the race week (or the window's last), 26 weeks and more. The window's own five weeks come
  with `/plan`; every other week is fetched on demand, with the week shown and both its neighbours (the previous one
  too: the back-to-back check across a Sunday and a Monday reads it), in runs of up to four weeks, at most two calls on
  their way, an 8 second timeout and two tries (`features/plan/useWeeks.ts`). A week the plan already holds is never asked
  for. The state is a pure reducer (`weekStore.ts`): one slot per Monday, so a late reply can only land in its own Monday;
  a reply is kept only when it carries the slot's latest request number and the epoch it was asked in (a refresh, a plan
  change or another variant of the plan bumps the epoch: held weeks stay drawn, stale, and are asked for again when near).
  A reply that does not echo the Monday asked for is an error, never another week's sessions under this header.
- **The header never waits for the sessions.** Its title and number are the plan model's for the Monday shown (the number
  Block says), its second line is the range and, when the plan knows it, the week's planned distance ("1 to 7 Mar · 77 km
  planned"), never a count done. The week's own summary replaces it when the week has loaded. "Next week", "Last week" and
  "Back to this week" are worked out from the Monday, so they are right for any week.
- **A week that cannot be had says so.** Loading is seven skeleton rows (never a blank); an error and an offline week
  have a Retry; an older server (a 404 from the sub-route) says "This week isn't available from this server yet." for
  every week not held and is asked no more; a week outside the plan or one Garmin's read never reached says that
  ("Nothing is planned this week.", "This week's sessions aren't available yet."). A copy kept on the phone draws at once,
  stale, and is asked for again; offline, a week held stays and one not held says so.
- **What is held is part of the plan.** The provider merges the fetched weeks into the plan before the watch queue's
  changes are applied, so a session on week 19 opens, moves (checked against its neighbours) and sends like any other.
  Weeks outside the plan or not read have no sessions and are never merged.
- **A Garmin-led plan with no phase** draws the same timeline (one neutral tone, the accent on this week, no peak mark)
  and one legend row in place of the phases: "Plan from Garmin Coach" (or "Your plan" when the plan is not a Garmin one),
  its weeks and days, its weekly distance only when every training week's distance is known, and the race week. The words
  follow the server's `plan.source` (an older server: the plan id's `garmin:` prefix). They say what the plan is, not that
  it was made by Garmin Coach: today a Garmin-led plan is a Daash-labelled block read from the calendar.
- **Fixture switches (browser checks only).** `?weeks=26`, `?plan=garmin` and `?plan=garmin-unread` (the frame cases `gnp`
  and `gnpu`), `?week=19` (open on a week outside the window), and for the on-demand route `?weekdelay=ms`, `?weekfail=1`,
  `?weekold=1` (a 404) and `?weekoffline=1`. Real data never reads them.
- **Dates.** No picker exists and none was added; `src/dates.test.ts` now also refuses `toISOString`, `getTimezoneOffset`,
  `Date.parse` and local-field reads of a date outside the sites that read the phone's own clock, so a picker's local
  midnight cannot be turned into a race date by accident. `src/domain/dates.tz.test.ts` (run in UTC, Europe/London, Los
  Angeles and Auckland) holds Sat 24 and Sun 25 Apr 2027, the days around both clock changes and the other zones' changes.
- **Light-mode accent.** `#B04F0A` on `#FFFFFF` is 5.29:1 (text 4.5), and the fill against the page, the card, the sunken
  card and the warning tint is 4.40 to 5.29 (non-text 3): AA, so no change. Dark `#FF8A3D` and `#161614` are 7.73:1. The
  numbers are asserted in `theme/tokens.source.test.ts` and `ui/Button.test.tsx`.
- **km only.** `TODO(miles)` marks the app's km formatters; a miles setting is later (`OPEN_QUESTIONS.md`).
- **Needs a device.** VoiceOver and TalkBack on the Week tab's header, the skeleton and the unavailable states; and the
  widgets' reading of the race date in the phone's own zone (the Swift and Kotlin sources were not changed or run here).

## Accent for every primary action (native app)

The owner's answer: every primary action in the app uses the orange accent; red is only for destructive actions. A
screen or sheet has at most one filled primary, and a screen behind a sheet has none.

- **`Button` kinds are `accent`, `danger`, `tonal` and `secondary`.** `accent` is the old accent button (orange fill, dark label in dark
  mode and white in light, a 12 radius rect 48 high, even `small`). `danger` is the old `primary` (the brand red pill, `colors.brand` with
  `onBrand`); no new token, so `app.css` and the PWA stay as they are. `kind="primary"` no longer exists: the type refuses it and the colour
  lint (`scripts/check-colours.js`, `scanButtons`) fails any `kind="primary"` and any `kind="danger"` whose label is not one of the three
  below. The prop named `brand` is unchanged ("has its fill"); a screen behind a sheet still passes `brand={false}`.
- **Red (danger) stays on three buttons, all confirms:** "Clear conversation" and "Clear memory" (irreversible) and "Remove from watch" in
  the confirm sheet (a removal; the session stays in the plan, so this is the judgement call to review). "Sign out" is not destructive (the
  account and plan stay), so it is the accent. Delete account is not an in-app button: it is a plain row on You > Privacy that opens the
  system's destructive alert, so there is nothing to recolour; a red-styled row is optional later work. So no screenshot shows Delete account
  in red: it is red only inside the OS alert (`style: 'destructive'`), and nothing in the PR text claims a red button.
- **Deleting one memory item is deliberately neutral.** "Delete" on a memory note or preference (memory edit) stays a secondary outline: it removes
  one short line the person can type again, so it is not an irreversible loss like "Clear memory" (all of it, red, with a confirm). If it should
  become red, it needs a confirm sheet first and its label added to `DANGER_LABELS`; recorded for the owner, not done here. The lint now also
  refuses a conditional `kind={x ? 'danger' : ...}` on any label outside the list.
- **One primary per screen (all accent unless noted).** Today: "Go as planned" on a day to go; none on a back-off day ("Make it easier" stays
  tonal, the earlier decision) or with nothing planned; sign-in expired: "Reconnect Garmin". Plan Week: "New workout" (the Android FAB), replaced
  by "Keep it on <day>" or "Review and send" while a move waits (the existing `deciding` gate). Empty plan: "Create a plan". Session detail:
  "Send to watch", "Send changes" or "Resend", none when it is on the watch. Share sheet: "Share" (the small tonal Share on cards stays a
  shortcut). New week diff: "Review watch changes". Confirm sheets: "Confirm and send" (build, send/adjust, batch); the unwatch confirm is danger.
  Life happened: "See the new week". Builder: "Save and send"; try mode: "Create free account". Onboarding: "Try the workout editor", "Continue"
  (goal, questions), "Import my runs" or "Connect Garmin", "Looks right", "Send week 1 to my watch", "Connect Garmin" (wait), "Allow
  notifications" or "Go to Today", and the sign-in return's "Continue". Paywall: "Try Plus free for 7 days" or "Get Plus"; the trial sheet's
  "Start free week" or "Get Plus". You: "Reconnect" on the first broken provider only; Connections empty: "Connect Garmin"; Request a device:
  "Send request"; Sign out sheet: "Sign out". Coach: "Review ..." or "Resend" (the newest card that needs an action keeps the fill: a proposal still to review, or a send that failed);
  limit sheet: "See Plus"; memory edit: "Save". Everything else is tonal or secondary.
- **What is not done.** Today's design reference has an accent "See the session" button; the title is a link in the app and adding a button
  would be a second primary beside "Go as planned", so it is left for the dark pass. `features/run/` is untouched (the Run Detail rebuild owns
  it; its primary moves to the accent in the whole-app dark pass). The PWA keeps its red pill. A failed send's "Resend" on the Coach card
  used to be an accent kind that could never show its fill; a failed send now counts as a card that needs an action, so the newest such card
  (a proposal to review or a failed send) takes the screen's one fill.
- **Shape change.** About fifteen small primaries (watch card, Coach cards, Plan banners, the You trust card) go from a pill 44 high on iOS
  to a rect 48 high. The 360 px layout check, Today's above-the-fold check and the 200% matrix cells pass with it.
- **Tests.** `ScreenCase.primary` is `'accent' | 'danger'` (matrix: exactly one fill of that kind, none behind a sheet, red outside a danger
  fill fails); the matrix line "brand fills:" now counts the red fills and "accent buttons:" the accent. 56 matrix files and 18 named snapshot
  entries changed (the matrix flips only "brand fills: 1" to 0 plus "accent buttons: 1"; the named snapshots only the fill, border, label colour,
  radius and height). Contrast: the label on the accent is 5.29:1 light and 7.73:1 dark, and the fill is 4.40 to 5.29 (light) and 6.04 to 7.73
  (dark) against the page, card, sunken card and warning tint (`theme/tokens.source.test.ts`, `ui/Button.test.tsx`).
- **Evidence.** `screenshots/accent-primary/` holds `before-*` (from the plan frame's head) and `after-*` PNGs of Today (an easy day, where
  "Go as planned" is offered), Plan Week at rest and with a move waiting ("Review and send"), a session and the send-to-watch confirm, the
  remove-from-watch confirm (red), the goal step's Continue, the paywall, the builder, You, Privacy (Delete account unchanged), the Sign out
  sheet (accent) and the Coach's Clear conversation (red); 390 wide at 2x, dark, plus Today, the waiting move and a session at 360. They are web
  exports in fixture mode (`scripts/accent-shots.js`), not a phone: the system font, and the web build draws the Android layout. Light mode is
  covered by the contrast tests and the snapshots, not by shots.


## Native restyle: removals (calm design, stage 2)

The owner's brief for the calm restyle takes these out of the native app. The sections above that describe them (Plus, the free
week, the paywall, the Coach's daily limit, the Plan trend lock, Appearance, miles) are superseded by this one.

- **Everything is free.** No Plus, locked, trial or paywall state and no client-side gating. Deleted: `features/plus/*` (entitlement
  model, store, provider, paywall, reminder), `app/plus/*` (paywall, trial sheet), `ui/Locked.tsx`, the Plan "Plus feature to come" screen,
  You's "coming" screen and Plus section (with Restore and Manage), the "Advanced plan styles" and "Advanced merge rules" rows, the
  Trends prediction-trend lock, the widgets' lock, the `plus` and `coach_daily_limit` flags, and the `paywall_viewed` and `trial_started`
  analytics events. The plan request still sends `plus=1` so the server answers with the full payload (no server change; it has since stopped,
  and the server never read it: "Plus removed", below); the plan's cache
  key is now `plan:<coach|plain>`.
- **The Coach has no message limit.** `limitFor`, the cap and its banner, the "N left today" count, `coach/limit.tsx`, `LimitSheet` and
  the `coach:sent` count are gone. A server 429 is an ordinary failed send (the question is marked Not sent, with Send again).
- **Widgets.** Snapshot version 2: the `locked` field and the Plus messages are gone (the iOS decoder no longer reads `locked`; the Glance
  code never did). Not compiled here.
- **Crew.** Not a tab, route or string anywhere (the sample memory and the Delete account words no longer mention it).
- **Claude naming.** The builder's footnote says "a chat assistant"; the run sample no longer carries the server's chat-assistant links
  (`scripts/run_detail_fixtures.py` leaves `assistant` and `ask` out). The one action is "Ask the coach".
- **Light mode.** The PWA-generated `theme/tokens.ts`, `design-tokens.json` and `tokens.source.test.ts` are deleted;
  `scripts/build_tokens.py` now only checks `app.css` (it writes nothing). The native theme is `theme/calm.ts`.
- **Miles.** `share/units.ts` is km only; Splits has no mile branch; `RunDetail.unit` is gone.
- **Coach replies are words only.** `InlineChart` (the chart drawn inside a reply), the `chart` field on a message, the stream's
  `chart` event (now skipped like any unknown frame) and the stand-in Coach's two sample charts are gone. The stale `next` (Plan) and
  `coming` (You) stack screens left by the deleted routes are removed too. Today never had a "Run together" card in the native app.
- **Left in place (listed in the PR):** the `entitlements` table in `db/schema.ts` and the name in `api/session.ts`'s cleared tables (the
  table is created by an old migration and never written); the server's billing and Plus fields (since handled: "Plus removed",
  below); `domain/paces.ts` still defines the
  rep effort as mile pace (a distance constant, not a setting).


## Native restyle: the screens (calm design, stages 4 to 11)

Each screen is restyled to the owner's mockups with the tokens (`theme/calm.ts`) and the shared components (`ui/`). Navigation,
the data layer, API calls and business logic are unchanged; where a mockup conflicts with behaviour an open PR built (#52, #54,
#55, #56), the behaviour is kept and listed as a deviation in the PR.

**Screen map (mockup to app).**

| Mockup | App files |
| --- | --- |
| N01/N02 Today | `features/today/TodayView.tsx`, `DoneTodayCard.tsx`, `app/(tabs)/today/{index,options,readiness}.tsx` |
| N03 Run detail | `features/run/{RunScreen,RunView,PlannedChart,StepTable,Splits,Cards,Insights,model}.tsx` |
| N04 Session detail (tokens and shared parts only) | `features/plan/{SessionDetailView,StepsCard}.tsx` |
| N05 Plan · Week | `features/plan/{PlanView,WeekView,NextWeekCard,weekProgress}.tsx` |
| N06 Plan · Block | `features/plan/{BlockView,WeeklyKmChart,blockModel}.tsx` (PlanTimeline.tsx is gone) |
| N07 Progress | `features/progress/{ProgressView,GoalBar,VolumeChart,FitnessCharts,model,volume,source}.ts(x)`, `app/(tabs)/progress/*` |
| N08 Coach | `features/coach/CoachView.tsx`, `app/(tabs)/coach/*` |
| N09 You | `features/connections/YouView.tsx`, `features/settings/SettingsViews.tsx` (SettingsSection), `app/(tabs)/you/*` |

**Today.**
- The one primary is *"See the session"* (it replaces #55/#56's *"Go as planned"*). *"Go as planned"*, *"Make it easier"*, Swap and
  Rest are in the *"Not feeling 100%"* sheet; on a back-off day *"Make it easier"* is listed first and is the sheet's one primary.
  (Superseded on 4 Dec 2026: the card's *"Not feeling 100%"* opens the web app's sheet, below; the native "other ways" sheet is deleted.)
- The above-the-fold rule changed: at 390x844 the next session's primary must be visible (with and without Done today); This week
  may scroll (`layout-check.js`).
- Today no longer shows the Coach line or *"Ask why"*; they are in the readiness sheet with *"How it works"*.
- The readiness card has three columns (Readiness, Sleep, Resting HR when the server sends `rhr`, else HRV or Load); they stack from
  font scale 1.5.
- Done today: on an easy day of the sample plan the easy run is "done this morning". Known gap: that morning run is not listed in Plan
  or Activities, so Plan still shows today as planned.
- The share icon is 36 pt drawn with hit slop to a 44 pt target; `today_share_tapped` is kept.

**Run detail and Session detail.**
- Run detail's order: header, status and verdict, stats card (with the Garmin credit), Planned and run (rep chart and step table),
  easy check / easy trend, Splits (closed), What it shows, Counts as done, *"Ask the coach"* (Coach on and a server question only; else
  Run detail has no primary).
- Share moved to a header icon (*"Share this run"*), shown only when the server sends something to share. `colour.ts` is deleted.
- The status word over the verdict comes from the server's step rows (`runStatus()`); none for a session that stopped short.
- Session detail: *"Send to watch"* stays the one primary; *"Ask about this session"* is now *"Ask the coach"* (secondary).

**Plan.**
- The Plan tab is Week / Block. **Trends is removed from Plan** (`TrendsView.tsx`, its tab, its matrix files and the
  `Plan · Trends` row are gone): the predicted vs target time is Progress's race-estimate fallback, the load warning with
  *"Trim week N"* moved to Progress's Weekly volume (its "only the runner's own changes" tests moved to `progress.test.tsx`), and
  LoadChart and TrendChart are not carried over.
- Week: in-content title, no FAB (the design has no elevation; `ui/Fab.tsx` is removed). The primary is *"Ask the
  coach"* with the Coach on, else *"New workout"*. The header's second line is the days only; km and the done count moved to the
  progress row (`week-progress`, `week-km`, `week-hard`). Today is a white 2 pt outline. The calm week is taller than one screen
  (rows carry the workout bar and the watch state), so the milestone-4 "seven rows above the fold" rule is now information only in
  `plan-check.js`.
- Block: *"Change the plan"* moved to Week's *"Change or remove this plan"* link (it opens Life happened: there is no remove-plan
  endpoint). The weekly km chart is one adjustable element (the bars are narrower than 44 pt); the phases accordion is the readable
  list. #54's invariants (every week 1 to M, peak inside Peak or Build and the same everywhere, Taper and race week, up to 26 weeks,
  nothing overlapping at 360) are tested in `planCoherence.test.tsx` and `block-chart-check.js`.
- One `askCoach` action (Coach on only) serves Week's primary and Block's coach line.

**Progress.**
- A new tab. Every number is worked out by `buildProgress()` from the plan payload, the runs list and the typed optional
  `progress` extras; with a real server that sends no extras the estimate falls back to the plan's predicted time ("Estimate range
  not available yet."), and Fitness, best session and month recap are hidden. The sample's extras and 12-week run history are
  synthetic (`progress.fixture.json`). No primary button on the screen.

**Coach.**
- One conversation, words only (no cards, no source chips, no charts), links derived from the question's tag (*"See the run"*,
  *"See the session"*), proposals as words and text links, *"Send"* the one primary, no message limit. Chips show on an empty
  conversation only. *"the Coach"* became *"the coach"* in copy.

**You.**
- In-content header (avatar, name, *"On Daash since <month>"*, or a plain *"You"* with no profile), the watch card, Assistants (only
  names the server sends), Training inline (so `/you/training` is no longer linked from You; it stays as a route), then the row cards.
  The Coach switch no longer says "AI".

**Remaining screens (stage 11).** Watch diff and sheets, sent list, toast, onboarding, builder, share sheet and card, StateViews,
EmptyPlan, ListGroup, Connections, Source priority, trust sheets, memory, widgets setup, notifications, privacy, help and activities
use the tokens, one card style and the shared components. Copy: *"Create account"*, *"Ask the coach"*, *"the coach"*. The shared
session image never cuts text: a long title or step line steps down in size (`titleSize`, `lineSize`).

**Shared components (additive).** `TypeTag` takes `caps`; `ui/chart` `Bar` takes `testID`; `ScreenCase.primaryWithCoach` expects the
accent only in cells with the Coach on.

**Layout harness.** `npm run layout` runs layout-check, plan-check, text-check, block-check (Week header and Block's race day),
block-chart-check, today-check, tabbar-check, components-check, run-check, progress-check, coach-check and you-check, at 360 and 390
pt and 100% and 200% text where the check says so. The web export draws no SF Symbols (chevrons, check glyphs, share, grip, watch),
so those marks look empty in the web shots; on a phone they draw.

### Native restyle: review fixes

- **Block's race flags.** A flag's name is drawn only where the whole name sits clear of every other name and every other flag's
  glyph (pole and pennant), on the pole's side towards the middle or else the other side. A name that fits nowhere is left out, never
  cut; its flag stays and the chart's label says it. So with a tune-up race a few weeks before the goal race at 360 pt, the goal
  race's name can be the one left out (it is in the header above the chart). Tested in `planCoherence.test.tsx` for every tune-up
  week of a 12-, 20-, 25- and 26-week plan at 360 and 390 pt, and in the browser by `block-chart-check.js` (flag names against the
  flags' SVG boxes).
- **Block's legend** uses the mockup's spacing (12 pt between keys), so Run, Planned, Was planned and This week fit one line at 390
  pt; it still wraps at 360 pt and at 200% text.
- **Progress says one "this week" figure.** The Snapshot's *"This week"* tile is the km run this week from the dated runs, the same
  sum as the Weekly volume chart's this-week bar; the plan's done sessions' planned distances are used only when the runs carry no
  dates (an older server).
- **Progress, first connect.** The sample's imported weeks carry threshold and interval reps, so Fitness shows Easy / Quality as
  in N07-first. Long runs are read against the plan's long runs, none of which has happened before week 1, so that tab appears from
  week 1 (a deviation from the mockup's three tabs). *"Easy days actually easy: N% this week"* is left out while the dated runs show
  no run this week (a share of this week's easy-day time cannot exist yet); with undated runs the server's share stands.
- **The share image is a deliberate exception to the 28/20/15/12 scale.** It is a fixed 1080 x 1350 px export, not a screen: its
  type is sized for that image (and steps down so a long title or step line is never cut), it does not follow the phone's text size
  (`allowFontScaling` off), and the share sheet shows it as a scaled preview (a third of its size), which is where the off-scale sizes
  appear. Listed in OPEN_QUESTIONS for the owner.
- `CoachSection` (MemoryView) is removed: You draws its own `CoachRows`, and the switch tests now drive those.
- CI (`.github/workflows/mobile.yml`) runs the native tokens check again (the native theme against the widgets' colours, and nothing
  importing the old generated tokens), and its header and layout step name say what `npm run layout` now checks.

### Native restyle: the owner's answers (3 Dec)

The owner answered the PR's open questions. Each change below supersedes what the sections above say on that point.

- **Dark only, confirmed by the owner** (answer 1). The app ships dark only: no Appearance setting, no light theme
  (`settings.test.tsx` checks there is no Appearance row). The restyle's dark-only theme (`theme/calm.ts`) stands as built.
- **Plus is removed** (answer 2), in a separate PR, "Remove Plus": the Plus code comes out of the server and the app stops sending
  `plus=1`. Nothing about Plus changes in this PR (OPEN_QUESTIONS 14).

- **Progress's race estimate is Garmin's until Daash's model exists** (answer 3). With no `progress.raceEstimate` (no server sends
  one: the owner defines the model, OPEN_QUESTIONS 28), Progress shows Garmin's prediction labelled *"Garmin's estimate"*, the
  target beside it, and under it the server's reason when the prediction is stale (`PlanSummary.garminNote`, e.g. "no race since
  Sep"; shown only when sent, never worked out by the app). No range, goal bar or signals. Garmin's prediction is the typed optional
  `garminPrediction`, or a Garmin-led plan's predicted time (the server reads it from Garmin's race predictor). A plan Daash made
  predicts from the runner's own race, which is not Garmin's, so with no `garminPrediction` the section is hidden (the old "Estimate
  range not available yet." fallback is gone; Block's *"Prediction"* tile still shows that time). The model's typed fields stay; the
  sample sends them only in tests (`sampleProgress(..., { withModel: true })`), so the sample app shows what the app shows today.
- **Block's phase strip shows initials where the name does not fit** (answer 4; the owner's decision replaces the restyle's "no
  initials" rule for this one place). Each segment shows the phase's full name where it fits, else its initial (E, B, P, T, R...)
  where that fits, else nothing; never a cut word (`stripLabel`). Each segment is also its own element for a screen reader, always
  named with the full name and its weeks ("Taper, weeks 18 to 20"; `stripSpoken`), laid over the strip with touch passing through,
  so a tap still picks the week. No layout check forbade initials before; `planCoherence.test.tsx` and `block-chart-check.js` now
  assert the new rule (name or initial, inside its segment, spoken name and weeks).
- **Plan · Week's link reads *"Change this plan"*** (answer 5). Remove is hidden until the app has a remove-plan endpoint (a
  separate small PR, "Remove plan endpoint", which also brings Remove back in the app); the link opens Life happened as before.
  With that endpoint (see "Remove this plan" below) the link reads *"Change or remove this plan"* when the server has it.
- **No "Usual run time"** (answer 6). The native app never built the mockup's row (it was for the crew page, and Crew is removed);
  it is dropped for now, not designed. It can come back with post-run notifications. The server's PWA endpoint
  (`POST /app/api/you/times`) is untouched.
- **No separate Training page** (answer 7). `TrainingView` and its stack screen are removed; Training stays inline on You. The
  `/you/training` route remains only so an old deep link still lands: it dismisses to You (the stack's anchor, so You is not stacked
  on You). Its matrix case is *"Training redirects to You"* (the *"Units and zones"* files are gone); `settings.test.tsx` checks it.
- **The Sign out sheet's confirm is a secondary button** (answer 8): an outline, not the accent and not red, since signing out is
  not the main action. The sheet has no primary fill (its matrix case says so).
- **The shared image uses the app's four type sizes** (answer 9): 28 / 20 / 15 / 12 pt on the 360 x 450 pt card, so 84 / 60 /
  45 / 36 px in the 1080 x 1350 image, read from the theme's scale. A long title steps 28, 20, 15 to fit two lines, a long step
  line 15, 12 to fit one (nothing cut, as before). The token lint's exception for `ShareCard.tsx` is gone: it holds to the same
  four sizes as every screen.
- **Easy days actually easy has a target line** (answer 10). Under the status line, a bar shows the week's share of easy-day time
  in the easy zone (track in `line`, share in `text`) with a subtle dashed line at 80% in `muted`, labelled *"80% target"* in
  axis text. Never the accent or red: the target is a reference, not a judgement. The chart is one image for a screen reader,
  named with both numbers (*"Easy days actually easy: 84% of easy-day time this week, 80% target."*). Shown only when
  `easyShare` is sent, like the status line.

## Plus removed (the owner's answer 2, 3 Dec 2026)

"Yes, remove the Plus code from the server in a separate PR. Stop the app sending `plus=1` in that PR too." Everything is free, for
everyone, with nothing to buy. The rule for the removal: nothing may lock for anyone, on any client that exists today.

- **What there was.** On the server, very little: Plus was never sold, so there was no Stripe, App Store, Play or RevenueCat webhook, no
  billing or subscription table or column, no billing secret, no trial clock, no Plus email and no gate on any route or MCP tool. The
  plan route never read `plus` (the prediction trend it was meant to unlock was never built: `trends.trend` is null for everyone). What
  remained: `GET /app/api/v1/entitlements` answering `{"tier": "free", ...}`, and a "before any Plus" line in `chat_pilot.py`'s docstring.
  The PWA had no Plus code. The native app's Plus code went in the restyle (above), except the `plus=1` it still sent.
- **`plus=1` is accepted and ignored.** `GET /app/api/v1/plan` (and every other route) answers the same with it or without it; a test
  compares the two answers for Today, Plan, a week, runs and connections, and for `coach=1&plus=1`.
- **Two fields stay, deprecated, so older native builds stay unlocked.** Native builds from before the restyle unlock their Plus screens,
  the Coach's daily limit and the widgets from either of these, and lock without them:
  - `GET /app/api/v1/entitlements` now answers `{"tier": "plus", "expires_at": null, "source": "server", "since": null,
    "will_renew": false, "product_id": null, "deprecated": true}` (`native.LEGACY_ENTITLEMENT`): unlocked, for good, granted by the
    server, with nothing to renew or manage. It said `"free"` before, which kept those builds locked. Removing the route would not do:
    those builds read a 404 as Free.
  - `GET /app/api/features` now carries `"plus": true` for everyone (`chat_pilot.LEGACY_UNLOCKED`). The PWA reads only `chat` and
    `coach`; today's native app dropped the `plus` flag, so neither notices.
  Both are marked `TODO(2027-03-01)`: remove them one release after the restyle ships, once no pre-restyle build is in use.
- **The app stops sending `plus=1`.** Plan and Progress ask for `/app/api/v1/plan` (with `?coach=1` when the Coach is on). The cache key
  was already `plan:<coach|plain>`; an old `plan:plain:plus` key left on a phone is never read and goes at sign-out with the rest.
- **The phone's `entitlements` table stays** (created by the first migration; no destructive migration on phones). Nothing reads or writes
  it; sign-out still wipes it, so an older build's rows go. Follow-up: drop it in a later migration if the schema is ever rebuilt.
- **Not Plus, so kept:** the Coach pilot's own daily message cap on the server (`CHAT_DAILY_MESSAGE_CAP`, default 500, a cost guard for the pilot's people,
  answered as an ordinary failed send since the restyle), and Web Push subscriptions (`push_subs`, notifications, not billing).
- `docs/billing-readiness.md` is marked superseded; OPEN_QUESTIONS 14 is answered.

## Remove this plan (the owner's answer 5, its own PR)

- **One route, two methods, as the web app's own remove.** `GET /app/api/v1/plan/remove` says what would go; `POST` with
  `{"confirm": "remove"}` removes it (the house style of the native writes: POST with a confirm, like the web app's
  `POST /app/api/plan/remove` and `remove_plan`'s own `confirm`). The removal is `remove_plan` itself, run for every Daash plan
  code on the calendar from today on, so the native app, the web app and a chat remove exactly the same things: sessions from
  today on and their workouts; never a past session, a recorded run or a session Daash didn't make. The plan the app keeps
  (`native_plans`) goes with it, and only once Garmin's part is whole.
- **Every Daash plan, not only the one shown.** The block running now and a block planned after it (and the app's own plan,
  even when a newer plan from a chat leads) all go, as the web app's remove does: removing only the plan shown would leave Plan
  showing the next one, not the no-plan state the runner asked for. The confirm counts them all.
- **A plan Daash didn't make is never removed.** What the app calls a Garmin-led plan today is a Daash-labelled block read from
  the calendar (made in a chat), and Daash can remove it. A genuine Garmin Coach calendar (no Daash plan code) makes no plan in the
  app, and Remove answers it honestly: `reason: "not_daash"`, nothing removed, *"Change them in Garmin Connect."* The sheet says the
  same instead of offering Remove.
- **Partial failures as remove_plan has them.** Sessions Garmin refused stay on the calendar and are counted (asking again takes
  them); workouts left in the library after their dates came off are counted too (remove_plan can't find them again). The app
  says *"Not all of the plan was removed"* with Try again, and keeps drawing the plan.
- **App: feature-detected, never a broken action.** The plan screen asks `GET /plan/remove` whenever the plan was fetched; the
  link reads *"Change or remove this plan"* only when the answer says the plan can be removed. An older server's 404, a preview
  that fails (offline, Garmin busy) or a plan Daash didn't make keep *"Change this plan"* and no Remove. A 404 at the POST (the
  route went away) says *"This server can't remove plans yet."* and stops offering it.
- **Where Remove lives.** At the foot of the Life happened sheet the link opens, as red words (*"Remove this plan"*), not a red
  fill: the sheet's one fill stays its primary (*"See the new week"*). Red is allowed there because it is destructive; the token
  lint's destructive labels and the matrix's red check name it (and the confirm's *"Remove plan"*).
- **The system's destructive confirm.** `Alert.alert` with *"Keep plan"* (cancel) and *"Remove plan"* (destructive), its message
  built from the preview's numbers: what comes off the Garmin calendar and between which days, the planned sessions not on the
  watch yet, what stays (recorded runs, past sessions, sessions Daash didn't make) and *"This can't be undone."* The web build has
  no system alert (react-native-web's `Alert` does nothing), so there the same words and buttons are drawn over the screen
  (`ui/ConfirmDialog.tsx`, one description for both); the PR's screenshots show that web stand-in.
- **After a removal.** The phone's copies of the plan (`plan:*`, its held weeks, `today:*`, `progress:*`) are deleted, Plan and
  Today fetch again (`planChanged`), the sheet closes and *"Plan removed. Your recorded runs stay."* is announced; Plan shows
  *"No plan yet"*. Fixture mode removes the sample plan for the session (`?removeold=1`, `?removegarmin=1`, `?removefail=1`,
  `?removepartial=1` and `?removeoffline=1` are the browser checks' switches; real data never reads them).

## Today's Not feeling 100%: the web app's, ported (4 Dec 2026)

- **What it is.** The web app's Not feeling 100% (fe01b96, 31685cd, e65c161, 164c56d, 32d9215; APP.md), which the Today
  restyle (db273de) dropped by pointing the card's button at the native *"other ways to spend the day"* sheet. The card's
  *"Not feeling 100%"* now opens the server's sheet: `GET /app/api/not100/{date}?from=today&schedule_id=` words every choice
  for the session's own day, by its kind (a hard session: Make it easy, Lighter run, Swap, Skip; an easy or long run: Lighter
  run, Swap, Skip; *"Back to the original"* first for a session already changed), with the 2, 3 or 5 days off behind a quieter
  *"Need a few days off?"* link and, for the Coach's people, *"Ask the coach"*. *"Change my week"* posts the one picked; the
  answer's words and the watch's go in the toast with Undo (`POST /app/api/not100-undo`), and Today and Plan fetch again. The
  app works nothing out: `garmin_mcp/feeling.py` and `app.py` do, as for the web app.
- **When it shows.** Only when the server offers it: `v1/today`'s session carries `not100 {prominent}` and `scheduleId` for a
  session on Garmin's calendar, today or later, not run, not a race (`app.not_100_offer`). On a back-off day the button stands
  out (the warning colour and its icon, never a fill); it never acts by itself. A stored session not yet on Garmin gets no button.
- **On a Plan session's screen too (4 Dec 2026).** The web app's session screen has it between Move and Ask; the native one now
  has *"Not feeling 100%"* in a row of its own under Move, Swap and Skip (three buttons already fill 411 dp, and the row holds
  at 200% text), and Ask the coach stays in the Coach card. It shows when the server offers it for that session
  (`v1/plan` and `v1/plan/week` sessions carry `scheduleId` and `not100`, from the same `app.not_100_offer`; a past, recorded,
  rest or race session, or one not on Garmin's calendar, has neither) and opens the same sheet, provider and `not100.ts` at
  `/plan/not100?id=` in the Plan stack, counted `from=session`. The Not feeling 100% provider and its toast now sit at the app's
  root, so a change made from Plan or Today toasts wherever you are; after a change or Undo Plan and Today both fetch again, and
  the sheet closes back to the week. Sample data: `features/sample/planVM.ts` gives every on-watch session from today on the
  offer, and `sample/not100.ts` words it. The session screen is `plan/session/[id]`, so it is in the matrix as *Session detail
  · on the watch* beside *Not feeling 100% · from a session*.
- **The phone's own date, not the server's (4 Dec 2026).** A runner in Seoul at 07:00 is on the server's previous day (22:00 UTC),
  so the server offered yesterday's session as today's and ran *"That day has passed"* a day behind. Now `X-Daash-Today` and
  `X-Daash-Timezone` (both sent on every call) feed one helper, `clock.person_today`, which `native._today` and the not100 routes
  (`app._feeling_parts`, `not_100_options`, `not_100_apply`, the swap and totals words) both use. Order: a valid date within one
  day of the server's UTC date; else the zone header; else the stored zone; else the server's day as before. A date further off
  than a day, or anything that isn't a date, is ignored, as is an unknown zone; neither header is logged or counted. The PWA
  sends neither (it would be one fetch wrapper line, but its stored zone already answers, and the web Today is untouched), so it
  is unchanged. `tests/native_api_test.py` runs a Seoul runner at 07:00 Wednesday (Tuesday 22:00 UTC): with the date, with only
  the zone, with only the stored zone, with nothing (the old behaviour), a far date, and rubbish. The Coach's `_today` uses it too.
- **Garmin refuses.** A `502 {watch_failed}` changed nothing: the card says *"Couldn't update your watch"* with Retry and Dismiss,
  kept on the phone for 24 hours as the web app keeps it (not with sample data). Retry posts the same choice with `retry: true`.
- **Counted by the server.** `app_not_100_opened` and `app_edit {action: not_100, choice}`, as for the web app, with
  `layout: native`. The feeling-first sheet tried on this branch (and its `not_feeling_100_used` event) is gone.
- **The other ways to spend the day are gone (4 Dec 2026, owner's call).** The native sheet (`/today/options`: Go as planned,
  Make it easier, Swap a day, Rest and recover through the watch queue's confirm), `OptionsSheet`, `optionsFor`, `TodayOption`,
  the Today model's `options` and the sample's, its matrix files and its tests are deleted, after a dependency check that left
  these in place because something else uses them: the proposal kinds `life` and `trim` (Life happened, Progress trim); the
  `easier`, `rest` and `swap` request kinds and their generators (the Coach's pending actions open them through
  `watch.propose`, and the contract and queue tests hold them); NewWeekScreen and its three routes (Today's plan-start offer,
  Plan, Coach); the confirm sheet, `LifeSheet` and the send toast; the Plan session's Swap and Skip and Plan's move sheet.
  The server still sends `options` and `readiness.recommended` on `v1/today`; nothing in the app reads them now, and removing them
  is a server change left for a later clean-up. The send flow that used the sheet (flow tests 1 and 5, e2e flow 1, the send-toast
  text check) now goes through a session's Swap: Plan session, Swap, a day, the new week, the watch confirm, the send. Today's
  Not feeling 100% needs no watch confirm (the server applies it and the toast says so), so it keeps its own tests.
- **Sample data.** `features/sample/not100.ts` answers as the server does from the sample's week (synthetic); nothing is written,
  so the week looks the same after a change. `EXPO_PUBLIC_DAASH_WATCH=fail` makes the first change a refusal.

## Coach memory merged into What the coach knows (Dec 6)

- **One list, the server's.** The phone's Coach memory (Training preferences with the Coach off) and the server's
  "What the coach knows" were two lists; now there is one, kept by the server (`coach_memory.py`, `coach_notes`: 12 lines of
  140 characters, encrypted, in every Coach prompt). You has one row, *What the coach knows* (*Training preferences* with the
  Coach off), into one screen (`you/memory.tsx`). The old kinds stay as an optional `kind` on each line (goal, days, injury,
  preferences, travel, tone, note), drawn as small headings with the old labels; the coach's own lines have none and sit under
  *From your conversations*. The prompt labels a line with its kind ("4. Goal: …").
- **By hand.** Add (pick a kind, type one line) saves straight to the server (`POST /app/api/chat/memory/add`, the coach's
  limits, refusals by code). Each line has Forget; Clear memory (Coach on, behind its confirm) is `DELETE /app/api/chat/memory`.
  Editing a line in place is gone: Forget and add again. The chat's "Saved to memory" Edit opens the list.
- **Coach off.** The list, Add, Forget and Clear answer anyone signed in, with the kill switch on too, so Training preferences
  keep working; only a Coach card's Save needs the Coach. Tone stays hidden with the Coach off. The server unreachable shows
  the failure, never an empty list.
- **The move.** On launch the phone's `memory_items` are copied up oldest first and each removed from the phone once kept (a
  duplicate counts as kept). Offline it stops and tries again next launch. What doesn't fit (over 12 lines, or over 140
  characters) stays on the phone, listed as *Not saved yet* with Forget, and moves up on a later launch once there is room.
  `?memory=full` (web, sample data only) shows that state for screenshots.

## Coach follow-ups, how a run felt, checked changes and the weekly review (Dec 18)

- **Follow-up chips.** Up to three under a finished reply, only the latest one (a reply the runner has written after has none;
  the server sends them on `done` and on the latest reply of `GET /app/api/chat` only). Chosen on the server by rule from what
  the turn did (`coach_followups.py`: run review, eased run review, weekly review, proposed change, readiness, plan, other),
  never a model call. Fixed words in the runner's language (English and Korean today), never words from the reply. Tapping one
  sends it as an ordinary message with `starter: true` and `followup: <kind>`; the server accepts the kind only when the words
  are that chip's. It counts toward the day's messages like any other (the cap counts every runner message). Counted as
  `coach_followup_tapped {kind}`.
- **How did that feel?** Easy, OK, Hard or Very hard and an optional one-line note (140 characters), per person and run
  (`run_feel` table, note encrypted like coach notes, deleted with the account by `forget_chat`). On Run detail with the Coach on
  (above Ask the coach) and under the Coach's latest run review. `GET/POST /app/api/chat/feel`. The run review block gets
  "Runner's feel: hard. Note, in their words: …", and the Coach's context lists recent runs' feel. It is an observation: the
  health rule stands (no diagnosis; pain goes to a GP or physio, stop if it gets worse), and lasting detail is offered as a
  coach note through the usual Save card. Counted as `coach_feel_saved {level, has_note, where}`.
- **One checked change.** A run review, a readiness answer or a weekly review may propose at most one change, as the usual
  card (Confirm on the web, the diff and watch confirm on the phone). Daash first works out which moves pass its plan rules
  (`coach_offers.py`: no two hard days in a row, nothing hard within 2 days after a race, a long run never next to a hard day,
  races and done sessions never move, only within the week, only from today on, and nothing that adds a plan_checks note) and
  gives the model that list; a proposal outside it is refused in the turn. No passing change: none is offered. Counted as
  `coach_change_offered {source, tool}`.
- **Review my week.** A chip on Sundays and Mondays, first among the starters and last among the follow-ups, also over a
  conversation that isn't empty. The server builds the week block itself (planned against done, key sessions and how they went
  with the runner's feel, distance in the runner's units, readiness trend in words), then the model writes the review under the
  usual number budget and style rules. Typed asks ("review my week", "recap my training week") get the same. Counted as
  `coach_weekly_review_opened {source, applied}`.
- **Not built: the post-run push nudge.** The app has no push token on the server yet (`settings/push.ts`: nothing calls it
  until `POST /app/api/v1/push-token` exists), so there is nothing to send to. Left for when native push is wired.
- **Both apps.** The PWA (garmin_mcp/app/app.js) draws the same chips under the latest reply and the same feel form,
  under a run review and on a run's page with the Coach on (tests/app_coach_followups_test.js).
- **PostHog.** Only the four small events above; never message text, notes, feel notes or replies.

## Dec 18: the coach's take is part of the run, not a box under it

Bart, looking at Today after a run: "Should the insights be attached to the run so it's clearer?" Yes.

- **One unit.** With the Coach on, Today's Done today card holds the run's row (still the one button that opens the
  run), then, lined up under the run's words, the take, How did that feel? and "Ask the coach about this run".
  The separate "How it went" card is gone. Coach off: the row card exactly as before.
- **No second heading.** Bart (Dec 18 evening): heading, text, heading, text looked cobbled together, but it should
  still read as the coach's insight. So no divider and no caps label: the take is the run's next line in the secondary
  text colour, led by "Coach’s take" in semibold; How did that feel? is a quiet sentence-case question.
- **The take says something new.** The old line ("12.0 km at 5:06 /km, heart rate 126 on average") repeated the row
  above it. The take (coachNote.ts `afterText`) is what the run showed beyond its distance and pace, from the server's
  own analysis (a rep off target, reps cut short, the easy-run trend, the comparison with last time, a rep note, heart
  rate against the easy range; a race's story), then what it means (one session doesn't change the plan; a race's
  recovery note) or what a run like it is for. Rule-based, no model call; every number is the server's.
- **Same review on the run's page.** Run detail puts the same block right under the verdict (no card), with How did that feel?
  and the screen's one primary, Ask the coach (they were at the end of the page).
- **Both apps, same words.** The PWA draws the same block in its Done today card (from the run's own analysis, fetched
  and cached as the run page's) and at the top of the run's page. Since Dec 28 the words come from the server; see
  "The server writes the take" below.

## Several Coach changes on one card (Dec 22)

- `change_several` is one card for a list of moves, removals, library workouts put on a day and deletions. The web
  app's Confirm runs the list on the server.
- **The rule that the phone never confirms through `/action` stands.** Where every change is a move or a removal of a
  session on the plan, the server sends the list as a whole `proposal` (`native.changes_view`): Review opens the shared
  diff, then the watch confirm, then the queue. `applied` settles the card once every operation went.
- A single move or removal the Coach proposes carries the same `proposal`, so it too is reviewed and sent from the
  chat. Before, its card sent the runner to Plan.
- A list that adds or deletes a library workout has no watch operation for it, so the phone finishes it in Plan.

## Did this help?, and what a question is counted as (Dec 22)

- The latest finished reply asks "Did this help?" with Yes and No until it is rated or the runner writes again. They
  are the same two thumbs, with words. Older replies keep the plain icons. Same on the web app.
- `coach_topics.label` is what is counted (`category` on the Coach's events, from Dec 22): more kinds of question, and
  what the turn did. `coach_topics.category` is unchanged, because the Coach acts on it.

## A quick reschedule is made straight away, with Undo (Dec 22)

- A move or swap inside one week that the runner told Coach to make goes at once, and its card has Undo instead of
  Review. It is the same rule as a drag in Plan (Dec 15). Everything else keeps the proposal, the shared diff and the
  watch confirm. The rules are the server's (`garmin_mcp/coach_direct.py`; "A quick reschedule" in APP.md).
- **The phone still never confirms through `/action`.** It sends `direct: true` with the message to say it can show
  the card; the server makes the change and sends `made`. The only new decision the phone sends is `undo`.
- `made` and a finished undo call `planChanged()`, so Plan and Today ask for the plan again.

## What each run is for (Dec 23)

- Every planned run says what it is for, before it is run: a headline and a line under the title on the session
  screen, set as a finished run's verdict and take are. The same words on the web app. Shown with the Coach on or off.
- The words are fixed and live on the server (`garmin_mcp/purpose.py`), one entry for each kind of run. No model call.
- The kind comes from the session's type, then its name, its note and its reps. The raw name is read, because the title
  shows Sub-T as Threshold: a session named Sub-T is explained as sub-threshold, one named Threshold as threshold.
- Speed follows Daniels' repetitions: reps up to 2 minutes with at least 1.5 times the rest. With no steps to read,
  200s to 400s in the name are speed too. On shorter rests the same reps are VO2 max work.
- No guessing: a run whose name and steps don't say what it is shows no purpose. Easy and threshold have to be in the
  name, because the type is also what an unknown run, or any hard block, is given.
- Dec 30: titles are read in Korean, Spanish, Portuguese, French, German, Dutch and Italian too
  (`garmin_mcp/title_words.py`). Only words that mean one kind of run: a plain "carrera", "Dauerlauf" or "sortie" still
  shows nothing, and so does a title whose words disagree. Those words also set the type the purpose is read by, but not
  the session's own type, so its colour in the plan is unchanged. The purpose itself is still in English.
- Rides, strength and swims have none.
- Counted in PostHog as words from a fixed list, never a title. `run_purposes`: each person's runs in the next two weeks,
  once a week, a line for each kind and for each reason there was none. `run_purpose_seen`: a planned run opened, on the
  web or native app, and which kind it showed or `none`.
- On the phone the steps of a 10-rep session still fit on one screen. Move, Swap and Skip under them now need a scroll,
  so `plan-check.js` holds the steps to one screen, not the buttons.

## The server writes the take (Dec 28)

- The take said too little about the run: one figure, then a line that was the same for every run of its kind. It
  now says one thing the run showed (how pace and heart rate moved early to late, how the reps were paced, today against
  a month ago or the last session like it, a longest run in weeks), then what to do next time.
- **The server writes it** (`garmin_mcp/run_take.py`, `take` in the run's answer) and both apps draw it. The app's own
  wording in coachNote.ts and app.js, and the file that held the two to each other, are gone. An app on a server without
  `take` shows no take.
- **No take rather than a filler one.** Every number is one the analysis holds, no cause is given, nothing medical.
- Runs only. After a ride, a swim or another session the button says so ("Ask the coach about this ride").

## A ride opens (Jan 1)

- A ride in the activity list, or beside a day's plan, opens the run screen with its own cards
  (`mobile/src/features/run/RideCards.tsx`): power and heart rate over time and time in zones indoors, watts for each lap
  of a structured ride, speed every 5 km outdoors. What is drawn is the server's choice (APP.md, "A ride's screen").
- The app asks with `&ride=1`. An app from before this is still told only runs open.
- No "How did that feel?" after a ride, as on the web app.
