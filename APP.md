# The Daash companion app

The calendar is the home, the watch is the output, and the AI is a door. The
app is the daily place to see, check and lightly adjust the plan that Claude
or ChatGPT built. It has no chatbot and makes no model calls: "Ask Claude"
opens Claude with the context filled in. One deliberate exception: the coach
(chat) below, for every signed-in person since Dec 4 (the kill switch
`CHAT_PILOT_OPEN=0` takes it back to `CHAT_PILOT_USER_IDS` only), and for the
same people the native app's Coach lines (`coach_lines.py`).

Designs: `design_handoff_daash_mvp_v2` (pass 2, with the desktop screens
3a to 3c). This file says how the app plugs into what the server already does.

## One plan, three surfaces

There is no app copy of the plan. Today the plan's source of truth is the same
one every MCP tool reads: the workouts and schedule on the person's Garmin
calendar, read through `get_plan` and `get_session` (see PRODUCT.md, "Plans
are not stored by Daash"). The app reads those same functions and writes
through the same tools Claude uses, so a change from either door is what the
other reads next, and the watch gets it at its next sync.

| App action | What it calls | What Claude sees next |
| --- | --- | --- |
| Today, Session preview | `get_plan`, `get_session`, `get_readiness` | the same answer |
| Session analysis | `get_activity_details`'s inputs (laps, recording) and the workout | the same run |
| Move | `unschedule_workout` then `schedule_workout` (the plan's own `how_to_adapt`) | the session on its new day |
| Easier | a copy of the workout for that day only, each rep a third shorter, same pace, swapped in with `unschedule` and `schedule` | the easier session on that day, every other week unchanged |
| Undo easier | the original workout scheduled back, the copy deleted | the original session |
| Send again | `unschedule` then `schedule` on the same day | unchanged plan |
| Not feeling 100% | for the session being viewed (today or later, never a past one), three or four choices by its kind: a hard session offers make it easy (an easy run of the same time), a lighter run (same pace, a fifth shorter), swap with a later day this week, or skip this run; an easy or long run offers the last three (an easy run swaps onto a free day). A quieter "Need a few days off?" link under them opens 2, 3 or 5 days off; each is the writes above, by the rules in `garmin_mcp/feeling.py`, and answers what reached the watch | the week as changed; one Undo puts it back |
| New workout (Plan), or Edit first on a Coach's proposed workout | one workout, step by step, sent through POST /app/api/v1/watch/ops as daash.workout.v1 (the native app's send, checked whole by domain/workout.py); a Coach card is then settled with chat/action {decision: "applied"} | the workout on its day |
| Mark done | not built: Garmin decides done from a recorded run | |

Not feeling 100% is worded for the session being looked at ("Sunday's 12 km
becomes 9.6 km"), not the calendar's today. It keeps the plan checker's rules: no two hard days in a row,
nothing hard in the two days after a race, the long run never next to a hard
day, races never moved, nothing moved out of its week. It is offered for
today's session and later ones, never a past one, stands out on a day Garmin
reads readiness as low, and never changes anything until a choice is
confirmed. Days off that reach into an A race's taper or race week carry a
gentle note to ask the assistant, and stay allowed. Its words are
for a busy, tired or flat day and say what changes: nothing in it is about
injury or medical.

Why a copy for Easier: `create_plan` schedules one workout on every date it
repeats, so editing it in place would make every week easier. The copy keeps
the plan code in its name, so the plan still counts it, and carries a line
naming the original ("Made easier in Daash from workout 555002."), so Undo
needs nothing stored by the app.

When PRODUCT.md's Phase 1 plan store lands, it replaces the Garmin calendar
under all three doors at once. The app does not need to change, because it
only knows the API below.

## Where it lives

- `garmin_mcp/app.py`: the app's routes on the hosted server.
  - `GET /app`, `/app/*`: the web app, static files from `garmin_mcp/app/`.
  - `GET /app/api/today`, `/app/api/session/{date}`, `/app/api/run/{activity_id}`,
    `/app/api/plan?week=`, `/app/api/crew`, `/app/api/you`:
    JSON shaped for the screens, built from the tool functions.
  - `POST /app/api/session/{date}/move|easier|undo|resend`: the edits above.
  - `GET /app/api/not100/{date}`: what each Not feeling 100% choice would do to
    that day's session, said before anything changes, plus a "Talk it through"
    link that opens Claude or ChatGPT with the week filled in (the app calls no
    model). `POST` the same path with `choice` (original, lighter, easy, swap,
    skip, days_off) and `days` to make it; the answer says what reached
    the watch (`watch`, `watch_said`) and carries the steps that undo it, which
    `POST /app/api/not100-undo` takes back, so nothing is kept on the server.
    If Garmin refuses a step, the change is put back and the answer is a 502
    with `watch_failed`, which the app shows as "Couldn't update your watch"
    with Retry.
  - `POST /app/api/you/times`: your usual run times, as the crew uses them.
  - `POST /app/api/you/delete`: delete the account, the same as `/disconnect`.
- `garmin_mcp/analysis.py`: planned against run for one session, worked out
  from the raw laps and the workout's steps. No model, so the same run always
  gets the same verdict, and every number comes from the same laps so they add up.
  A treadmill run corrected in Garmin (Calibrate & Save, or an edited distance) has only its
  total changed there: `garmin_mcp/calibrated.py` scales the laps and recording to it first.
- `garmin_mcp/run_detail.py` and `run_view.py`: the run screen's one analysis,
  read by the web app and the phone app alike (see "The run screen's
  analysis").
- `garmin_mcp/app/`: the web app. No build step, like the in-chat cards in
  `garmin_mcp/ui/`: plain ES modules, one stylesheet, Geist bundled locally,
  a manifest and a service worker so it installs to the home screen.

## Sign-in

There is one Daash account per person, and every door signs in to it. Three
ways in, the first two without Garmin:

1. **A link from a chat.** The plan and session cards' Open in Daash, and the
   app card after a workout push, carry a single-use code (15 minutes, stored
   as a hash). Tapping it opens the app already signed in as the person who was
   talking to the assistant: nothing to type, no email. A used or expired code
   falls back to the sign-in below, on the screen the link was opening.
   Counted as `app_signed_in` with `method=deep_link` (`magic_link` for a link
   in the weekly email, `email` for the code below).
2. **An email code.** "Already use Daash? Your email" sends a 6-digit code to
   the address the account is under, using the same codes, limits and mail as
   the sign-up step (`store.new_email_code`, `support_mail.send_code`). The
   answer is the same whether or not the address has an account.
3. **Sign in with Garmin**, for someone new: the server's own OAuth 2.1 with
   PKCE, through Daash's Garmin page. The app is a client of its own,
   `daash-app` (`oauth.APP_CLIENT_ID`), registered at start-up. Registration
   hands out random ids, so nobody else can be it, and its sign-ins back to
   its own callback skip the consent page. Any other client pointing at the
   same callback still gets consent.

   The iOS and Android app (mobile/) is the same client, with a second
   callback on its own scheme, `daash://oauth/callback` (`oauth.NATIVE_CALLBACK`).
   It opens `/authorize` in the phone's browser sheet with PKCE; the password
   route and Garmin's own page both hand straight back to the scheme, Garmin's
   page after an email step (Continue, no consent wording) when no email is
   on file. No other client may register the `daash` scheme, whatever
   `GARMIN_MCP_STRICT_REDIRECTS` says.

All three issue the same tokens as Claude's connector, against the same
account (`_finish` keeps one identity per email), and a refresh token lasts a
year, so a phone signs in once. Existing connections in Claude and ChatGPT
are untouched.

`SessionBinding` turns a bearer token into that person's Garmin session, crew
membership and official-API context for `/mcp`; it does the same for
`/app/api/*`, so every tool function runs exactly as it does for Claude. The
sign-in routes under `/app/api/sign-in/` are the only ones without a token.

## Build a plan, without the chat

`#/build`: seven steps (your running lately, races, the goal, days, how much,
injuries, style) and a preview with every week's distance, then "Put it on my
Garmin", which calls `create_plan` with what `plan_builder.create_args`
returns. No model calls, and nothing is written before that tap, which needs
"I'm 18 or over" ticked once on the phone. Weeks run Monday to Sunday and a
goal race falls on the last Sunday. A plan left part way is kept on the phone
for 14 days and Plan offers to pick it up. Today's empty state, Plan's empty
state and the next-block card open it; so does Today's card for a race added
to the Garmin calendar, with that race as the goal. daash.run's "Just the
app" opens `/app/#/build`, whose sign-in screen leads with Sign in with
Garmin.

- `GET /app/api/build`: what Garmin knows (4 weeks of running, the longest
  run, how long they've run, predictions, races on the calendar in the
  plan's window), kept 15 minutes. `?replace=1` starts it next Monday in
  place of the plan running now.
- `POST /app/api/build/plan`: goal times, the amounts and the preview from
  the answers so far. Writes nothing.
- `POST /app/api/build/send`, `GET` to follow it: puts the plan on the
  calendar in the background, removing the replaced plan's sessions from its
  start first; a retry sends only what's missing.
- `POST /app/api/plan/remove`: takes the plan running now off from today.
- `GET`/`POST /app/api/race-prompt`: Today's race card, its "Not now" and
  "Not a goal race".

Counted in PostHog: `app_build_opened` (where from), `app_build_step` (each
step the first time), `app_build_action` (back, jumps, the chart, blocked
steps, send, retry, where they land), `app_plan_built` (with why it failed),
`app_plan_removed` and the `race_prompt_*` events. Choices and counts only,
never a race's name, date or time.

On for preview accounts; `GARMIN_MCP_BUILDER=1` opens it to everyone. The
rules and what isn't built yet are in docs/plan-engine-spec.md.

## The doors between app and chat

- **Ask Claude / Ask ChatGPT** open `claude.ai/new?q=` or `chatgpt.com/?q=`
  with a prompt naming the session (date, name, workout id) or the run
  (activity id), and asking it to use Daash. The answer happens in the chat.
- **Get your plan** (Nov 23): with nothing planned (any sport) from today
  through the next 13 days, Today and Plan show two equal choices: "Build it
  with Claude or ChatGPT" (three steps here: race and date, weekly km from
  Garmin, days and long-run day; then a link that opens the assistant with the
  answers written out, `plan_chat_prompt`) and "Quick plan in the app" (the
  builder, `from=choice_today|choice_plan`). Which comes first is drawn once
  per person, 50/50, and kept (`store.plan_choice_first`). The app asks no
  model anything: it builds the link. Events: `plan_choice_shown` (first,
  screen), `plan_choice_picked` (option, position), `plan_form_step` (step),
  `plan_handoff_opened` (assistant), `app_plan_built` (from), and
  `plan_active_7d` (option, position, active, done_7d, ahead_14d), sent by a
  background check a week after the pick that reads the plan the way the
  weekly email does (`hosted.plan_checks_once`).
- **The app card** (Nov 23): when a workout reaches someone's watch, the
  tool's answer carries `app_card` (its text, a signed-in link to that week,
  a button label) for the assistant to show: on the first push for that
  person, and once more on a push 7 or more days later if they still haven't
  opened the app; never after that (`store.claim_app_push`). Someone never
  offered it gets it on their next push. Counted as `app_link_offered` with
  `reason` `first_push` or `reminder`. Not for an account on the official
  API alone, whose answers carry nothing past Garmin's data.
- **Open in Daash**: `get_session` answers carry `app_url`, the matching screen
  with a single-use sign-in code (`/app/#/session/2026-11-03?login=…`), and
  the session card shows an Open in Daash link. Preview accounts only, until
  the app is ready for everyone. The plan card's link is still to do.

## Share a session as an image (Dec 1)

A **Share** button on an upcoming session shares it as a clean 1080 x 1350
picture: the day (Today, Tomorrow or the date), the title, its kind, distance
and time, the shape of the session and up to six lines of structure, with a
small Daash wordmark. It is on the session screen (level with the way back), on
Today's next-session card, and as "Share tomorrow's run" when tomorrow has a
session. Not on a rest day, a finished run or a past day, and not inside a
confirm or send flow. The preview sheet has an **Include paces** switch (off
removes every pace, heart-rate and power number, from the title too) and a Dark
or Light look. The picture is drawn on the phone, on a canvas, from the session
the screen already holds (`shareModel` and `shDraw` in `app.js`). Miles follow
the app's own units (`X-Daash-Units`, `MILES`, `D()` and `U()`): the picture
reads the session's words as the server wrote them in the person's unit, and
converts only its km figure, so it says what the screen says. No server makes it
and nothing is sent to make it: only what the person sends reaches anyone. It
goes to the phone's share sheet as a PNG file (iOS 15+ and Android Chrome), or
downloads where files can't be shared. `share_session` is counted with `where`
and `include_targets` only. `tests/app_share_test.js` covers it.

## What is real and what is mock

Real: the plan and its sessions, steps and targets, shapes, week strip,
readiness, sleep, resting HR and HRV, the run's laps, splits and share image,
and every edit.

Not shown rather than mocked:
- on the session screen, when the watch collected the workout: Garmin's
  calendar says a workout is scheduled, not when the watch picked it up. The
  app says "Scheduled. Arrives at its next sync." The watch's model and its
  last upload are real, on You, from Garmin's last-used device;
- the "why this session" line when a workout has no note of its own.

Every screen is built; nothing is labelled "Not built yet".

You is real too: the watch and its last upload, which assistants hold a
live sign-in, units, heart rate zones and threshold pace from Garmin
(`get_fitness`), the goal race from the plan, the crew, and the account.

Crew is real, from `crews.week()`: the same matching the chat's crew card
uses (same day, a time of day they share, easy or long, a hard run always
alone). It never carries pace, heart rate, routes or distances. Opening
Today, Plan or Crew in the app refreshes your own runs in the crew from
your plan, as a Claude read of the plan does. Ask the group on WhatsApp
opens WhatsApp with "Easy run Tue morning? Ellie is out too. What time?" and
the crew's page link, or its invite code when the link is off.

## Differences from the designs, so far

- A step shows one target, pace or heart rate, never both: Garmin workouts
  made by Daash carry one target per step. A heart-rate miss can only be
  flagged on a step whose target is heart rate.
- Hard sessions are called "Threshold" or "Intervals", as the chat cards
  call them, not "Sub-T", so the two doors agree.
- Pace ranges are the workout's own, which `create_workout` widens to at
  least 5 s/km either side (4:00-4:08 is stored as 3:59-4:09).
- Readiness says "From Garmin" without a time: the time in the design is the
  watch's sync time, which Daash doesn't have.
- The week verdict on Today, the block verdict and the run verdict are worked
  out by rule, not written per week or per run. A past week counts as close
  to plan at 85% of its planned distance.
- Easier takes a third off each rep's distance (3 x 3 km becomes 3 x 2 km),
  rounded to the nearest 100 m, and leaves the pace alone. With no reps it
  takes a fifth off the main steps. Strength has no Easier.
- Recoveries are one "Jogs" row under the kilometre splits, as in the
  design; the kilometres are of the running only, so it all adds up.
- You:
  - It's short (Dec 23), by what people open: watch, connections, goal race,
    Back Daash with Pro and feedback, notifications, then rows into What the
    coach knows (`#/you/coach`), Training settings (`#/you/training`), the
    crew, and Settings and account (`#/you/settings`: assistants, theme, your
    data, the account, and Delete account alone at the end). Each tap is counted as
    `you_row_tapped` with one known word for its row.
  - "Sync now" is **Refresh**: Daash can't make the watch sync, only read
    Garmin again.
  - Export says "Not yet", since there's no export. Past runs say what's
    true for the account: read from Garmin as needed, or, on Garmin's
    official connection, a link to add earlier runs from Garmin's export.
  - Delete my training data and Delete account are one row, Delete account:
    Daash keeps no training history of its own apart from what the official
    connection sends, and there's no way yet to delete that alone.
  - Connect for Claude or ChatGPT links to daash.run; there's no page yet
    that adds the connector in one step.
  - No "Running since": Daash doesn't know it. No Terms link: there are none.
  - Week starts is always Monday, as Daash's weeks are.

## Desktop, 1024px and wider

- A top bar replaces the tabs: the wordmark, Today, Plan, Progress and You, Ask
  Claude (or ChatGPT) about this week, and your initial.
- **Today** is last week, this week and next as a calendar, from the same
  `get_plan` answer (`calendar` on `/app/api/today`), with the phone's cards
  on the right: Done today, the next session, readiness, the crew line and
  the week's verdict. Each day says which friends are out with you.
  **Drag a session to another day to move it**: the same move as the Move
  button. Done runs can't be dragged, and days already past refuse the drop.
  The next-session card drops Move there, as the design does.
- **A session or run opens in a 520px panel** over the calendar, closed with
  the cross or Esc, and never leaves the calendar. A run shows planned and
  run beside the splits, open. An edit made in the panel shows on the
  calendar at once.
- **Progress** is two columns: goal confidence, the plan, the tiles and weekly
  volume on the left; fitness, strength, load and records on the right.
- **Crew** is two columns: the matches and the invite on the left, the
  view-only calendar on the right with each person's initial and an AM, PM,
  EVE key.
- **Plan** shows the week and the block side by side; **You** sits in a
  720px column. Neither was designed for desktop.
- From 1024 to 1279px the same layout tightens (a 300px side column, smaller
  chips) so session names still wrap by word. Below 1024px it's the phone
  layout, centred.

## Not designed yet, used the nearest pattern

- Move from the session screen: a sheet of the next eight days as pills
  ("Pick a day. The watch follows."). On Plan, hold a row and drag it to
  another day; days already past dim and refuse the drop. A short tap still
  opens the session.
- Plan's week has arrows to the weeks either side, in the header where the
  design has Plan next week; Plan next week sits under the list, and only on
  the current week.
- A missed session: an amber "Not recorded" card on the preview and an amber
  ring on the week strip.
- No plan on the calendar: Today says so and offers Build a plan with Claude.
- A day with two sessions: the preview leads with the main one and links the
  other under "Also this day".
- Sign-in, signed-out and error states.
- Desktop: dragging sessions (its rules as above), Plan and You, and the
  calendar with no plan (the phone's "No sessions" card in the main column).
- Crew with no matches: a card saying runs that line up show there. Not in a
  crew: what a crew is, and Start a crew with Claude (joining with a code
  goes through the assistant too; for the Coach pilot both are Ask the
  coach). One crew per person, so several crews
  can't happen.
- Crew's grid places a Daash member's run at their usual time of day for
  weekdays or weekends; a run with no usual time fills all three slots.

## Progress

- `GET /app/api/progress` (web) and `GET /app/api/v1/progress` (native) are one answer, from `progress_screen.payload()`: the native
  plan payload with its `progress` extras, and the last 12 weeks of runs. It uses summaries and laps already kept. Laps
  missing for the last 10 hard and long runs are read behind the answer (`read_laps`), each once, for accounts whose laps are kept;
  `reading` counts them, and both apps ask again a few times until it is gone. A section with too little behind it is left out, and one that fails doesn't take the rest with it.
- What there isn't enough for yet is listed under "Still to come" with how close it is (`coming()`), and a section the runner's
  own running won't fill isn't promised.
- Every calculation, headline and spoken chart is the native app's (`mobile/src/features/progress`), bundled into `progress-core.js`
  by `npm run progress:web` in `mobile/`. Run it after changing those files; CI fails when it is behind. `progress.js` only draws.
- `tests/fixtures/progress_answers.json` holds the server's answers for four made-up runners, made by `scripts/progress_fixture.py`.
- Crew has no tab: `#/crew` is a page of You.

## The strength logger (Dec 28)

A strength session is logged set by set, in both apps: Start on Today or the session, a workout full screen over
the tabs, a saved workout, an exercise's history. There is no Progress tab here, so the Strength card, Exercises
and the history are in Plan; the settings are in You, Training settings.

- **One exercise, one row.** Garmin can send a superset with every round written out, each set a repeat of one.
  `fromSets` in `planned.ts` folds rounds back into exercises and marks a superset. In the workout each is its own card:
  the runner alternates, and the app never moves between them.
- **The rules are one set of files**, the native app's (`mobile/src/features/strength/*.ts`). `strength-core.js`
  is made from them: change them there, then `npm run strength:web` in `mobile/`. CI fails when it is behind.
- `strength.js` draws the screens and is loaded once someone is signed in. It keeps its state in localStorage
  (`daash.strength.*`), so it works with no connection.
- **Sync**: `POST /app/api/strength/sync` (`garmin_mcp/strength_log.py`). Only finished workouts go; the one in
  progress and the settings stay on the device. The later change wins, a deleted workout stays deleted.
- "Done" in the plan is drawn from this log. Garmin's calendar, Claude and Coach still see the session as open.
- **Exercises to add**: the ones done lately, 22 runner staples (`staples.ts`), and on a search Garmin's own list
  (`catalogueNames.ts`, about 1,100 names made by `scripts/strength_catalogue.py` from what garminconnect ships; CI
  checks it). It is in the app, so it works offline. A name in none of them is added as typed.
- **Equipment** (an exercise's menu, or a tap on BW) changes bodyweight to weighted and back. A plan that names no
  equipment takes the one used last time.
- Tests: `tests/app_strength_test.js`, `tests/strength_log_test.py`. Screenshots: `scripts/strength_shots.js`.

## The chat pilot (Nov 27)

A Chat tab that began as a private pilot. Since Dec 4 it is on for every
signed-in person (never a self-hosted `local` runner). Code in
`garmin_mcp/chat_pilot.py`; the tab in `app.js` under "Chat (pilot)".

- **The flag** is server-side. Open to everyone signed in by default.
  `CHAT_PILOT_OPEN=0` (or `false`, `no`, `off`) is the kill switch: back to
  the people in `CHAT_PILOT_USER_IDS` only, a comma list of PostHog distinct
  ids (the same ids `ANALYTICS_INTERNAL_IDS` takes) or email fingerprints, and
  off for everyone when that is unset too. `GET /app/api/features` answers
  `{"chat": true, "coach_enabled": true, "coach": {...}}` for someone who has
  it and `{"coach_enabled": false}` for anyone else (both with the deprecated
  `plus`); every chat route answers anyone else with the same 404 an unknown
  `/app/api/` path gives.
- **Routes** (signed in like the rest of `/app/api/`): `GET /app/api/chat`
  (the thread and the starter chips), `POST /app/api/chat/send` (the answer as
  server-sent events: `start`, `tool`, `delta`, `pending`, `made`, then `done`
  or `error`), `POST /app/api/chat/action` (`confirm` or `decline` one proposed
  change, `undo` one made straight away), `POST /app/api/chat/feedback` (`up` or `down`), `POST
  /app/api/chat/new` (a fresh thread; the old one is kept, anything it still
  proposes expires; no longer offered in either app since Dec 26).
- **Reads** are the MCP tool functions themselves (`server.get_plan`,
  `get_activities`, `get_readiness`, `get_sleep_data`...), offered to the model
  with the MCP tools' own descriptions and schemas. Nothing is registered as a
  tool, so MCP clients see no change. A tool's answer is cut to what the model
  needs (no card fields, a plan cut to last week through three weeks ahead,
  at most `CHAT_TOOL_RESULT_CHARS`) and never stored.
- **Writes wait for Confirm, except a quick reschedule** (next point). A write the model asks for is
  stored as a proposed change (a `chat_messages` row, `pending`) with a
  plain-English summary worked out by rule from the stored call, and shown as
  a card. Only Confirm runs it: one UPDATE moves it from pending to running, so
  it runs once, for its owner, within a day of being proposed, with no model
  involved. Decline cancels it. `delete_workout` and `remove_plan` keep their
  MCP preview: the first call (a read) names what would go, and the stored call
  carries the confirm it asked for. Moving a session is `app.move`, counting a
  run is `app.match_apply` (the Match buttons' own code).
- **A quick reschedule is made straight away, with Undo (Dec 22,
  `coach_direct.py`).** Only when the app sends `direct: true` (an older app
  keeps the card) and every rule holds: moves only, at most 4, every day in one
  Monday to Sunday week and none in the past, nothing done and no race, no new
  day with two runs, no plan rule or day limit touched, and the runner told
  Coach to make exactly that change (the model's `asked`, and words that aren't
  a "should I"). Anything else is a card with Confirm, and `coach_change_carded`
  says why. The rules decide, not the model. The same code as Confirm makes it
  and reads it back; `made` is sent as it starts and as it ends (one id). Undo
  is offered for 24 hours while the days it goes back to haven't passed, reads
  the plan again first, and refuses if a session has changed since. An older app
  reads an undone change as cancelled. `CHAT_DIRECT_MOVES=0` turns it off.
- **The crew (Nov 29)**: `get_crew` is a read, and `join_crew`, `update_crew`
  and `leave_crew` are writes like the rest, offered only where crews exist
  (the hosted server). `get_crew`'s answer reaches the model as named fields
  (`chat_pilot._crew_view`): the crew's name, invite code and page link (how
  the person invites friends), each member's name, usual times and runs by
  day, the runs that line up and the group message; never the card's own note,
  a by-hand runner's id, the raw page token, app links or beacons. A crew
  change is checked before any card (`_crew_problem`: a join needs a code or a
  start, one crew at a time, only the starter renames, sets the club run,
  removes someone or changes the page, the page alone in its own call, names
  no longer than the crew keeps (40 for a crew, 24 for a person), and a code
  is looked up first: no card for a code no crew has, a full crew or a name
  already taken there), and its card says what Confirm will do, with names as
  the crew will keep them: start a crew called X, join “Crew” (code Y), each
  detail changed, turn the page on (and who can see what), leave (and whether
  the crew goes too). `update_crew` and `leave_crew` take no confirm from the
  model: the card's Confirm is that yes, so the stored call carries it
  (`crew_confirm`; `update_crew` only for a page going on; a blank code is
  dropped so a start is stored as a start). The stored call also carries the
  crew it was proposed for (`crew_pin`), checked again on Confirm
  (`crew_still`): a card waits up to a day, so if the person has since left,
  joined or switched crews, or a leave card's "takes it over" / "deleted too"
  no longer holds, or the code now names another crew, nothing runs and the
  card says "Ask again".
- **What Coach plans (Dec 8, `garmin_mcp/coach_scope.py`)**: one-off sessions
  ("40 min tempo tomorrow", "easy 30 on my watch"), one workout a message, and
  changes to the plan that's there (move, swap, skip, shorten). Each card shows
  the days it touches before and after (`diff`: session names, worked out by
  rule from the plan already read, kept with the stored call as `_diff` and
  taken off before it runs) above Confirm. A second workout in the same message
  is refused, and `create_plan` is never offered. A whole plan, a race build, a
  block or a regenerated plan is caught by keyword rules before the model is
  called (`plan_intent`: never a message that reads as a one-off, a move or a
  question about the plan): the stream sends `handoff` first (stored as a
  `handoff` row, so the thread shows it again), and the model answers in a
  sentence or two with no tools. Its two buttons: "Build it in Plan" (the
  builder, `#/build?coach=1` on the web, `/onboarding/goal?coach=1` natively,
  prefilled with the race, its distance and its day when the message named
  them; "Start a new plan in Plan" with `replace=1` when a plan is running) and
  "Ask Claude or ChatGPT" (the connected assistant with the goal written out, or
  `COACH_CONNECT_GUIDE_URL`, default https://daash.run/, for someone connected
  to neither). Events, words never: `coach_handoff_shown` (one a button:
  `target` plan_builder or llm, `reason` race, block or new_goal),
  `coach_handoff_clicked` (`target`, through `POST /app/api/chat/handoff`),
  `coach_oneoff_created` (`sport`, `scheduled`, `via` coach_confirm or
  app_confirm). Empty-state chips: Put a 30 min easy run on my watch, I'm short
  on time tomorrow, adjust, Move my long run to Saturday, Am I recovered enough
  for a hard session today?, What's on my plan this weekend? The box says "Move
  a session, add a one-off, or check your data". Evals: `tests/coach_scope_test.py`
  and `scope_checks` in `tests/chat_pilot_test.py`.
- **The prompt** is short: today in Europe/London, this week's and next
  week's sessions (with their ids), the last six activities, today's readiness.
  The model is told to be brief, use tools for figures, propose changes rather
  than claim them, and give no medical advice. When something hurts it asks how bad
  (out of ten) and since when, then offers one change to the next few runs and names a
  physio: no diagnosis, no treatment, never that it's fine to run on. The answer
  ("about a 4, since Sunday") is recognised by the question before it
  (`_answers_pain`), so the rule is under that message too. `garmin_mcp/coach_pain.py`
  holds this by rule: in a reply about pain, a sentence that names a treatment or a
  condition, or says it's fine to run or to make up what was missed, is never sent (`coach_pain_held` counts them by
  kind), and a line says a physio is the person to see. `coach_pain.level` sorts
  what they report, never what the injury might be (Dec 30): "mild" (3 or less, a week at most) changes one hard or long
  run; "middle" (4 to 5 for a week, 3 or less for longer, or they can't say) gets a card Daash makes itself, today's and tomorrow's runs off and the
  week's other hard and long runs cut to 30 easy minutes (`Turn._propose_ease`, `coach_pain_ease`); "more" (6 or more, 4 to 5 for over a week,
  getting worse, limping) and "sudden" (a pop, swelling, numbness, can't take weight) take every run of the next seven days off, the long run
  included: the app adds the ones the model left on (`Turn._rest_week`, `coach_pain_rest` counts them), and a move is sent back. A test run that
  went well makes it one level lighter and one that hurt one heavier, though a good one never lifts a 6, a limp, worsening or a sudden one; when they
  haven't said how it went, Coach asks before any card. A new card for pain expires an older one for the same sessions. Chest pain, trouble breathing
  or fainting gets a fixed message to get medical help, with no model call. English
  and Korean. Someone ill is held to the same, with a GP in place of the physio, and
  Coach offers to take today's run off. `scripts/coach_chat_eval.py --health` asks the
  real model about 30 made-up cases and has a second model read the replies: run it
  before a deploy that changes Coach's prompt, model or these rules.
- **Storage**: `chat_threads` and `chat_messages` (store.py, `CHAT_SCHEMA`),
  one active thread a person, text and a change's arguments encrypted like the
  Garmin tokens. Deleted with the account. The model sees the last
  `CHAT_CONTEXT_MESSAGES` (20) from the last `CHAT_CONTEXT_DAYS` (7) as plain
  text, the runner's earlier-day messages starting with the day they were sent.
- **Guards**: `CHAT_DAILY_MESSAGE_CAP` (30 a day, counted from the stored
  messages; a 429 with a clear message), one reply in flight a person and
  `CHAT_MAX_CONCURRENT_TURNS` (24) across the server (a 429, code `busy`),
  `CHAT_MAX_OUTPUT_TOKENS` per model call, thinking included (4,096), `CHAT_MAX_REQUEST_TOKENS`
  per message (60,000: the latest call's whole context plus everything written,
  not each call's re-read context added up), `CHAT_MAX_TOOL_CALLS` per message
  (8; the same call twice in a message is refused, as the MCP loop guard does
  across calls). Past the size or the steps, the model gets one last call that
  must answer in words from what it found (`coach_reply_wrapped_up`), and a
  reply that still has no words is the plain "ran out of room" line.
  Timeouts on the provider (`CHAT_PROVIDER_TIMEOUT_S`, 30 s
  between chunks), each read (`CHAT_TOOL_TIMEOUT_S`, 25), the whole message
  (`CHAT_TURN_TIMEOUT_S`, 90) and a confirmed write (`CHAT_WRITE_TIMEOUT_S`,
  120). A stream that dies, or a phone that goes, saves what was said as
  `partial` (or `failed`) rather than leaving it hanging.
- **Daash Pro** (`garmin_mcp/pro.py`, off by default; its switches are listed at
  the top of that file). Free has 3 Coach messages a day, from the runner's own
  midnight, Goal confidence's score and estimated finish time, and every change to
  the plan. Pro, £4.99 a month or £49 a year, has 30 messages a day and the rest
  of Goal confidence: the reasons, the gap to the goal and what would close it.
  The server decides it the same way for every platform (`app.confidence_for`,
  and `chat/send`, which answers 402 `pro_required`). `allowance` on `GET chat`
  is today's messages, for any app; `pro` (prices, links, the renewal date) goes
  to the web app alone. The native apps read `GET pro`, the same standing without a
  price or a link, and sell nothing. The chat connector's tools are never
  gated. Every sign-in route can have Pro; `DAASH_PRO_ROUTES` can take one out, and
  its people then see the app as it was before Pro. Each account gets one trial of
  `DAASH_PRO_TRIAL_DAYS` (14; 0 for none) from the first time it opens the app once
  Pro is on for it: everything is open, three cards say it started, is ending and
  has ended, and it never restarts (`store.pro_trials`). Free's Goal confidence is
  sent as a teaser, with the gap and the first thing that would help written out and
  only headings for the rest: the locked words never leave the server. A
  subscriber whose watch login has failed for 48 hours is told in the app, and
  `pro_connection_broken` is sent once (`hosted.broken_pro_pass`). `DAASH_PRO=flag` makes the offer to whoever PostHog's `daash-pro` flag is on
  for, decided on the server (`garmin_mcp/flags.py`); the apps ask PostHog nothing.
  Tests: `tests/pro_test.py`, `tests/pro_pilot_test.py`, `tests/pro_trial_test.py`, `tests/flags_test.py`,
  `tests/app_pro_pilot_test.js`.
- **Memory**: the reply streams as it's written; nothing lives between
  requests but the rows, Garmin's fitness markers (an hour, per person) and, for
  run reviews, a small bounded map of earlier sessions' reps (below). Nothing
  else is kept per person.
- **Run reviews** (`garmin_mcp/coach_review.py`). A message that is a review of
  a run gets a compact, labelled block of context assembled on the server
  before the model is called, and a system prompt that says how a good coach
  answers. Other messages are exactly as before (apart from the trust rule below).
  - *Which messages*: Ask the coach on a run (the ask carries the run's id),
    or a typed question about a run ("how was my run yesterday?", "was my easy
    run too fast?"); never a starter, the week, or a change (`coach_review.detect`).
    A review phrase alone is not enough ("review my race plan", "how was my
    sleep before the race", "how was my gym session" are the usual flow): the
    message must be about a run the person did (a run word, or "my workout" or
    "my session", with a review phrase) and not about another sport, sleep, the
    plan or the crew. With no id the latest run in the last three days is found from the
    activities the prompt already read (`resolve_latest`: a named day picks that
    day's run, none if there was none); when no run matches, the usual flow runs,
    with no review structure. A ride or a gym session is not a run review: the
    usual flow.
  - *The block* (about a thousand tokens, 4,500 characters at most, plain text,
    no payload keys, ids or links): the run and what it was meant to be (the
    planned workout's steps and targets); the run's reps, splits and heart rate
    worked out into observations by rule (reps against the target range, the
    first rep against the last, heart rate across reps, drift in a steady run,
    "cut short"); conditions only when notable, with Daash's own note on them;
    the goal race, its date, target and days to go; the block's phase (race
    week at 0 to 7 days, taper at 8 to 14 days or the plan's own Taper); the last
    three sessions of the same type and how this run compares; the next five
    sessions; the readiness, HRV, sleep and load markers (today's, which
    the block says); and a "Verdict basis" line worked out by rule from the
    observations (inside its targets, over what it asked, cut short, slower in
    notable heat, slower in mild weather), so the verdict follows the numbers and
    a low readiness is said and a lighter session suggested. A part that could not be read is one short line, so the
    model can say once, at the end, what it could not see. It states
    observations, never causes (`tests/coach_review_test.py` runs the Coach's
    own `domain/coach_guard` over every fixture's block).
  - *Cost*: the run is read before the model instead of by it, and the turn keeps
    that answer so the model's own call for the same run is answered from it
    (`Turn.held`), the planned workout is usually cached, and for a hard or long
    run the laps of at most three earlier sessions are read in parallel (3 s cap,
    through the same cached read the run screen makes) and kept 24 hours per
    person in a `BoundedDict(2000)` of about 200 bytes each; a session with no
    laps is kept too, and one whose read failed for five minutes, so a review
    never re-reads them. Everything else is what the prompt already read. `coach_run_review`
    (PostHog) carries counts and sizes: source, resolved, parts, context
    characters, lap reads, latency. No text, no ids.
  - *The answer*: one verdict sentence and why it matters in this phase, two or
    three interpreting bullets, "One thing to work on:", "What's next:", under
    about 180 words (the prompt asks for fewer, as small models run long), never the numbers listed back: a budget of five figures in the whole answer, none in "What's next" (`RUN_REVIEW_PROMPT`, placed after the run block so it is the last thing the model reads).
    Uncertainty is said once, briefly, last.
  - *Units*: km, like the rest of the chat; a person on miles gets km figures.
  - *The native app's run debrief* (`coach_lines.py`, surface `run`, with its own
    hard limits) is a different surface and is unchanged. `coach_review.build` is
    its natural next input.
- **Hard days on other weekdays.** `change_hard_days` takes the weekdays (hard, with the kind, and rest) and
  `coach_days.py` works out the moves from the plan: whole weeks from the next Monday (or today, on a Monday), as many
  as fit on one card of 8. The answer tells the model which weeks it covers, which are left (race weeks, too few days)
  and any clash the days bring. Asked again once confirmed, it goes on from there. Counted by `coach_hard_days` (numbers only).
- **One day's run changed.** `change_run_day` takes the whole new run for one planned day. Daash makes it a two-step
  `change_several` card (the new run goes on, then the old one comes off), so it can't be half confirmed, other days
  with the same workout stay as they are, and if the new run can't be put on its day the old one is kept. In the
  native app the card points to Plan, as a change to a workout already did.
  A later version for the same run retires the earlier card (`expired`), so the two can't both be confirmed. A reply that
  says a new distance or day is proposed while only the earlier card waits is held back and sent back once to make the
  card (`reply_guard.new_change`).
- **No repeats.** The Coach's own earlier replies are in the conversation, and the model tends to read them back.
  `garmin_mcp/coach_repeats.py` (no model call) does two things. It adds a line under the runner's message: a
  bare yes is tied to the question it answers, to be done in that reply; something said rather than asked gets one
  or two short sentences; a question gets what is new. And it checks the reply a sentence at a time as it streams,
  dropping a sentence nearly the same as one in the last five replies, an offer to check something on a later day
  (the Coach can't start a conversation), what the change card already says, and, after a remark, known figures
  that suggest nothing. Words that follow a proposal claimed before its card exists wait until it is named. A reply is never
  emptied, a new figure always stays, and everything does when the runner
  asks for it again. Replies about pain or illness are left whole. `coach_repeat_cut` counts what went, by kind.
- **Trust.** Writes in this chat are proposals; a reply that says one is done is
  untrue, and the Coach says so only when it is. Three layers:
  1. The prompt: a write tool's answer is always "proposed"; saved, scheduled,
     moved, updated, deleted or sent to the watch is said only when the thread has
     a note that it was confirmed and done.
  2. A reply guard (`garmin_mcp/reply_guard.py`, every chat turn, no model call).
     The reply is checked a sentence at a time as it streams; a sentence that
     claims a completed change (first person "I've scheduled", "I moved", the
     passive "has been moved", "is now on your watch", a bare "Done." when a
     change was proposed this turn) is held back and one honest line is added
     ("To be clear, nothing has changed on your Garmin yet: the change I proposed
     is waiting for your Confirm."). A plain report of the plan ("A tempo is
     scheduled for Thursday") is not a claim, and neither is an offer, a question
     or a negation. A claim for a kind of change the thread already confirmed and
     read back, in the latest exchange (the actions after the runner's last
     message), is a report of it and passes; a change Garmin took that could not
     be read back is stored as `done_unverified` (the app shows it as done), and
     a claim of it is held with its own line ("Garmin accepted that change but I
     couldn't confirm it by reading it back"). Set `reply_guard.STRICT = True` to
     hold confirmed ones back too. The guard reads a clause at a time, so a hedge
     in one clause does not switch off a claim in the next, and it catches
     fragments ("Saved your tempo workout.", "It's been saved.", "Done - it's on
     your calendar."); an edit to the analysis ("I removed the first km from the
     average") is not a change to the plan. The stored reply is what was streamed. `coach_unverified_claim`
     (PostHog): count, kind, verb, whether it was a review, whether a change was
     proposed; no text. It is a net under the prompt, not proof: it prefers a few
     missed phrasings to rewriting an honest report (the table in
     `tests/coach_review_test.py` pins both sides).
  3. A read-back after Confirm (`chat_pilot.readback`). After the confirmed write
     runs, the matching read tool reads it back: `get_workout` for a created,
     updated or deleted workout, `get_session` for the day a session was put on,
     taken off or moved to, `get_plan` for a plan, the crew itself for a crew
     change. The thread then says "Done, and I checked it on Garmin." when it
     matched, that Garmin accepted it but it read back differently, or that it
     could not be read back (a read that fails or takes more than 10 s; for a
     removed plan only "no such plan" says it is gone, an outage says nothing; an
     edited workout's steps are compared step by step, and steps that cannot be
     compared are not called confirmed). The write
     is never run again; a change with no read tool (how a run counts) is not called
     done. The confirm answer carries `verified` (`yes`, `differs`, `unreadable`,
     `unchecked`) and the app's toast follows it.
- **The run-review eval.** `scripts/coach_review_eval.py` and ten synthetic
  fixtures in `tests/fixtures/coach_review/` (a hit, a miss, too fast, heat, humid
  drift, race week, base phase, a fast first rep, thin context; generated by
  `scripts/make_coach_review_fixtures.py`, with the shapes the real producers
  give). `--dump DIR` writes each fixture's exact model input, the old flow's
  (`<id>.before.json`: the old system prompt kept in the script, the question and
  the raw run as the old flow handed it back) and the new one's (`<id>.after.json`),
  deterministically and with no model. `--live` calls the configured provider (the
  `CHAT_*` settings) and writes real answers to
  `tests/fixtures/coach_review/outputs/<id>.before.txt` and `.after.txt`;
  nothing writes them by hand, and tests never call a provider. `--check`
  validates every after answer (`--strict`: all ten, with their before answers,
  none stale): a one-sentence verdict that opens the line (whole words, in its
  first six) and fits the run's read by rule (a quick first rep is not "Spot on";
  "Slightly hot" only when the conditions were notable; a cut-short session says
  so), at least two bullets with at least one that interprets (not a list of
  numbers), "One thing to work on:", "What's next:", a forward cue, no more than
  180 words and five figures (the race's own name excepted), no claim of a
  change, nothing the Coach's reply guard rejects, no reassurance about the body,
  a bullet that does not contradict the observations, a low readiness mentioned
  with an offer to ease, uncertainty brief and last. An answer is judged only
  against the inputs it was written for (`outputs/manifest.json` holds a digest
  of each); one written for an older prompt or context is reported STALE until
  `--live` writes it again. To regenerate the snapshots:
  `CHAT_API_KEY=... .venv/bin/python scripts/coach_review_eval.py --live`, then
  `--check --strict`. The check is structural, so a regenerated set passes the same
  rules without being identical.
- **Provider**: `CHAT_PROVIDER` `anthropic` (default, `claude-haiku-5-5`),
  `openai` (`gpt-4o-mini`) or `gemini` (`gemini-2.5-flash`, through Google's
  OpenAI-compatible endpoint); `CHAT_MODEL`, `CHAT_API_KEY` (or the provider's
  own `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`), `CHAT_BASE_URL`,
  `CHAT_EFFORT` (Claude only, `low`; empty sends none). Raw HTTP over the
  `httpx2` the MCP SDK already brings, so no SDK is added. Cost is estimated
  from list prices in `chat_pilot.PRICES`, or `CHAT_PRICE_INPUT_PER_M` and
  `CHAT_PRICE_OUTPUT_PER_M`.

**Coach and Ask the coach (Nov 29).** For the pilot's people the tab, its
screen and its messages are called Coach (`#/chat` still opens it; `#/coach`
too). Every Ask Claude or Ask ChatGPT on a screen becomes "Ask the coach",
with a small "Open in Claude" or "Open in ChatGPT" under it that does what Ask
always did (the Ask sheet). Ask the coach opens Coach with a question in the
box, focused and not sent. The question is worded on the server next to the
Ask link it stands beside (`coach` in the screen's answer, from `app._coach`,
sent only to the pilot's people): in the person's words, with no ids and no
"Use Daash to". What the Coach needs to find the run, session or week goes as
`coach.context` (`activity_id`, `workout_id`, `schedule_id`, `date`, `week`),
which the app sends with the message (`source: "ask"`, `where`, `context`)
only while what's sent is still that question: edited or added to is fine,
but emptied, or replaced by something else (most of its words gone, as a
paste-over does), it goes as a typed message with no context.
`chat_pilot.ask_context` keeps only whole-number ids of up to 15 ASCII digits
and real dates, dropping anything else rather than failing.
`chat_pilot.ask_note` adds it to what the model sees for that turn; the
thread keeps only what the person sent. With no plan, Get your plan's chat
choice is "Build it with Coach" (the same build question; still counted as
the `chat` choice in `plan_choice_picked`), with "Or build it in Claude" (or
ChatGPT) under the choices leading to the three steps as before. The desktop
top bar's Ask the coach takes its question from `/app/api/features`
(`coach.text`, `app.TRAINING_COACH`) and isn't drawn on Coach itself, where
it would replace what's being typed. In Not feeling 100%, the question names
the session's own day ("today", or "Sunday's session") and the taper note
says "consider asking Coach". With no crew, Start a crew is Ask the coach
("Help me start a crew with my friends.") and joining with a friend's code
is "Ask the coach to join with it" ("I have a crew code from a friend. Can
you help me join?", sent as `join.coach`), each with Open in Claude (or
ChatGPT) under it; in a crew, its week has an "Ask about your crew" card
("Who in my crew is running this week, and when could we run together?",
the week as context), which the screen didn't show before. The questions
are `app.CREW_START_COACH`, `CREW_JOIN_COACH` and `CREW_WEEK_COACH`. Without
the pilot nothing changes. Counted: `app_ask_coach_clicked` (`where`)
and `chat_message_sent` with `source` (`ask`, `starter` or `typed`) and `where`.

Counted in PostHog: `chat_opened`, `chat_message_sent` (`starter_used`,
`matched_tool`: the first tool the model called, to set beside MCP's
`tool_called`; from Nov 29 `source` and, for an ask, `where`), `chat_tool_called` (`tool`, `ok`), `coach_moves_joined` (`steps`), `coach_change_applied` (`tool`, `steps`, `steps_made`, `readback`), `coach_change_undone` (`steps`, `steps_made`, `readback`, `blocked`), `coach_change_carded` (`why`, `steps`), `chat_write_confirmed`,
`chat_write_declined`, `chat_response` (`latency_ms`, `input_tokens`,
`output_tokens`, `est_cost_usd`, `model`), `chat_feedback` (`value`). Never
what was said. The same tokens, model, cost and time are logged on the server
and kept on each answer's row. The website sent a different
`chat_message_sent` until Oct 1: count the pilot's with `$lib =
'garmin-mcp-hosted'`.

`scripts/chat_replay.py` sends one prompt for each of the six most-used MCP
tools through the real endpoint as the allowlisted account and prints tools,
tokens, latency and cost per request; proposed changes are declined unless
`--confirm`, and name dates ten weeks out. Locally:
`DEMO_CHAT=1 CHAT_API_KEY=... .venv/bin/python scripts/app_dev.py`.

## The native app's API (/app/api/v1/*)

`native.py`: the iOS and Android app's screens, behind the same bearer check
as `/app/api/*`, registered before the web app's own files. Built from the
same tool functions and Garmin reads, worked into numbers by the engines in
`garmin_mcp/domain/` (readiness, load, paces, predict, adjust, proposal,
onboarding, postrun, connections). No model behind any number: the Coach's
lines (below) are the only model text, and only for people who have the
Coach.

| Route | What |
|---|---|
| `GET v1/today` | readiness from sleep, HRV and load, the next session this week, the week strip |
| `GET v1/plan` | last week to three ahead, with steps, the block, the load chart and the prediction |
| `POST v1/plan/propose` | easier, rest, swap, Life happened, trim: a proposal, read only |
| `POST v1/watch/ops` | the only write: one operation the person confirmed, idempotent by its id |
| `POST v1/watch/synced` | which accepted operations the watch has synced since |
| `POST v1/onboarding/import`, `v1/onboarding/plan` | 12 weeks of runs read, then the plan; nothing goes to Garmin |
| `GET v1/runs`, `v1/runs/{id}` | runs of the last 12 weeks, and one run worked out; `v1/runs/{id}?detail=1` is the run screen's analysis (below) |
| `GET v1/connections`, `POST .../priority`, `.../keep-apart`, `.../request` | Garmin's card and the runner's choices |
| `GET v1/entitlements` | `{tier: "free"}` for everyone: nothing is sold yet |

Kept on disk: the onboarding plan (one row a person, so weeks 2 onward show
as not on the watch without being written to Garmin), each watch operation
by its id for 30 days, with each write (workout made, scheduled) recorded as
Garmin takes it so a retried operation carries on and never writes twice, and
a small preferences row (`store.native_*`). Kept in memory, bounded:
proposals issued in the last hour (ten a person), the day's readiness inputs,
the watch's last sync for five minutes. Once a plan made in the app has weeks
on Garmin, the stored plan still gives its weeks, phases and race day. A
device request counts in analytics only as a maker from a fixed list; the
words typed stay in the person's preferences. Errors: 401 signed out, 409
`{code: "reconnect_needed", provider: "Garmin"}`, a readable `{error}`
otherwise. Not built yet: Plus and purchases, push, widgets, profile, crew
and memory, the builder's Coach note, and Race moved with a new date
(without one it answers that nothing needs to change); the app shows its own
states for those.

**Easier/Harder on a session.** Plan sends `detail.adjustable: true` only
where the server can send it: the person has a plan made in the app (its
basis gives the zones), the session has steps, isn't done or past, isn't a
race, strength or rest, has at least one pace target in a zone, every such
target moves the way the button says at each step (a target sits in a zone
anywhere within 15 s/km of its midpoint, but a step gives it that zone's
range 2% on, so one near the edge could get slower on Harder; then the
session isn't offered it), and isn't already a stepped copy (its
description carries "Daash paces stepped."; stepping it again could read a
neighbouring zone, so Edit instead). The app steps the targets itself
(`paces.ts`, the twin of `domain/paces.py`) and, on confirm, sends one
replace with id `adjust:<sid>:<step>` (step -3..3, not 0) and no workout.
The server works from the same zones: each pace target in a zone, read at
step 0, takes `paces(basis, step=n)` for that zone; any other target stays.
On Garmin, as in every workout Daash writes, a range under 10 s/km wide goes
on as its centre ±5 s (`workouts.PACE_WINDOW_SECONDS`), so a narrow zone the
app draws as 4:37–4:43 is held as 4:35–4:45 on the watch. A stored session
goes through `create_workout`; a Garmin one is uploaded as its own JSON with
the new `targetValueOne/Two`. Then the copy goes on the day and the old one
comes off, each write kept on the op row (a retry carries on, the same id
writes nothing again, and if Garmin won't take the old one off the new one
comes back off). A Garmin session that was a stored session sent earlier
takes that stored session with it, so it doesn't come back as a second,
unsent session on the day; a second Easier/Harder on a stored session that
was already replaced answers that it has expired. Named as the app names it
("Tempo 2 × 6 min, 2% easier", in the plan's tag). A wrong session, day or
step is refused in words; a session with no pace in a zone answers
`{refused}`. Counted as `native_adjust_sent` (`step`, `source`).

**The Coach's lines** (`coach_lines.py`). Five text fields, each added last
to a payload the engines already built, so every number is the same with or
without them: Today's `readiness.coachLine`, each Plan session's
`detail.coachNote`, a proposal's `coachNote`, the reveal's `coachNote` and a
run's `coach.debrief`. Only when the app asks (`?coach=1`, or `"coach":
true` in the onboarding body), the person has the Coach
(`chat_pilot.enabled_for`, the same people `/app/api/features` gives chat)
and a provider key is set; otherwise the field is left out. With the Coach
it is always there, a string or null, and the app shows "Ask about this"
for null.

- Made from a small copy of what the screen already shows (never Garmin,
  never a series), through `chat_pilot.complete` with the chat's provider,
  model and key, no tools, at most `COACH_LINE_MAX_TOKENS` (160).
- Guarded: `coach_guard` (no cause, medical advice, diagnosis or certainty;
  no number it wasn't given, and no number written as a word, such as
  "two", "twice" or "half", unless its inputs have the same word), no
  exclamation marks, markdown, emoji or line breaks, no mention of AI or an
  assistant, sentence case, ending in a full stop or question mark, within
  the surface's length (2 sentences and 160 characters on Today, 200 on
  Plan, 220 for a proposal or the reveal, 3 and 300 for a run). A reply the
  provider stopped at the token limit counts as too long. A finding is sent
  back once as "Avoid: ..."; a second one is null.
- Never waited on long: Today 1.5 s, a proposal 2.5 s, the reveal 3 s (it's
  never asked for again), a run 2 s, Plan not at all (up to four notes for
  the next week started per load). Past its budget the call carries on in
  the background (`COACH_LINE_TIMEOUT_S`, 8) and the line is there on the
  next load. Any error is null, never a failed screen.
- Kept in memory, bounded: 3,000 lines (Today 3 h, Plan 24 h, proposal and
  reveal 1 h, run 30 days; a null for 10 minutes), keyed by the person, the
  surface and its inputs; at most `COACH_LINE_CONCURRENCY` (4) calls at once
  and 64 in flight, 6 of them one person's. `COACH_LINE_DAILY_CAP` (40)
  model calls a person a London day, retries included, each counted as it's
  started so a burst can't pass it (given back if it never reaches the
  model); cache hits are free. Separate from the chat's
  `CHAT_DAILY_MESSAGE_CAP`.
- Counted as `coach_line_made` (`surface`, `outcome`: ok, guarded, timeout,
  error, cap, busy or cached, `regenerated`, `latency_ms`, tokens,
  `est_cost_usd`, `model`, `provider`) and logged with the same numbers.
  Never the text, never an id.

## A ride's screen (Jan 1)

A lap says little about a ride, so `garmin_mcp/ride_view.py` picks what does, for the web app and (with `&ride=1`) the
phone app. Heights and places are shares from 0 to 1; the apps only draw them.

| The ride | `chart` | And |
| --- | --- | --- |
| Two or more laps marked as intervals, with power | `mode: "laps"`: a bar for each lap, in watts | the laps as a table (`splits_title`, `split_cols`), zones if indoors |
| Indoors (`indoor`, `virtual` in Garmin's type), with power | `mode: "time"`: `power` and `hr` at up to 120 equal steps, null where nothing was recorded | `zones`: Garmin's time in each power zone, up to the highest reached |
| Indoors without power | `mode: "time"`, `hr` alone | `zones`, by heart rate |
| Outdoors | `mode: "km"`: speed every 5 km (1 under 12, 10 over 60; miles for a person on miles) | the same as a table |

Nothing is estimated: a ride without a recording has no chart indoors, and its laps' speed outdoors. Zones are asked of
Garmin for an indoor ride only, and left out when they can't be read.

## The run screen's analysis (Dec 1)

One analysis, read by both clients. The web app's run screen
(`GET /app/api/run/{activity_id}`) and the phone app's Run Detail
(`GET /app/api/v1/runs/{id}?detail=1`, answered as `{"id", "detail"}`) both
get what `run_detail.payload` returns, and neither does any of the maths: the
web script draws the chart's bars where the server says they stand, the phone
app does only formatting. No model is called, so a run always reads the same
way; nothing says why a body did what it did.

- `garmin_mcp/run_detail.py`: the assembler. The same reads as the web run
  screen always made (plan, laps, recording, activity, workout, device,
  units), through the same caches; the last session like this one (the one
  most recent candidate: its laps and its workout, both cached) and the easy
  runs of the weeks before are read beside them and left out rather than
  waited for past three seconds. No more reads than the web screen made before.
- `garmin_mcp/analysis.py`: the rows, the stats, the verdict and how the
  laps line up with the steps (`pairing`). `garmin_mcp/run_view.py`: the
  chart, the rep insights, the comparison and the easy trend.
- Without `?detail=1` the phone endpoint answers exactly what the deployed
  app reads (the post-run engine's view), and a server that has not been
  deployed yet ignores it, so the app and the server can ship in either order.
  `coach` (the run's question for Ask the coach) is in the phone's answer only
  with `?coach=1` and the Coach on; the web app's answer has it for people
  with the Coach. The web payload is not purely additive: its `insights` items
  now carry `tone` `note` or `good` (no `icon`), and the comparison and the easy
  trend moved out of `insights` into `compare` and `easy_trend`. The web script
  and its API ship in one deploy, so only a tab left open across it shows the
  old screen until it is reopened.

What the answer carries (a key is absent when its value is empty or unknown,
never zero): `kicker`, `when` ("Tue 1 Dec · 07:10"), `name`, `type`,
`type_label`, `colour`, `view` (`steps`: a planned session of reps matched to
its steps; `easy`: easy, recovery or long, or an unplanned run Garmin read as
easy; `plain`: everything else), `verdict`, `stats` (four tiles, three when
the run has no heart rate, or no distance or time), `chart` (steps mode with the band and every bar's
`w`, `y`, `pace` and `hr_text`; a km chart's bars carry `h`, their heart
rate points `hy` and the easy range `ylo`/`yhi`, all shares of the region
they are drawn in, from `run_view.km_geometry`), `planned_and_run` (rows in the order they
were run, recoveries and extra laps as `compact` rows), `insights`,
`compare`, `easy_trend`, `alignment`, `completion`, `partial_of`, `effect`
(with `next`, and `short` when the run was under 85% of its session: `text` "8 of 12 km",
`on` "Heart rate on target", for the status line), `splits`, `has_hr`, `unit` and `pace_unit`, `share_url`,
`share_text`, `credit`, and, only for people with the Coach, `coach` and `take`.

**The coach's take** (`take`, `run_take.py`) is one string, the line or two under the verdict on Today and on the
run's page. Both apps draw it as it is. It says one thing the run showed that the verdict and figures don't, with its
numbers, then what to do about it, tied to the next planned run when that is within two days. By rule, no model call.
It is absent when there is nothing worth saying, and for one part of a split run, and the app then shows no line.
Steady runs are read by split, early against late (the first split left out), reps against each other and the
range. It gives no cause for what a body did and nothing medical. Runs only.

**Rep insights** (`run_view.rep_insights`): only those that apply, at most
three, each a sentence with its number. Paces are compared as whole seconds
per km, as shown, whatever the person's unit; the constants are in the module
and tested at their edges.

| Insight | Applies when |
|---|---|
| Fade | the last rep is 5 s/km or more slower than the first, and there is no opening-rep line |
| Opening rep | three reps or more, rep 1 the quickest, 6 s/km or more under the mean of the rest |
| Heart rate | the last rep's heart rate is 4 bpm or more above the mean of the reps before it (`analysis.hr_drift`, rounded half up as shown; the verdict's "drifted 7 bpm higher" is the same number) |
| Even pacing | three reps or more, slowest minus quickest 5 s/km or less, no fade or opening-rep line |

**Compared with last time** is one sentence ("3:50 at 160 bpm vs 3:52 at 166
on 25 Nov: quicker for a lower heart rate") from the most recent earlier
session of the same family: the plan row must be a threshold, sub-threshold,
interval or long session; threshold and sub-threshold are one family, the
others match only themselves; the candidate must have a run, be another
activity, and have been run on an earlier day. Only the most recent one is
read (a long run is compared on its quicker stretch, reps on their reps); when
it has none to compare on, the line is left out. Pace differs at 2 s/km or
more on the displayed paces, heart rate at 2 bpm or more, and heart rate is
left out of the sentence unless both runs have it. When the earlier session's
reps were a different length or count (4 x 1 km against 3 x 3 km), `compare.note`
says so under the sentence. The chart's caption says "give or take 2 s/km" when
a rep counted as inside the target sits a second outside the shown range (the
watch's own pace alert is that coarse). A session whose recoveries
make it intervals rather than threshold has nothing to be compared with.

**Missing data**, each with a fallback and a test (`tests/run_detail_test.py`):
no heart rate (no tile, cells or sentences, no drift line), no plan match (a
header, verdict, stats and splits, "Not on the plan"), a session stopped part
way ("Ran three of four reps, all on target.", the rest listed as not run),
a short run on the day of a session the plan lists as missed (40% of its
distance or more: "Part of the session"), and laps that do not line up with
the steps: a lap pressed by hand mid-rep is joined into its rep, a stray lap
is listed as an extra lap, and where nothing lines up the run is shown as it
was recorded, each with a note (`alignment`) and never a step that was not
there. A missing value is a dash or the row is left out, never NaN or 0:00.

**Fixtures.** `tests/fixtures/run_detail/` holds five invented worlds (a 4 x
1 km sharpener on Tue 1 Dec, a 3 x 3 km threshold on 25 Nov, an easy run, a
session stopped after three reps, a run with no heart rate) in the shapes
Garmin returns, with the answers they must give next to them
(`*.expected.json`; `python tests/run_detail_test.py --write` rewrites them).
`scripts/run_detail_fixtures.py` copies those answers to
`mobile/src/features/run/runDetail.fixture.json`, the file the phone app's
snapshots and sample data read; `--check` fails when it has drifted.

## Running it locally

```
.venv/bin/python scripts/app_dev.py
```

starts the hosted server against a demo Garmin account (`tests/demo_garmin.py`,
a 12-week half-marathon block around today) and prints a signed-in link,
an Open in Daash style link, and, for the email sign-in, the code itself.
`DEMO_RAN=1` shows today's session as run, for the analysis screen;
`DEMO_READINESS=low` shows the low-readiness state; `DEMO_CREW=0` leaves the
demo runner out of the demo crew.
`DEMO_CONFIDENCE=taper` (any name in `tests/confidence_personas.py`) makes Goal
confidence, and only it, a made-up runner's; `scripts/confidence_eval.py`
prints the same runners as a report.

## Goal confidence (Dec 29)

`garmin_mcp/goal_confidence.py` answers it for both apps, with no model call:
the web screen (`#/confidence`) and the native one draw the same fields in the
same order. The training ranges and their sources are one table,
`confidence_benchmarks.py`. `confidence_history.py` keeps one row a user
(`confidence_notes`): a reading a week for the trend, and a short summary of
earlier builds, looked up in the background at most now and then. Raise
`ALGORITHM` when a change moves scores. Both apps' tests draw
`tests/fixtures/confidence.json`. `confidence_change.py` says what changed this
week: it scores last week again from the runs there were then, against today's
goal, and names what moved. `confidence_feel.py` keeps whether an estimate felt
right to the runner; run it as a module on the server to read the answers. After changing the engine's words or
numbers, run `python scripts/confidence_eval.py --fixtures`.

`confidence_switch.py` says who gets it. `DAASH_CONFIDENCE=test` (the default)
is the accounts in `DAASH_PRO_TESTERS`, the Pro pilot's members while
`DAASH_PRO=pilot`, whoever the `daash-pro` flag is on for while `DAASH_PRO=flag`, and Pro subscribers; `on` is everyone; `off` is nobody. The rest keep the screen and score from before
(`goal_confidence_v1.py`), with nothing kept or counted for them. The local
server starts with it on: `DAASH_CONFIDENCE=off` shows the old one.
