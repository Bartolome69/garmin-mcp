# Suunto

Phase 1 of a direct Suunto connection, through Suunto's Partner API: for
people who have a Garmin-based Daash account and also wear a Suunto watch.
Their Suunto runs join the run list, and their Suunto nights fill readiness and
sleep where Garmin has none. Behind the provider layer (`garmin_mcp/providers/`,
see README.md) and the `provider_suunto_enabled` flag. Garmin stays the default
and behaves exactly as before; nothing is written to Suunto.

Phase 2, Suunto-only sign-up (no Garmin account), is in `garmin_mcp/suunto_signup.py`
and described under "Phase 2" below. It is off unless `SUUNTO_SIGNUP` is set.
Where it's off, Suunto owners sign up through Intervals.icu (Dec 23, see intervals.md).

## Where the API facts come from

Suunto's API Zone (https://apizone.suunto.com: how-to-start, FAQ, webhooks,
workout and 247 API pages). It couldn't be opened from where this was written,
so the facts were taken from a detailed summary of those pages made on
10 Nov 2026 (github.com/Mrc527/suunto-mcp, `docs/suunto-api.md`) and checked
against other Suunto clients. The points below marked **check** are
undocumented or unverified and are to be confirmed on the first real sign-in.

## How it works

- **Sign-in (OAuth 2, code flow).** Connect asks the server for Suunto's page
  (`POST /app/api/providers/suunto/authorize`): `cloudapi-oauth.suunto.com/oauth/authorize`
  with the client id, the redirect and a `state`. The person signs in with their
  Suunto App account; Suunto sends them to
  `https://daash.run/app/connect/suunto/callback`, which swaps the code at
  `/oauth/token` with Basic auth (client id and secret) and a form body.
  Stored, encrypted: access token, refresh token, expiry, Suunto username (also
  `external_id`, which webhooks are matched on). No PKCE, no scopes (Suunto's
  consent screen has none). **Check:** that `state` comes back.
- **Backfill on connect.** Right after the callback (in the background): the
  last 27 days of workouts (`GET /v3/workouts`, by start time), nights and
  Resources (`GET /247samples/sleep`, `/247samples/recovery`, under 28 days).
  Three calls.
