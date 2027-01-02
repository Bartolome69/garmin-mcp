# Daash API inventory, for the native app

Every endpoint the companion PWA (`garmin_mcp/app/app.js`) calls today, as the
server (`garmin_mcp/app.py`, `garmin_mcp/hosted.py`, `garmin_mcp/oauth.py`)
defines it, on `main` at 3c5b42e (27 Nov 2026). Shapes were taken from real
answers against the demo account (`tests/demo_garmin.py`), not from memory.

The chat pilot ([#22](https://github.com/Bartolome69/garmin-mcp/pull/22), not
merged) adds `GET /app/api/features` and `/app/api/chat*`; they are listed at the
end because the AI Coach module would build on them.

## How to read this

- **Base URL**: `https://mcp.garmin.daash.run` (the hosted server; `GARMIN_MCP_BASE_URL`).
- **Auth**: `Bearer` = `Authorization: Bearer <access token>` from Daash's own
  OAuth (see "Auth today" below). Every `/app/api/*` route needs it except
  `/app/api/sign-in/*`. Missing or unknown token: `401 {"error": "Signed out."}`.
- **Errors**: always JSON `{"error": "<a sentence a person can read>"}`, often with
  extra keys. A `200` whose body carries `error` is turned into a `502` by the
  server (`app._json`). Writes refused for a reason the person can act on are
  `409`; a Garmin write that failed is `502` with `watch_failed: true`.
- **Every answer** carries `X-Daash-Build` (the PWA's build hash) and
  `Cache-Control: no-store`.
- **Request headers the PWA sends** (all optional, analytics only):
  `X-Daash-Layout: phone|desktop`, `X-Daash-Home: 1` (opened from the home
  screen), `X-Daash-Ahead: 1` (prefetch, not counted as a screen view),
  `X-Daash-From` / `X-Daash-Link` (where a link came from), `X-Daash-Fresh: 1`
  (pull to refresh: skip the server's memory of Garmin's answers).
- **The phone's own day (Dec 4).** The native app sends `X-Daash-Today: YYYY-MM-DD` (its local date) and
  `X-Daash-Timezone` (its IANA zone, e.g. `Asia/Seoul`) on every call; neither is analytics, neither is logged or sent
  to PostHog. Today, Plan's sessions and the not100 routes all work "today" out in one place (`clock.person_today`), in order:
  (1) the date, only when it is a real date within one day of the server's UTC date, else ignored; (2) the zone, when it names
  a real IANA zone (anything else, or over 64 characters, is ignored); (3) the zone stored for the person (where their phone
  said it was when they turned notifications on, else where their watch was); (4) the server's own day, as before. A Seoul
  runner at 07:00 is on the server's previous UTC day until 09:00, so without this their today's session was offered as
  tomorrow's and the past-session rule ("That day has passed") ran a day behind. The web app sends neither header, so it keeps
  working from the stored zone as before.
- **Shape notes**: answers are *screen-shaped*. They carry finished wording
  (`kicker`, `headline`, `verdict`, `type_label`, `sub`) and a colour **name**
  (`colour: "easy" | "hard" | "long" | "strength" | "race" | "rec"`), never a hex.
  The native app should draw these as given, not recompute them. Every number
  is worked out by rule on the server (`analysis.py`, `feeling.py`,
  `plan_checks.py`); no model is involved.
- `ask` objects (`{claude, chatgpt, claude_app}`) are deep links that open an
  assistant with a prompt filled in. `credit` is Garmin's required attribution
  ("Garmin Forerunner 265").

## Sign-in and tokens

| Method | Path | Auth | Request | Response | Used by |
| --- | --- | --- | --- | --- | --- |
| GET | `/authorize` | none | OAuth 2.1 query: `response_type=code`, `client_id=daash-app`, `redirect_uri=<base>/app/callback`, `code_challenge` (S256), `state`, `resource=<base>/mcp` | Redirects through Daash's Garmin page (`/connect`), then Garmin's own approval for new accounts, then back to `redirect_uri?code=…&state=…`. No consent screen for `daash-app` sent to its own callback (`oauth.first_party`). | Sign in with Garmin |
| POST | `/token` | none (public client, PKCE) | form: `grant_type=authorization_code`, `code`, `redirect_uri`, `client_id`, `code_verifier`; or `grant_type=refresh_token`, `refresh_token`, `client_id` | `{access_token, token_type:"Bearer", expires_in:3600, refresh_token, scope}` | sign-in, every refresh |
| POST | `/revoke` | none | form: `token`, `client_id` | `200` | Sign out |
| POST | `/app/api/sign-in/handoff` | none | `{code}` (single-use, 15 min, from a chat card's Open in Daash link `…?login=<code>`) | token answer as `/token`, or `401 {error, result}` | Open in Daash links |
| POST | `/app/api/sign-in/email` | none | `{email}` | `{message}` whether or not the address has an account; `400` bad address, `429` too many, `502/503` mail down | "Already use Daash? Your email" |
| POST | `/app/api/sign-in/verify` | none | `{email, code}` (6 digits) | token answer as `/token`; `401` wrong/expired code or no account | email sign-in |
| GET | `/app/callback` | none | `?code&state` | the PWA's `index.html` (the page finishes the exchange) | Garmin sign-in return |

Lifetimes (`oauth.py`): authorization code 10 min, access token **1 hour**,
refresh token **1 year**, rotated on use (the old one keeps working until the
new one is used, `REFRESH_REUSE_GRACE`). The same tokens and account serve the
Claude/ChatGPT connectors (`_finish` keeps one identity per email).

## Today and sessions

| Method | Path | Request | Response (top-level keys) | Screen |
| --- | --- | --- | --- | --- |
| GET | `/app/api/today` | — | `today` (date), `kicker`, `headline`, `next` {date, kicker, name, type, type_label, colour, stats[], segments[], on_watch, schedule_id, easier, not_100}, `done_today`, `crew` {line, sub, faces[], date}, `readiness` {score, low, head, sub, tiles[], source}, `week` {days[], done, planned, unit, verdict}, `calendar[]` (desktop: three weeks), `empty`, `get_plan` / `build` (empty states), `initial`, `assistant`, `ask`, `credit` | Today |
| GET | `/app/api/session/{date}` | `?schedule_id=` when a day has two | `date`, `today`, `status`, `kicker`, `name`, `type`, `type_label`, `colour`, `km`, `minutes`, `estimated`, `why`, `segments[]`, `structure_title`, `steps[]`, `watch` {head, sub, changed}, `easier` {applied, label, preview}, `not_100` {prominent}, `workout_id`, `schedule_id`, `also[]`, `assistant`, `ask`, `credit` | Session preview |
| GET | `/app/api/run/{activity_id}` | — | `activity_id`, `date`, `kicker`, `name`, `type`, `type_label`, `colour`, `verdict`, `stats[]`, `planned_and_run[]`, `matched`, `splits[]`, `km`, `seconds`, `chart` {mode, parts[], band, caption}, `insights[]`, `effect` {head, sub}, `share_url`, `credit`, `assistant`, `ask` | Run analysis |
| POST | `/app/api/session/{date}/move` | `{to: "YYYY-MM-DD", schedule_id?}` | `{date, schedule_id, message}`; `409 {error}` if not movable | Move sheet, drag on Plan / desktop |
| POST | `/app/api/session/{date}/easier` | `{schedule_id?}` | `{message, …}`; `409` | Easier |
| POST | `/app/api/session/{date}/undo` | `{schedule_id?}` | `{message}`; `409` | Undo easier |
| POST | `/app/api/session/{date}/resend` | `{schedule_id?}` | `{message}`; `409` | Send again |
| GET | `/app/api/not100/{date}` | `?schedule_id&from=today\|session&prominent=1` | `date`, `name`, `schedule_id`, `type`, `type_label`, `colour`, `day`, `title`, `sub`, `options[]` (each: `choice`, `label`, `said` or `unavailable`, `spans[]` for days off, `ask`) — **what each choice would change, before anything changes** | Not feeling 100% sheet |
| POST | `/app/api/not100/{date}` | `{choice: original\|lighter\|easy\|swap\|skip\|days_off, days?, schedule_id?, retry?}` | `{message, watch, watch_said, sessions, undo[]}`; `502 {error, watch_failed:true, detail}` (nothing changed) | Not feeling 100% |
| POST | `/app/api/not100-undo` | `{undo: [{remove?, delete?, put?: {workout_id, date}}]}` (the steps the change answered with; at most 30) | `{message, watch_said}` | Undo toast |

`GET /app/api/v1/plan` and `v1/plan/week`: a Garmin session that is today's or later, not run, not a race
carries `scheduleId` (the id its not100 routes take) and `not100: {prominent}` (`prominent` is false there; only Today's own
session stands out on a back-off day). Plan's session screen shows *Not feeling 100%* from it; the routes above are the same,
with `from=session`.

`GET /app/api/v1/plan` and `v1/plan/week`, additive (Dec 8, runs not on the plan): a Garmin session already run or missed
carries `outcome` (`on`, `over`, `short` or `missed`, the web week's own rule, `app._outcome`) with `plannedKm` (its `distanceKm` is what was run).
A day holding a run or ride that isn't on the plan carries `extras: [{id, date, title, typeLabel ("Extra" or "Ride"), sport,
km, minutes, sub ("Not on the plan · 28:40"), runId}]` beside its sessions (a rest day stays a rest day). A week with extras
sends `doneKm` with the extra runs in it (rides aside), and its `summary` counts them too; such a run is never the `runId` a
planned session falls back to.

The same two routes, additive (Dec 26, the web week's progress line): `doneKm` is the web's whole figure whenever Garmin's
week has a total; `headingKm` is the web's "on course for" (`app._week_heading`), this week only and only when it differs
from the plan; `hard: {done, planned}` counts the web's hard sessions (no long run, nothing optional), `null` when there are none.
| POST | `/app/api/match` | `{action: session\|extra\|undo, activity_id, schedule_id?}` | `{message, watch_said?}`; `404` when match-v2 is off for the person | Run counted as… |
| POST | `/app/api/partial` | `{choice: leave\|add\|skip\|reopen, schedule_id}` | `{message, watch_said?, undo?}` | After a partial run |
| GET | `/app/api/race-prompt` | — | `{}` or a card: `key`, `case` (no_plan\|close\|after), `weeks_out`, `name`, `when`, `title`, `sub`, `facts[]`, `cta`, `row_sub`, `mode` (card\|row) | Today's race card |
| POST | `/app/api/race-prompt` | `{key, action: cta\|snooze\|not_goal, case}` | `{message}` or `{ok}` | Race card buttons (the native Today too, Dec 26: its button opens `/build?from=race&race=<key>`) |

## Plan and plan builder

| Method | Path | Request | Response (top-level keys) | Screen |
| --- | --- | --- | --- | --- |
| GET | `/app/api/plan` | `?week=YYYY-MM-DD` (a Monday) | `today`, `week` {starts, title, range, done, planned, current, hard, days[], previous, next, ask_next, ask, rest_note}, `next_week` {starts, title, planned, range, sessions[]}, `block` {title, name, dates, bars[], phases[], phase_lines[], verdict, stats[], blocks[], ask}, `manage` {count, from, to}, `assistant`, `credit`; or the empty/`get_plan` states | Plan (week and block) |
| POST | `/app/api/plan/remove` | `{confirm: "remove"}` | `{message}`; `409` | Remove plan |
| POST | `/app/api/plan-choice` | `{option, position, screen}` | `{ok}` (records which of the two "Get your plan" choices was picked) | Get your plan |
| GET | `/app/api/plan-choice/form` | — | `{km, days[], long_day}` (prefill from Garmin) | Plan with Claude/ChatGPT form |
| POST | `/app/api/plan-choice/link` | the form's answers | `{prompt, claude, chatgpt, claude_app}` (links only; no model call) | same |
| GET | `/app/api/build` | `?replace=1` | `avg_km`, `longest_km`, `longest_on`, `bars[]`, `days`, `level`, `level_line`, `predictions[]`, `races[]`, `usual_days[]`, `long_day`, `faster_ok`, `starts`, `after`, `after_said`, `thin`, `plan_goal`, `window` {from, to, said}, `replacing`, `today`, `assistant`, `ask`; `404` when the builder is off | Builder, step 1 |
| POST | `/app/api/build/plan` | `{answers, preview, replace}` (the seven steps; `answers.start` is a Monday, or absent for the soonest) | goal times, amounts, `start` {date, said, note, picked, options[]} and a week-by-week preview; writes nothing | Builder preview |
| POST | `/app/api/build/send` | `{answers, retry, replace, from, existing}` | `{state: sending\|done\|error, sent, total, weeks, first_date, said…}`; starts a background job that puts the plan on Garmin | "Put it on my Garmin" |
| GET | `/app/api/build/send` | — | the job's state (`none` when there's none) — polled every couple of seconds | Sending progress |

The native app uses all four (`mobile/src/features/planBuilder/source.ts`, routes `mobile/src/app/build/`). On a `404` it falls back to the shorter first-run steps, and with no `start` in the answer it shows no start.

The builder is on for preview accounts, or everyone with `GARMIN_MCP_BUILDER=1`.

## Crew and You

| Method | Path | Request | Response (top-level keys) | Screen |
| --- | --- | --- | --- | --- |
| GET | `/app/api/crew` | `?week=next` | `kicker`, `headline`, `showing`, `hero` {date, dow, n, slot, type_label, colour, tag, names, faces[], you_in, kicker, line, whatsapp}, `also[]`, `days[]`, `people[]`, `invite` {url, shown, code}, `none` (not in a crew), `assistant`, `ask`, `credit` | Crew |
| GET | `/app/api/you` | — | `name`, `initial`, `since`, `watch` {name, synced, line}, `groups[]` (rows: assistants with a live sign-in, units, zones, threshold pace, goal race…), `times` {options[], chosen[]}, `assistant`, `ask`, `privacy` | You |
| POST | `/app/api/you/times` | `{times: [...]}` | `{message}` | Usual run times |
| POST | `/app/api/you/delete` | `{confirm: "delete"}` | `{message}`; deletes the account, the same as `/disconnect` | Delete account |

## Notifications (Web Push today)

| Method | Path | Request | Response | Notes |
| --- | --- | --- | --- | --- |
| GET | `/app/api/push` | — | `{key (VAPID public key), on_somewhere, heads_up?, pwa?, kinds?}` | `pwa` = PostHog flag `pwa-v2` |
| POST | `/app/api/push` | one of: `{subscription, tz}` (register this browser); `{off: true, endpoint}`; `{kind: today\|plan\|weekly, on, where}`; `{heads_up: <time>}` | `{ok, kinds?, heads_up?, message?}`; `400` | Stored in `push_subs` (endpoint, p256dh, auth): **Web Push only**, no APNs/FCM |

## Analytics

| Method | Path | Request | Response | Notes |
| --- | --- | --- | --- | --- |
| POST | `/app/api/event` | `{name, properties}` | `{ok}` | Only allowlisted names (`app.APP_EVENTS`, `app.PWA_EVENTS`) and keys (`app._EVENT_KEYS`) pass; the server sends them to PostHog as `app_<name>` (or the PWA event's own name) with the person's hashed id. The page never talks to PostHog itself. |

## Pages the app links out to (not API)

`/app/` (the PWA), `/connect` (Daash's Garmin page), `/official/*` (Garmin's
official OAuth), `/disconnect`, `/crew/{link}` (a crew's public page),
`/share/#…` (a run's share image), `/garmin-export` and `/history` (adding past
runs), `/email/*` (weekly email links).

## From the chat pilot (#22, not on main)

| Method | Path | Request | Response | Notes |
| --- | --- | --- | --- | --- |
| GET | `/app/api/features` | — | `{}` or `{"chat": true}` | The seed of a features endpoint (`coach_enabled`). |
| GET | `/app/api/chat` | — | `{messages[], starters[]}` | 404 unless allowlisted |
| POST | `/app/api/chat/send` | `{text, starter}` | server-sent events: `start`, `tool`, `delta`, `pending`, `done`/`error` | |
| POST | `/app/api/chat/action` | `{id, decision: confirm\|decline}` | `{id, status, message, refresh}` | Runs a stored write once; the pattern for confirm-before-watch-write |
| POST | `/app/api/chat/feedback` | `{id, value: up\|down}` | `{ok}` | |
| POST | `/app/api/chat/new` | — | `{ok}` | |

## Auth today, and what a native client needs

**Today (PWA).** Daash runs its own OAuth 2.1 authorization server
(`oauth.py`, on the MCP SDK). The PWA is a first-party public client,
`daash-app`, registered at start-up with one redirect URI,
`<base>/app/callback`. Sign-in is authorization code + PKCE (S256) through
the browser; the PWA keeps the access and refresh tokens in `localStorage`
(`daash.access`, `daash.refresh`), sends `Authorization: Bearer` on every
call, refreshes on a `401` and retries once, and signs out with `/revoke`. No
cookie is involved in `/app/api/*` (cookies exist only on the Garmin
connect pages, for an A/B arm and a same-browser check). Two shortcuts mint
tokens directly: a single-use handoff code from a chat card, and an emailed
6-digit code.

**Native, as built (milestone 13).** The app is the same first-party client,
`daash-app`, with a second redirect URI, `daash://oauth/callback` (the app's scheme);
`oauth.first_party` and `recognised_redirect` accept it, and no other client may register
it. `mobile/src/api/auth.ts` opens `/authorize` in an `expo-web-browser` auth session with
PKCE (S256), swaps the code at `/token`, keeps both tokens in expo-secure-store, refreshes
before expiry and once on a `401` (one refresh in flight), and revokes on sign out. Every
native route the app calls is under `/app/api/v1/`, plus the existing `/app/api/features`,
`/app/api/chat*`, `/app/api/you/delete` and (Dec 4, Today's Not feeling 100%) `/app/api/not100/{date}` and
`/app/api/not100-undo`. The list below is the analysis that led there
(it proposed a private-use `run.daash.app:` scheme; the existing `daash` scheme was kept).

**What native needs.**

1. **A redirect URI the OS hands back to the app.** `daash-app` only accepts
   `https://…/app/callback`, which on a phone opens the PWA, not the app. Add
   a native first-party client (or a second redirect on `daash-app`) with a
   private-use scheme, `run.daash.app:/oauth/callback` (RFC 8252), and treat
   it as first-party (no consent page) in `oauth.first_party` and
   `recognised_redirect`. The app opens `/authorize` in
   `ASWebAuthenticationSession` (iOS) / Custom Tabs (Android) via
   `expo-auth-session` / `expo-web-browser`, never a WebView, so the Garmin
   pages run in the system browser and Daash never sees a Garmin password typed into the app.
2. **Secure token storage.** Refresh token in the Keychain / Android Keystore
   (`expo-secure-store`), access token in memory. A widget extension needs
   the token or a snapshot: share through an App Group (iOS) / app-private
   storage (Android).
3. **Refresh.** Same `/token` refresh grant. Serialize refreshes (one in
   flight) because rotation retires the old token once the new one is used.
4. **Email code and handoff** work as they are from native: they return tokens
   in the JSON body.
5. **Deep links.** For "Open in Daash" from a chat card or the weekly email to
   open the app instead of the PWA: Universal Links / App Links need
   `/.well-known/apple-app-site-association` and `/.well-known/assetlinks.json`
   served by the hosted server, covering `/app/*`. The existing `?login=`
   handoff code then signs the app in too.
6. **Sign in with Apple / Google.** Not present. Daash's identity is an email
   address (from Garmin or the email code). See PLAN.md for when Apple's
   guideline 4.8 would require Sign in with Apple, and OPEN_QUESTIONS.md.

## Native v1: the Coach's lines and Easier / Harder

Both are server-side (`garmin_mcp/coach_lines.py`, `garmin_mcp/native.py`); the app's half is
pinned by `mobile/src/api/contract.test.ts` and `mobile/src/live.flows.test.tsx`.

| Route | Field | Shape |
|---|---|---|
| `GET /app/api/v1/today?coach=1` | `readiness.coachLine` | string or null; at most 2 sentences, 160 characters |
| `GET /app/api/v1/plan?coach=1` | `weeks[].days[].sessions[].detail.coachNote` | string or null on each detail |
| `POST /app/api/v1/plan/propose?coach=1` | `coachNote` (top level) | string or null; `rule` and `disclaimer` unchanged |
| `POST /app/api/v1/onboarding/plan` (`"coach": true`) | `coachNote` (top level) | string or null; not stored |
| `GET /app/api/v1/runs/{id}?coach=1` | `coach` | `{debrief}` or null |

- **Absent** when the Coach is off (no `coach`, or the person isn't one `/app/api/features`
  answers `{"chat": true}` for). **Present** with it on, as a string or null: null when the
  model was slow, its guard dropped the line, or the person reached the day's cap. Lines are
  filled in the background, so a later load (or pull to refresh) can bring one the first
  didn't have; the reveal is fetched once, so it has its line inline or not at all.
- Words only: every other byte of the payload is the same with the field there or not, and
  the app's parity tests check every number is identical with the Coach on or off. The app
  draws a line only when it passes the reply guard (`features/coach/lines.ts`); null draws
  nothing, and the screen shows its rule line and its "Ask about this" as it does without.
- **Easier / Harder.** `detail.adjustable` is the server's, per session: true only for a
  planned, not-done session of a stored plan (the payload has `basis`) with at least one
  pace step in a named zone, and not already a stepped copy (Edit in the builder instead).
  The app re-steps the targets on the phone with `domain/paces.ts` (the twin of
  `garmin_mcp/domain/paces.py`, ±2 % a step, up to ±3) and, after the confirm sheet, sends
  one `POST /app/api/v1/watch/ops {"id": "adjust:<sid>:<step>@<ms>:0", "kind": "replace",
  "session_id": "<sid>", "date": "<YYYY-MM-DD>"}` with no `workout`. The server re-steps the
  same targets, makes the new version (named `"<title>, <2n>% easier|harder"`), puts it on
  the day and takes the old one off, idempotent by the op id. `{"synced": false}` is
  accepted; `{"refused": "…"}` is shown in its words and not retried. The new version has a
  new session id: the app fetches the plan again and the session screen follows it there.

## Native v1: one week at a time

| Route | Params | Answer |
|---|---|---|
| `GET /app/api/v1/plan/week` | `start=YYYY-MM-DD` (any day: its Monday; anything else is 400 "Choose a week."), `count=1..4` (default 1, clamped), `coach=1` | `{ today, currentWeek, requested: [Monday], weeks: [PlanWeek + status] }` |

- `PlanWeek` is the `/plan` week: `start`, `number` (0 outside the plan), `title` ("Week 19 of 26 · Build", "Week 26 of
  26 · Race week", "Before your plan", "After your plan"), `summary`, `days[]` of sessions. `status` is `ok`,
  `outside_plan` (before week 1 or after the race week: `days: []`, `summary: ""`) or `not_read` (the Garmin calendar
  read never reached it: `days: []`, `summary` is the date range only). `status` is also on the five weeks `/plan`
  sends, always `ok`. A week outside the plan or never read has no days: no "Rest day" row is invented.
- No block, trends, summary or fitness: the weeks only, so a call is cheap. A week the window already holds is the same
  week from either route. The Garmin answer is kept 60 seconds per person, so a swipe through several weeks is one
  `get_plan`; a pull to refresh (`X-Daash-Fresh: 1`) reads it again.
- Additive: an old server answers this path 404, which the app reads as "this server doesn't have it" and says so,
  never drawing another week's sessions under the wrong header. `/plan` is unchanged. `plan.source` (`"garmin"` or
  `"daash"`) is new on the plan object; without it the app reads `plan.id.startsWith("garmin:")`.
- The reveal (`POST /app/api/v1/onboarding/plan`) adds `startsNote` when the plan was shortened to 26 weeks.

## Native v1: Remove this plan (Dec 3, the owner's answer 5)

| Route | Body | Answer |
|---|---|---|
| `GET /app/api/v1/plan/remove` | none | `RemovalPreview`: `{ removable, reason, calendarSessions, from, to, plannedSessions, keptPast, notFromDaash }` |
| `POST /app/api/v1/plan/remove` | `{"confirm": "remove"}` | `RemovalPreview` + `{ removed, partial, failedSessions, failedWorkouts, message }` |

- What goes: the MCP tool `remove_plan` for every plan Daash made that is on the runner's Garmin calendar from today on
  (each session unscheduled, its workout deleted unless a kept past date still uses it), and the plan the app keeps
  (`native_plans`, with its changed-weeks note). What stays: recorded runs, past sessions, and every session Daash didn't
  make (no Daash plan code in its name: a workout the runner added, a Garmin Coach plan). Only the signed-in person's
  calendar and plan: the body names nothing else, and anything else in it is ignored.
- `GET` reads only (remove_plan's own read, `server.plan_sessions_ahead`, through the calendar memory): `calendarSessions`
  from `from` to `to`, `plannedSessions` of the app's plan not on Garmin yet, `keptPast`, `notFromDaash`. `removable` is
  false with `reason` `"none"` (nothing at all) or `"not_daash"` (only sessions Daash didn't make). It is not counted as a
  screen opened (`app_viewed`).
- `POST` without the confirm is 400 *"Confirm to remove the plan."*; a second POST while one is with Garmin is 409. Not
  removable: 200 `removed: false` with the reason and *"There's no plan from Daash to remove."* or *"The sessions on your Garmin
  calendar weren't made by Daash, so Daash can't remove them. Change them in Garmin Connect."*: nothing touched, so asking again
  is safe. Garmin failing before anything came off: the usual 502 (or 409 `reconnect_needed`). Garmin taking only part of it:
  200 `removed: true, partial: true` with `failedSessions` (still on the calendar: asking again takes them) and
  `failedWorkouts` (off the calendar, left in the workout library, as remove_plan leaves them); the app's plan is kept until
  Garmin's part is whole, so a retry still finds it. One event, `native_plan_removed`, with counts only
  (`sessions`, `planned`, `partial`, `failed`).
- Additive: an older server answers both 404 (the catch-all), which the app reads as "this server can't remove plans" and keeps
  *"Change this plan"* with no Remove.

## Native v1: Plan rows and recent activities (Dec 26)

Additive, Dec 26 (what the web week's row says): a done session also carries `donePace` ("5:15/km"), `doneTime` ("44m 42s") and
`plannedMinutes`; any session may carry `optional: true` and `alsoOn` ("Wed 16", a hard session whose workout is on another day of
the week too, `app._twins`). With no plan and nothing ahead, `v1/plan` and `v1/today` carry `recent: {runs: [{runId?, title, when,
line, type}], note?, source?}` beside `askPlan`: the last five activities of any sport (`app._recent_runs`), `runId` on runs only.

`GET /app/api/v1/runs` lists the last 12 weeks of runs. `?sport=all` (Dec 26, Activities) adds every other sport, each with
`sport`, `opens: false`, `totalKm` (null where distance says nothing) and, for a swim, `distance` ("1,500 m").

## Native v1: Run Detail (`?detail=1`, Dec 1)

`GET /app/api/v1/runs/{id}?detail=1` answers `{"id": "<activity id>", "detail": {...}}`:
the same object the web app's run screen reads from `GET /app/api/run/{id}`, produced by
the one analysis in `garmin_mcp/run_detail.py` (see APP.md, "The run screen's analysis").
The app does no analysis of its own: it draws these fields and formats them. Without the
parameter the answer is the post-run view the deployed app reads, unchanged; a server that
has not been deployed yet ignores the parameter, so the answer has no `detail` and the app
shows its header, distance and time and says the analysis is not available yet.

- Reads: the web run screen's own (plan, laps, recording, activity, workout, device, units;
  up to two earlier sessions for the comparison, and the easy runs of the weeks before),
  through the same caches. No series, route or zones, and no model: a cached `detail` is the
  same with the Coach on or off. The Coach shows only as `detail.coach` (`{text, context}`: the
  question to start it with), present only for people who have the Coach.
- `&strength=1` and `&ride=1` (Jan 1) say the app can draw a strength session and a ride. A ride's `detail` has `ride: true`
  and its own sections (APP.md, "A ride's screen").
- Errors: not a run (a swim; strength or a ride without its parameter) `404 {error: "Only runs open here for now."}`; not in
  Garmin Connect `404`; the laps unreadable `502`. The legacy path's "no recording" 404 does
  not apply: the laps are enough.
- Units: the server decides. A person on miles is sent miles (the strings and the numbers
  both, `unit: "mi"`, `pace_unit: "/mi"`, and an `X-Daash-Units` header). The app does not
  convert.
- Dates: `when` ("Tue 1 Dec · 07:10") and every date come from the run and the plan;
  `effect.next` counts from the phone's own `X-Daash-Today`.

| Field | Shape |
| --- | --- |
| `activity_id` `date`? `kicker` `when`? `name` `planned_line`? `type` `type_label` `colour` | strings and an int; `colour` is `easy`, `long`, `hard` or `race` |
| `view` | `steps`, `easy` or `plain`: which sections to draw (below) |
| `verdict` | one or two plain sentences |
| `stats` | `[{v, l, plan?}]`: distance, time, rep (or average) pace with the planned range as `plan`, rep (or average) heart rate. Three tiles with no heart rate |
| `chart` (`view: steps`) | `{mode: "steps", parts: [{k, s, p, hr, label, on, w, y, pace, hr_text}], band: {kind, lo, hi, text, top, bottom}, floor: 1, caption}`; `w` is a share of the session's seconds, `y` and the band's `top` and `bottom` are fractions of the chart's height down from its top; the app picks pixels, label gating and colours |
| `planned_and_run` | rows in the order run: `{label, kind, rep?, note, amount?, miss_text?, duration?, target?, pace?, hr?, soft?, miss?, colour, compact?}`; `kind` is also `recovery` and `extra` (compact rows: duration, pace, heart rate); a step not run is `{note: "Not run"}`; `soft` marks an off-target rep (amber, with `miss_text` in words) |
| `insights` | at most three of `{kind: opening, fade, drift or evenness, head, text, tone: note or good, value}` |
| `compare` | `{text, day, day_text, name, activity_id, basis, this, before, pace, hr?, pace_delta_s, hr_delta?}`: one sentence, absent with no earlier session of the same type |
| `easy_trend` (`view: easy`) | `{head, text, direction: better, worse, level or mixed, tone}` |
| `alignment` | `{status: matched, loose or none, extra_laps, joined, note?}`: how the laps lined up with the steps |
| `completion` | `{status: "partial", reps_done, reps_planned, not_run: [label]}`, only when planned steps were not run |
| `partial_of` | `{date, name, planned_km, ran_km}`: the run was part of a session the plan lists as missed |
| `effect` | `{head: "Counts as done" or "Part of the session" or "Not on the plan", sub, next?: {date, name, when}}` |
| `splits` | `[{km, time, seconds, pace, hr?, partial?, rest?, strides?}]`, `split_cols` on rides |
| `has_hr` `unit` `pace_unit` `share_url`? `share_text` `credit`? `easy_check`? `coach`? | `has_hr` is false when no lap had a heart rate; `share_text` is the share sheet's one line |

`view` decides the sections. `steps`: the chart and the step table. `easy`: no chart, no step
table; the stat row, `easy_trend`, the splits and `easy_check` (an easy session run harder
than its target). `plain`: header, verdict, stat row and splits, with "Not on the plan". Every
section whose field is absent is left out, with no heading.

## Gaps for native

| Gap | Today | Native needs |
| --- | --- | --- |
| Push | Web Push (VAPID) only, `push_subs` keyed by browser endpoint | Device registration for APNs/FCM (or Expo push tokens), a `device_tokens` table, a sender branch in `push.py`, same kinds (`today`, `plan`, `weekly`) and heads-up time |
| API versioning | None. `X-Daash-Build` makes an open PWA reload after a deploy; a store app can't | `/app/api/v1/…` (aliases of today's handlers), a client header (`X-Daash-Client: ios/0.1.0 (12)`), and a `GET /app/api/v1/meta` with the minimum supported app version, so an old build can be told to update instead of breaking |
| Contract | Screen-shaped dicts built by hand, no schema | A recorded contract (snapshot tests of each answer's shape) now; typed models and an OpenAPI file later, to generate the TS client |
| Offline | PWA keeps each answer in `localStorage` and draws it first | The same idea with a persisted query cache; writes never queue offline (they must be confirmed and run by the server) |
| Background refresh / widgets | None | A small, cheap `GET /app/api/v1/glance` (today's session, readiness, week ticks) served from what the server already holds, for widgets and background fetch |
| Rate limits | Per-person: at most 2 Garmin requests in flight (`gate.py`); Garmin's 429s back off. No limit on `/app/api/*` itself | A soft per-person cap for background/widget requests so a widget can't spend someone's Garmin allowance |
| CORS | Not needed (PWA is same-origin); a few public JSON routes send `*` | Not needed: native requests aren't browser requests |
| Cookies | None on `/app/api/*` | None needed |
| Confirm before a watch write | The PWA shows what a change does before the tap (Not feeling 100%'s `said`, the Move sheet), but the POST runs at once: the confirm is in the UI only | A server-enforced two-step change (preview, then confirm by id), as #22 does for chat; see PLAN.md |
| Feature flags | Scattered: PostHog flags (`pwa-v2`, `tools-v2`, `match-v2`), env (`GARMIN_MCP_BUILDER`), preview accounts, #22's `/features` | One `GET /app/api/v1/features` answering every flag the app needs (`coach`, `builder`, `match_v2`, providers; `plus` is gone, see DECISIONS.md "Plus removed") |
