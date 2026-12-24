# Intervals.icu

A bridge for COROS, Suunto, Polar and Wahoo users until direct connections are
approved: their watch syncs to Intervals.icu, and Daash reads it from there.
Behind the provider layer (`garmin_mcp/providers/`, see README.md) and the
`provider_intervals_enabled` flag. Garmin stays the default and behaves exactly
as before.

## Status

**Built (the parts that don't depend on Intervals.icu's API):**

- **The card.** `providers/catalog.py` lists Intervals.icu: its label, the
  neutral "Via Intervals.icu" badge, the flag, the explainer ("Connect
  Intervals.icu to use Daash with COROS, Suunto, Polar or Wahoo. Your watch
  must already sync to Intervals.icu.") and the sign-in routes to confirm.
- **The connection lifecycle** (`provider_routes.py`):
  - `GET /app/api/providers` lists the cards this person may see.
  - `POST .../{name}/connect` checks the credentials with the provider's
    connector before storing anything, then stores them encrypted.
  - `POST .../{name}/disconnect` revokes the grant where the provider can,
    then deletes it.
  - People without the flag get the plain 404.
- **The You screen.** A Connections group appears only for people the flag is
  on for. The app's sheet shows the state, the explainer, and Connect,
  Reconnect or Disconnect (two taps, because it deletes).
- **States.** Not connected, Live ("Connected to Intervals.icu") and Reconnect
  needed. Adapters call `provider_routes.provider_failed()` with a kind, and
  `auth_revoked` or `auth_expired` mark the card Reconnect needed.
- **Analytics.** `provider_connected` (provider, auth, reconnect),
  `provider_disconnected`, and `provider_error` (provider, error_type:
  refused, unreachable, revoke_failed, auth_revoked, rate_limited and so on).
  Never credentials. `tool_called` already carries `provider`.
- **One list of runs** (`providers/merge.py`). The same run from both
  providers shows once, Garmin's copy. The rule is the app's own,
  `domain/dedupe.py` (starts within a minute, distance within 2%), which the
  native app mirrors, so there's one rule, not two. The other copy is hidden,
  never deleted, and "These are different runs" keeps a pair apart.
- **Tests:** `tests/provider_connect_test.py`, against a stand-in connector,
  not Intervals.icu's API.

**The adapter (`providers/intervals.py`), read-only:**

- **Sign-in: OAuth only.** A personal API key is for the athlete's own tools;
  a multi-person app must use OAuth. Connect asks the server for Intervals.icu's
  page (`POST /app/api/providers/intervals/authorize`), the person approves
  there, and Intervals.icu sends them to
  `https://daash.run/app/connect/intervals/callback`, which swaps the code for a
  token on the server (confidential client, PKCE sent too), stores it encrypted
  and lands on You with a sentence. Scopes asked: `ACTIVITY:READ,WELLNESS:READ`.
  The athlete id is kept; the athlete's name isn't. No refresh tokens exist: a
  token lasts until revoked, and Disconnect revokes it
  (`DELETE /api/v1/disconnect-app`). A 401/403 marks the card Reconnect needed.
- **Reads.** Activities (`GET /api/v1/athlete/0/activities?oldest&newest`) and
  wellness (`GET /api/v1/athlete/0/wellness?oldest&newest`). Capabilities:
  activities, sleep, HRV. Nothing is written to Intervals.icu.
- **One list in `get_activities`.** For someone with a live connection that may
  read activities, Intervals.icu's runs join Garmin's, each run once (Garmin's
  copy, by `domain/dedupe.py`, local start against local start as the native
  app does), newest first, each marked `provider`. "These are different runs"
  (the native app's `kept_apart`) is honoured. Everyone else's `get_activities`
  is exactly as before.
- **Stubs aren't errors.** Intervals.icu returns activities it may not share as
  stubs (`id`, `start_date_local`, `source`, `_note`). They're never shown as
  runs. Strava ones become one line: "Intervals.icu can't share activities it
  got from Strava. Sync your watch to Intervals.icu directly to see them in
  Daash." Garmin ones aren't mentioned, since Garmin's own list has them.
  Daash never talks to Strava.
- **Limits.** Intervals.icu counts an OAuth app's calls together, not per
  person: 100 a day for each person it has, at least 5,000 a day, and an eighth
  of the day (at least 2,500) in any rolling 15 minutes, plus 10 a second per IP
  (forum "API access to Intervals.icu", checked 17 Dec 2026). `Budget` keeps
  the whole app under the floor (4,500 a day, 2,000 per 15 min) and gives one
  person at most 300 of the day, so a stuck screen can't spend everyone's.
  Every answer's `X-RateLimit-Remaining` (`<15 min>,<day>`) is read: 100 or
  fewer left today stops calls until midnight UTC, 50 or fewer in the window
  pauses a minute. A 429's `Retry-After` pauses every call, since the limit is
  the app's. Reads are remembered (activities 15 min, one activity 1 h,
  wellness 1 h), and when Intervals.icu says wait an older copy is used. None
  of it costs the person their Garmin list. The counts are in memory (one
  machine); a restart forgets them, which the margins allow for. Requests name
  Daash in the User-Agent: Intervals.icu's firewall refuses Python-urllib's.
- **Activity details.** `get_activity_details` with an Intervals.icu id (`i`
  and digits, as `get_activities` lists one) reads
  `GET /api/v1/activity/{id}?intervals=true` and answers the summary with its
  laps or detected intervals as `splits` (WORK reads as `interval`, RECOVERY
  as `recovery`; pace for runs, speed, cadence and power for rides). It's
  credited "COROS PACE 3 via Intervals.icu", or Garmin's credit when the
  device is a Garmin. An id that isn't theirs (403/404) is a plain line, not
  Reconnect. Garmin ids never go to Intervals.icu.
- **Settings (Fly secrets):** `INTERVALS_CLIENT_ID`, `INTERVALS_CLIENT_SECRET`;
  optional `INTERVALS_REDIRECT_URI`, `INTERVALS_BASE_URL`. Without the id and
  secret, Connect stays off (`can_connect: false`).
- **Tests:** `tests/intervals_test.py`, against a stand-in HTTP server that
  answers as the docs say (token swap with PKCE, stubs, 429, 401, revoke).
  In the deploy workflow beside `provider_connect_test.py`.

- **Signing up with Intervals.icu alone** (`intervals_signup.py`, on the path
  Suunto's sign-up uses, `provider_signup.py`). For COROS, Polar, Wahoo and
  other watches that sync to Intervals.icu: the Connect page (every door:
  Claude, ChatGPT, the Daash app) offers "Continue with Intervals.icu" beside
  Garmin. Intervals.icu's page sends the person back to the same
  `/app/connect/intervals/callback`, which hands a sign-up's state to the
  sign-up path. The account is keyed on the athlete id (route and
  `default_provider` 'intervals', no Garmin session, no name kept); the email
  is asked on the Allow page. Gate: `INTERVALS_SIGNUP` off (default) / invite /
  open, with `INTERVALS_SIGNUP_INVITE` the word for
  `https://daash.run/connect?intervals=<word>` (a cookie in that browser, a
  year). Someone with an account can always sign back in.
  - Tools for it: `get_activities` (Intervals.icu's alone; with no Garmin list,
    Garmin and Strava stubs are both named), `get_activity_details` (laps),
    `get_sleep_data` (the day's wellness: sleep, HRV, resting HR),
    `get_readiness` (Daash's own Push / Hold / Back off from those and the
    activities' load, the engine Suunto accounts use), `get_connection_status`.
    Only those are listed, with their own instructions; any other tool's Garmin
    call answers `NOT_ON_INTERVALS`, a plain sentence. Credited "Intervals.icu",
    one activity to its own watch.
  - The app: Today shows readiness and the empty plan state, Plan is empty
    with an Ask link, You names "Your watch, via Intervals.icu" and the live
    card. Intervals.icu can't be disconnected on its own (it's the way in);
    deleting the account revokes at Intervals.icu. Keep-alive skips these
    accounts (`store.NO_CONNECT_ROUTES`).
  - Events: `intervals_sign_in_started`, `intervals_declined`,
    `intervals_approved` (new, refused), `intervals_invite_opened`,
    `intervals_offer_shown`, `connector_connected` with login_route
    'intervals'. No athlete ids or names.
  - Tests: `tests/intervals_signup_test.py`.

- **Workouts on the calendar** (`providers/intervals_calendar.py`, Dec 17), for
  Intervals.icu-only accounts. The sign-up also asks for `CALENDAR:WRITE`
  (`SIGNUP_SCOPES`); Connect from a Garmin account still asks to read only.
  `create_workout`, `update_workout`, `delete_workout`, `list_workouts`,
  `get_workout`, `schedule_workout` and `unschedule_workout` are listed for
  these accounts and run unchanged: `IntervalsOnly.run` hands them an
  `IntervalsCalendar`, which answers the Garmin calls they make.
  - The library stays in Daash (`provider_items`, kind `workout`, a numeric
    id, at most 500), so a send is one call and Intervals.icu's own library
    is left alone.
  - Scheduling upserts a `WORKOUT` event (`POST /events/bulk?upsert=true`,
    `external_id` `daash-<workout>-<day>`), so sending the same workout on
    the same day twice is one event. Its description is Intervals.icu workout
    text made from Garmin's workout shape (`to_icu_text`): `15m`, `1.5km`,
    `400mtr` (never `m`, which is minutes), `4:00-4:10/km Pace`,
    `140-150bpm`, `240-260w`, `5x` repeats, `Press lap` with a planned time
    for lap-button steps, warm-up and cool-down intensities. Notes with
    numbers go under the steps, not on a step's line.
  - `unschedule_workout` deletes the event; `get_scheduled_workouts` reads the
    month's `WORKOUT` events (ones made elsewhere too, without a Daash
    workout id). `update_workout` re-sends the days still ahead;
    `delete_workout` deletes the workout's events too.
  - Getting it to the watch: Intervals.icu sends planned workouts on only
    where the person ticked "Upload planned workouts" in that watch's box
    (Settings, Connections; off by default). The sign-up also asks for
    `SETTINGS:READ`, so Daash reads the athlete record (`coros_user_id` /
    `coros_upload_workouts`, `icu_garmin_training` / `icu_garmin_upload_workouts`,
    Wahoo, Suunto, Zepp, Huawei; `intervals.forwarding`, kept 10 minutes):
    - the Allow page shows "One step for your watch" with the exact box when
      a connected watch isn't sending, or says to connect one;
    - each send's answer says "Sent ... to your COROS watch", or that it won't
      reach the watch yet and the one step; Intervals.icu's own `push_errors`
      on the event, when it gives them, are said first;
    - `get_connection_status` carries `workouts_to_watch`.
    Without the scope (older grants) the answer falls back to the general
    sentence. COROS takes about the next week, into its "Intervals.icu
    Training Plan" calendar (forum); some forum users report COROS uploads
    stalling with the tick on, which Daash can't fix.
  - Zones and %FTP aren't readable (no SETTINGS scope): such a target answers
    a sentence asking for bpm or watts. A grant without the calendar (signed
    up before Dec 17), or a 403 on a write, answers "Sign in with
    Intervals.icu again".
  - Not yet: `create_plan`, `get_plan` and the plan card, strength workouts
    with named exercises, whether "Press lap" carries through to COROS.
  - Tests: `tests/intervals_calendar_test.py`.

- **Which watch do you use?** (`watch_picker.py`, Dec 17). Once another sign-up is
  on for a browser, the Connect page asks for the watch first: Garmin goes to
  Garmin's sign-in (`/connect?flow=..&watch=garmin`, with "Not a Garmin? Choose
  another watch"), and COROS, Suunto, Polar, Wahoo, Amazfit, Huawei or anything else to a guide
  (`/connect/watch/<brand>`): already on Intervals.icu, continue; new, make an
  account, connect the watch's app under Settings, Connections, tick "Upload
  planned workouts" (Polar: told workouts can't reach the watch), not Strava.
  Suunto and Polar go to their own sign-up instead in a browser where that's on.
  Suunto joined this route on Dec 23, until Suunto grants Production access.
  A route not on for the browser shows "Coming soon". Events
  `watch_picker_shown` (routes), `watch_guide_shown` (watch).
  - At the callback a new account whose Intervals.icu is fed only by Garmin
    (`intervals.direct_only`, from the athlete record) isn't made: the
    grant is revoked and the page sends them to Garmin's sign-in (`intervals_signup.refuse_new`; `intervals_approved` with
    `steered`). Someone with another watch connected too, an existing account,
    or unreadable settings is let in, and so is anyone on
    `INTERVALS_SIGNUP_TESTERS` (a Fly secret: emails or athlete ids,
    comma-separated, matched against the athlete record and never stored), so
    Daash's own people can test with a Garmin-fed Intervals.icu.
  - English only, like the sign-ups.

**Not built yet:** streams, wellness in `get_sleep_data` / `get_readiness` for
a Garmin account with Intervals.icu added (Garmin's own is used), whole plans
on the calendar, webhooks, joining an Intervals.icu account to an existing
Garmin one, translations of the sign-up words.

## What the API and terms say (read 9 Dec 2026)

- API: OpenAPI at `https://intervals.icu/api/v1/docs`. OAuth guide:
  forum.intervals.icu/t/intervals-icu-oauth-support/2759.
- Apps start Pending and can't run OAuth until Intervals.icu approves them.
- **Garmin data:** Garmin's new developer terms stop Intervals.icu passing
  Garmin-sourced data to apps. Activities are expected to become stubs like
  Strava's, with a date "before April 2027" still being negotiated; wellness is
  undecided. Where Daash shows data from a Garmin device (`device_name`
  contains "garmin"), Garmin attribution applies.
- **Strava data** is never available through the API (stubs only).
- **New API Terms and Developer Guidelines** (in force 31 Dec 2026) are at
  `https://www.intervals.icu/api-terms/`. `www.intervals.icu` is not in this
  environment's allowed hosts, so they haven't been read in full here. Forum
  posts refer to clauses 3.3 and 8.1 on where tokens are kept; Intervals.icu
  said server-side tokens are the safer choice, which is what Daash does.
- Since 12 Nov an app can only see the person who connected it unless they
  opt in for coaches' apps; Daash only reads the person's own data.

## Capability matrix

| | Read | Write |
|---|---|---|
| Activities (summary) | yes | no |
| Activity laps / intervals | yes | no |
| Activity streams | not yet | no |
| Wellness: sleep, HRV, resting HR | yes (Intervals.icu-only accounts' tools) | no |
| Workouts, calendar | own month of planned workouts (Intervals.icu-only accounts) | single workouts (Intervals.icu-only accounts) |
| On the watch | n/a | via Intervals.icu's own push to COROS, Garmin, Wahoo (forum; untested by Daash) |

## What's needed from Bart

1. **Allow `www.intervals.icu`** too, so the new API Terms can be read in full.
2. **The flag.** Create `provider_intervals_enabled` in PostHog with
   evaluation runtime "all" (the 26 Nov lesson), released to your own ID.
   Daash's own accounts in `ANALYTICS_INTERNAL_IDS` see the card without it.
3. **OAuth app.** App 2268 "Daash", approved 9 Dec 2026. Set
   `INTERVALS_CLIENT_ID` and `INTERVALS_CLIENT_SECRET` (from Manage App on
   intervals.icu/settings/apps) as Fly secrets, not table rows, and check the
   redirect URI there is `https://daash.run/app/connect/intervals/callback`.
4. **A test account** connected to Intervals.icu, for checks against real data.
5. **To open the sign-up to testers:** `fly secrets set --stage INTERVALS_SIGNUP=invite
   INTERVALS_SIGNUP_INVITE=<word>`, then share `https://daash.run/connect?intervals=<word>`;
   they open it in the browser they connect Daash from.
