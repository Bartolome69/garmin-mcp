# Polar (direct, read-only)

Code: `garmin_mcp/providers/polar.py`. Test: `tests/polar_test.py` (a stand-in
AccessLink; nothing reaches Polar).

Daash reads a Polar owner's exercises, sleep and Nightly Recharge from Polar
AccessLink v3. It writes nothing to Polar: AccessLink has no way to put a
workout on a Polar watch.

## What's built

- **Connect** on the You screen, behind the PostHog flag
  `provider_polar_enabled` (Daash's own accounts see every card). OAuth at
  Polar Flow, code swapped with HTTP Basic, then the person is registered with
  Daash's client (`POST /v3/users`; 409 means already registered and is fine).
  Stored: the access token and Polar user id, encrypted. Nothing else.
- **Disconnect** de-registers (`DELETE /v3/users/{id}`), which revokes the token.
- **Reads** (`PolarClient`): `exercises()` (last 30 days), `exercise(id)`,
  `nights()` (last 28), `recharges()`. Shapes for Daash's tools:
  `summarise_exercise`, `details` (summary only, no laps), `nights_by_date`
  (sleep and Nightly Recharge joined by date), `merge_key`.
- **Limits**: AccessLink counts the client's calls together (500 + 20 per
  person a 15 minutes, 5,000 + 100 per person a day). Daash stays under the
  floor (450 and 4,500, 200 per person a day) with its own `Budget`, and a 429
  pauses every call. Reads are remembered (exercises 15 min, nights 1 h).
- **Polar-only sign-up** (`garmin_mcp/polar_signup.py`, on the shared
  `provider_signup.py` path): a Daash account with no Garmin, keyed on Polar's
  user id, route and provider `polar`. The Connect page's watch list sends
  Polar owners to `/polar/signup` when it's on for their browser, otherwise to
  the Intervals.icu guide. Its tools: get_activities, get_activity_details
  (summary), get_sleep_data (with Nightly Recharge), get_readiness (Daash's own
  call from Polar's sleep, HRV and load) and get_connection_status; anything
  else answers `NOT_ON_POLAR`. Today, Plan and You answer from Polar. Polar
  can't be disconnected on its own; deleting the account de-registers.
  Test: `tests/polar_signup_test.py`.

Gate (Fly settings): `POLAR_SIGNUP` off (default) | invite | open, and with
invite `POLAR_SIGNUP_INVITE`, a word: `/connect?polar=<word>` turns it on in
that browser (cookie `daash_polar`, a year).

Not built: Polar's data in a Garmin account's tools (the link is stored,
nothing reads it), webhooks (reads are live and cheap), exercise samples or
laps, translations. Polar owners who come through Intervals.icu are let in
there as before.

## Settings (Fly secrets)

| Name | |
|---|---|
| `POLAR_CLIENT_ID`, `POLAR_CLIENT_SECRET` | Daash's client at admin.polaraccesslink.com. Without them Connect stays off. |
| `POLAR_REDIRECT_URI` | default `https://daash.run/app/connect/polar/callback`; must match the client's redirect |
| `POLAR_AUTH_URL`, `POLAR_TOKEN_URL`, `POLAR_API_URL` | Polar's defaults; tests point them at the stand-in |

## To confirm on the first real sign-in

AccessLink's own pages weren't reachable from where this was written; the
shapes come from Polar's example client and AccessLink's v3 reference as quoted
there.

- The token answer's `x_user_id` and long `expires_in` (no refresh token).
- A 403 on registration when the person hasn't accepted Polar's consents.
- Whether sleep and Nightly Recharge need their own data types on the client.
  Daash's client was made (Dec 17) with Exercise, Daily activity and Physical
  information; without sleep Polar answers 403 and Daash reads no nights.
- Exercise field names (`detailed_sport_info`, `training_load_pro`, `ascent`).