- **Webhooks, not polling.** Suunto pushes to `POST /app/connect/suunto/notify`.
  The body's `X-HMAC-SHA256-Signature` (hex HMAC-SHA256 of the raw body with
  the notification secret) is checked; a bad or missing one is refused with
  401. A good one is answered 200 at once (Suunto wants a 2xx within 2
  seconds and pauses all of an app's notifications after too many failures)
  and kept afterwards. Kept: `WORKOUT_CREATED` (the workout summary and the
  watch's name), `SUUNTO_247_SLEEP_CREATED` (nights, not naps),
  `SUUNTO_247_RECOVERY_CREATED` (Resources). Ignored: 24/7 activity, routes.
- **Where it's kept.** `provider_items` (person, provider, kind, id, start,
  encrypted JSON). Reads come from there and never call Suunto. Deleted on
  Disconnect and with the account.
- **Tokens.** Access tokens last 24 hours. A token within 10 minutes of
  expiry is refreshed first (`/oauth/token`, `grant_type=refresh_token`, form
  body, Basic auth), one refresh per person at a time, the newest refresh
  token always kept. A 401 on a data call refreshes once and retries once. A
  refused refresh (`invalid_grant`) is retried later; only three in a row mark
  the card Reconnect needed, because Suunto has refused good refresh tokens
  during an outage. Since reads use kept data, tokens are needed only for the
  backfill and Disconnect.
- **Disconnect.** `GET /oauth/deauthorize?client_id=...` with the person's
  token (without it the Suunto App keeps showing Daash as connected), then the
  link and everything kept are deleted.
- **Limits.** The Developer API allows 10 calls a minute and 200 a week for
  the whole app. Daash stops at 8 a minute and `SUUNTO_WEEKLY_CALLS` a week
  (default 180), counted in `provider_calls` so a restart doesn't forget. A
  429, a 403 quota answer or a 503 backs off for `Retry-After`. A 401 naming
  the subscription key is Daash's configuration: it never marks the person's
  card.

## How it maps into Daash

| Daash | From Suunto | Notes |
| --- | --- | --- |
| A run in `get_activities` | workout `startTime` (UTC ms) + `timeOffsetInMinutes`, `totalDistance` (m), `totalTime` (s), `hrdata`, `energyConsumption`, `totalAscent`, `recoveryTime` | Pace from distance over time, not `avgSpeed` (its unit is km/h in the schema, m/s in the examples: **check**). Marked `provider: suunto`, `via: From Suunto`. |
| Sport | `activityId` | `TYPES` in `suunto.py`; an unknown id is shown as `activity_<id>`, not guessed. |
| The same run on both watches | `providers/merge.py` | Shown once, Garmin's copy; then Suunto's, then Intervals.icu's. |
| Readiness: sleep | deep + light + REM | Not `Duration`, which includes time awake. Only for nights Garmin lacks. |
| Readiness: HRV | sleep `AvgHRV` | An overnight average; fine, since readiness compares each person with their own range. Only for nights Garmin lacks. |
| Readiness: load | Suunto workouts Garmin doesn't have | Daash's own estimate (minutes x intensity for the type). |
| `get_sleep_data` | the night's segment and that day's Resources | Only for a night Garmin didn't record; marked `provider: suunto`. |
| Which night | the local date of `BedtimeEnd` | Undocumented. **Check:** a time sent in UTC for someone far east of UTC would land a day early. |

## Not in phase 1

- Laps, streams and FIT for a Suunto run's detail page.
- Suunto runs on the native app's Plan and Today screens (they read Garmin directly).
- Sending planned sessions to the watch (Suunto's Guides API, SuuntoPlus guides).

## Phase 2: Suunto-only accounts

Someone with only a Suunto watch signs up and back in with Suunto. It hangs off
the sign-in every door already uses (Claude, ChatGPT, the web app and the native
app all open `/authorize`, then Daash's Connect page):

1. The Connect page shows "Have a Suunto watch? Continue with Suunto" under the
   Garmin sign-in, to browsers that may see it (below).
2. `/suunto/signup?flow=...` sends the person to Suunto's page. Suunto sends them
   back to the same redirect as phase 1, `/app/connect/suunto/callback`, which
   hands a sign-up's state to `suunto_signup.callback`. No API Zone change.
3. The account is keyed on the Suunto username (`provider_connections.external_id`,
   as webhooks name people). Signing in again with the same Suunto account finds
   the same Daash account. A new one gets `users.route = 'suunto'` and
   `default_provider = 'suunto'`, and the four weeks before are filled once.
4. The email is asked last, on the Allow page (as after Garmin's official page).
   An email that already belongs to a Daash account is refused rather than
   joining the two; the Daash app's own client skips the Allow page once an
   email is on file.

What a Suunto account gets:

- Tools: `get_activities`, `get_activity_details` (summary, no laps),
  `get_sleep_data`, `get_readiness` (Daash's own call from Suunto's nights, HRV
  and load) and `get_connection_status`. Only those are listed for it, with
  instructions that say so. Any other tool answers one plain sentence
  (`NOT_ON_SUUNTO`) instead of a failed Garmin call. Answers are credited to Suunto.
- App: Today shows readiness from Suunto with no plan, Plan is empty (nothing
  can go to a Suunto watch yet), You shows "Your Suunto watch" and Suunto as
  connected. Suunto can't be disconnected on its own (it is how they sign in);
  deleting the account deauthorizes Daash at Suunto first.
- Keep-alive and the Garmin token checks skip these accounts.

Not built: plans or workouts to the watch, laps/streams, joining a Suunto
account to an existing Garmin one by email, translated sign-up pages.

Who sees it (Fly secrets):

- `SUUNTO_SIGNUP`: `off` (default), `invite` or `open`.
- `SUUNTO_SIGNUP_INVITE`: with `invite`, a word. Opening
  `https://daash.run/connect?suunto=<word>` sets a signed cookie (a year) that
  shows the button in that browser. Changing the word turns old browsers off.
  New accounts are only made for an invited browser (or with `open`);
  someone who already has a Suunto-only account can always sign back in.
- `provider_suunto_enabled` (phase 1's flag) is not needed for this.

API cost: each new account costs 3 calls (workouts, sleep, recovery for the last
28 days). Reading answers costs none (everything comes from webhooks). The
weekly budget (`SUUNTO_WEEKLY_CALLS`, 180) is shared with phase 1, so with the
Developer API that is a few dozen sign-ups a week at most: keep it to `invite`
until Production access is granted.

## Settings (Fly secrets)

`SUUNTO_CLIENT_ID`, `SUUNTO_CLIENT_SECRET`, `SUUNTO_SUBSCRIPTION_KEY`,
`SUUNTO_WEBHOOK_SECRET`. Optional: `SUUNTO_REDIRECT_URI`, `SUUNTO_WEEKLY_CALLS`
(raise it once Production access is granted), `SUUNTO_OAUTH_URL` and
`SUUNTO_API_URL` (tests point them at a stand-in). Without the first three,
Connect stays off; without the webhook secret, every notification is refused.

## In API Zone

- Redirect URI: `https://daash.run/app/connect/suunto/callback` (the form takes several, one per line).
- Notification URL: `https://daash.run/app/connect/suunto/notify`, with the notification secret.
- Keep the OAuth app name "Daash" (SuuntoPlus guides must name the same owner).

## Tests

`tests/suunto_test.py`, against a stand-in Suunto that answers in the
documented shapes: sign-in, backfill, webhooks and their signature, reads,
sleep and readiness, refresh, limits, Disconnect and account deletion.
`tests/suunto_signup_test.py` reuses that stand-in for phase 2: the gate
(off/invite/open), sign-up from Claude and from the Daash app, signing in again,
tool answers and listing, app screens, refused disconnect and deletion.
