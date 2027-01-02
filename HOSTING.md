# Running the hosted version

The local install needs none of this. This is for serving a handful of people
who shouldn't have to open a terminal.

Each person signs in once at `/connect` and gets a private URL:

    https://your-host/u/<random>/mcp

They paste that into Claude → Settings → Connectors → Add custom connector. It
works on the web and mobile apps as well as desktop. No OAuth server is needed,
because Claude accepts a bare URL — **so the URL is the credential.** Anyone
holding it can read that person's Garmin data.

## The one real constraint

Cloudflare, in front of Garmin's SSO, blocks datacenter IP addresses. Verified
from a GitHub Actions runner: an actual login attempt gets a `403` bot
challenge, while `connectapi.garmin.com` answers normally with its own
application-level `403` and no challenge.

So **sign-in needs a clean egress IP; everything else does not.** People already
connected keep working, because their token refreshes against the data API.
Only new sign-ups hit the blocked path.

Two ways to deal with it:

- A dedicated outbound IP from your host (Fly, Railway Pro, etc).
- A small VPS on a residential-ish IP, used only for sign-in, via
  `GARMIN_MCP_LOGIN_PROXY`. Around $4/month. Nothing else routes through it.

Without either, expect sign-ups to fail intermittently while your own already-
connected account works perfectly — which is exactly the failure you won't
notice.

Even from a clean address, Garmin limits how many sign-ins it takes from one
place, and every user signs in through the same one. When Garmin answers "too
many" (429) or blocks the address (403), the server pauses all sign-ins for 30
minutes and tells anyone who tries how long to wait, rather than passing their
attempts on: each one would count against the shared limit and push it towards
a block. Someone already entering a two-factor code can still finish. The pause
lives in memory, so a restart lifts it.

## Configuration

| Variable | Purpose |
| --- | --- |
| `GARMIN_MCP_SECRET` | **Required.** Fernet key encrypting stored tokens. Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `GARMIN_MCP_DB` | SQLite path. Defaults to `/data/garmin-mcp.sqlite3`; put it on a volume. |
| `GARMIN_MCP_BASE_URL` | Public URL, used when showing someone their connector link. |
| `GARMIN_MCP_LOGIN_PROXY` | Optional. Proxy used **only** for sign-in. |
| `GARMIN_MCP_INVITE` | **Set this.** Sign-up is open to anyone who finds the host without it. Give friends the code along with the link. |
| `GARMIN_MCP_POSTHOG_KEY` | Optional. A PostHog project key. When set, the server reports these events: a sign-in succeeded, a sign-in failed (with a one-word reason), a connection was used for the first time, a connection was used on a given day (once per person per day), a tool was used (its name only, once per person per tool per day), the one-time what's-new note was shown, someone unsubscribed from update emails, Claude was refused a token renewal (with a one-word reason), which it shows as an expired connection, and the weekly keep-alive found a Garmin session it could not renew. Each carries a few flags, the masked email address and an unreadable per-person id. The full address goes only on the person's PostHog profile, set when they connect, whether through Garmin, Intervals.icu, Suunto or Polar; never a password, a token or any Garmin data. The store also keeps each connected person's email, encrypted like their token, and deletes it with the row on disconnect. Unset, nothing is sent. |
| `STRIPE_WEBHOOK_SECRET` | Optional. The signing secret (`whsec_...`) of a Stripe webhook endpoint pointed at `/stripe/webhook`, sending `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid` and `charge.refunded`. Every delivery's signature is checked against it; with it unset the endpoint answers 503 and does nothing. Each payment for the Back Daash links becomes one `supporter_payment_completed` event (kind, amount, currency, and the surface and placement of the person's last tap on a Back Daash link in the 24 hours before) under the person's unreadable per-person id, and sets `supporter_status`, `supporter_kind` and `supporter_since` on them. A monthly renewal becomes `supporter_payment_renewed` and a refund `supporter_payment_refunded` (amount and currency), so revenue is completed plus renewed minus refunded. Nothing from Stripe's customer details is read or sent: no email, name or message. |
| `GARMIN_MCP_POSTHOG_HOST` | Optional. PostHog ingestion host; defaults to the EU one. |
| `GARMIN_MCP_POSTHOG_FLAGS_KEY` | Optional. PostHog's feature flags secure API key, for the switches that can be set to `flag` (`DAASH_PRO`, `WELCOME_HOLDOUT`). Flag definitions are downloaded once a minute and decided on the server (`garmin_mcp/flags.py`, which lists what a release condition can use); no request ever waits on PostHog. Without it, or with PostHog out of reach, those switches use their fallback. |
| `GARMIN_MCP_AI_TRACES` | Optional. The share of ordinary tool calls sent to PostHog's AI observability as a trace, with a span per Garmin request (`garmin_mcp/tracing.py`); defaults to `0.1`. Failed, slow (3 s or more) and internal calls are always sent. `0` turns tracing off altogether. Never a tool's inputs or answer. |
| `GARMIN_MCP_AI_TRACES_DAILY` | Optional. Most AI observability events one machine sends in a UTC day; defaults to `1000`: the count starts again when the server does, so a day with three starts can send 3,000, which still keeps a month inside PostHog's free 100,000. |
| `GARMIN_MCP_EVENTS` | Optional. `full` sends every product event one by one. Unset, the busiest routine ones (repeat reads of a tool, token refreshes that worked, cards opening) go as an hourly count instead, to stay inside PostHog's free 1,000,000 a month (`garmin_mcp/event_budget.py`). |
| `GARMIN_MCP_PREVIEW` | Optional. Turns preview features on for some accounts before everyone. Preview now: Garmin's official API (`garmin_official`), the workout card (`get_session`), `update_shoes`, the plan checker (`check_plan`, and checks on `create_plan` and `get_plan`), and the weekly mention of the Daash app (below): a comma separated list of the Garmin sign-in addresses to include, or `on` for everyone. Unset, nobody sees them. Addresses are compared as fingerprints and never stored. Takes effect in the next new chat, with no reconnecting. |
| `GARMIN_MCP_APP_LINK` | Optional. Everyone's `get_plan` and `create_plan` answers and plan card carry the Daash app's link, signed in, for when they ask for the app. `off` takes it back to preview accounts alone. |
| `GARMIN_MCP_APP_OFFER` | Optional. At most once a week, for someone who hasn't opened the app in two weeks, the plan's answer asks the model to mention the app in one plain line. Preview accounts have it; `on` gives it to everyone. Each one sends `app_link_offered`, and every link says where it was given (`from=chat`, `chat_offer`, `session_card`), which `app_viewed` records. |
| `PORT` | Defaults to 8000. |

### The welcome email

One email about an hour after someone first connects (`garmin_mcp/welcome.py`), off by default. The
weekly email (`WEEKLY_EMAIL=on`) is separate: with it off, the stuck-connection and first-run emails and
phone notifications carry on.

| Setting | Default | |
|---|---|---|
| `WELCOME_EMAILS_ENABLED` | off | `on` sends it. The first pass with it on starts the 50/50 test: only people who connect after that are in it. Off, nobody is sent it or given a group. |
| `WELCOME_EMAILS_DRY_RUN` | off | `on` (with the one above) only logs who would get it. Sends, records and starts nothing. |
| `WELCOME_EMAIL_CAP` | 80 | The most a day. `EMAIL_RESERVE` (20) of `RESEND_DAILY_CAP` (100) always stay for sign-in codes, and `RESEND_MONTHLY_CAP` (3,000) is kept to. |
| `WELCOME_HOLDOUT` | unset | `flag` lets PostHog's `welcome-email` flag choose the group: `control` is never sent it, `test` is. Anything else, or no answer from the flag, is the split below. Everyone is given a group as they connect, before anything that could skip them is looked at, and it never changes. |
| `WELCOME_HOLDOUT_PCT` | 50 | How many new people in a hundred are in `control`. 0 sends it to everyone new. The test has no end date: it runs until this, the flag or the first switch changes. |

See it without sending: `python scripts/welcome_preview.py` writes the English and Korean emails as HTML.

## OAuth (optional, and the better mode)

Set `GARMIN_MCP_OAUTH=1` and the credential stops being the URL. Everyone shares
one public endpoint, `/mcp`, and identity arrives as a bearer token in an
`Authorization` header instead. `GARMIN_MCP_BASE_URL` becomes required — it is
the issuer identity in the metadata, and clients check it.

What changes for the person connecting: they paste `https://your-host/mcp` into
Claude, which sends them here to sign in to Garmin, then returns them with a
token of their own. No link to copy, nothing to keep secret, and Claude's
"anyone with the server URL can use this connector" warning goes away.

What it buys over the URL mode:

- Access tokens expire after an hour and refresh in the background.
- Each client is registered separately and can be revoked on its own.
- The credential is never in a URL, so it cannot leak through browser history,
  access logs, referrer headers or a screenshot.
- Refresh tokens are single use: a stolen one is worth one request.
- Tokens are stored as SHA-256 hashes, so the database holds nothing usable.
- Tokens are bound to this server as their audience and are refused elsewhere.

Both modes ship in the same image. Leave the variable unset and nothing changes;
existing connector URLs keep working. Turning it on does not migrate anyone —
people reconnect once, through Claude.

    fly secrets set GARMIN_MCP_OAUTH=1 -a your-app

## Revoking a link

The URL is the credential, so losing one matters. Two ways to take it back:

- **Sign in again.** A new sign-in retires every earlier URL for that email, so
  the lost one stops working. Signing in used to mint a second URL and leave the
  first live for ever — it no longer does.
- **Disconnect.** The link at the bottom of the connected page deletes the
  stored session outright.

Rotating `GARMIN_MCP_SECRET` is the blunt version: every stored token becomes
undecryptable at once and everybody signs in again. Use it if you think the
server's logs or database have been seen by someone who shouldn't have.

## Access logging is off, deliberately

Every MCP request has the user's token in its path, so an access log is a log of
everyone's credentials. `uvicorn` runs with `access_log=False`, and a logging
filter redacts `/u/<token>/mcp` from anything else that quotes a path. If you
add a log drain or a reverse proxy of your own, check it isn't recording paths.

Losing `GARMIN_MCP_SECRET` makes every stored token unreadable and everyone has
to sign in again. Nothing else breaks.

## Running it

```bash
docker build -t garmin-mcp .
docker run -p 8000:8000 -v garmin-data:/data \
  -e GARMIN_MCP_SECRET="..." -e GARMIN_MCP_BASE_URL="https://your-host" \
  garmin-mcp
```

## What is stored

The Garmin password is exchanged for tokens during sign-in and discarded — it is
never written to disk. Only the token blob is stored, encrypted with AES via
Fernet, alongside a masked email for your own reference.

No tool returns the token or the password. `get_connection_status` reports a
masked address and nothing about the server's filesystem.

## Tests

```bash
.venv/bin/python tests/hosted_test.py
```

Runs the real app over HTTP against a stubbed Garmin account and proves the part
that matters: two people's URLs resolve to their own sessions, an unknown URL is
rejected, and neither the stored token nor any server path appears in a response.

## Deploying

Everything lives on `main`: the connector, and the hosted server's own files
(`garmin_mcp/hosted.py`, `oauth.py`, `store.py`, `analytics.py`, the
Dockerfile and `fly.toml`). Running the connector locally never loads them.

Every push to `main` runs the full test suite. Nothing is deployed until
somebody starts it: Actions -> Deploy hosted server -> Run workflow, on
`main`. That run tests again, deploys to Fly only if the tests pass, and then
checks the live sign-in pages and the public address.


## Deploys and restarts

The hosted server is one Fly machine with one volume, and that volume holds
the SQLite database every account lives in. That shapes what a deploy can do.

**Every deploy has a gap of about 45 seconds.** A Fly volume attaches to one
machine at a time, so the old machine has to stop and let go of the volume
before the new one can start on it: there is no moment when both are serving.
The gap is the stop, the new machine booting, Python importing the server and
the health check passing. On 13 Dec the server was unreachable from 19:34:42
to 19:35:26 UK time, 44 seconds, for exactly that. `strategy = "rolling"` in
`fly.toml` doesn't change it, because there is only one machine to roll.

**Bluegreen (zero-downtime) deploys need two things this setup doesn't have:**
a second machine to start beside the first, and a database both machines can
use at once. SQLite on a Fly volume is one file on one machine, so a second
machine would need the database moved off the volume first (Postgres, or a
replicated SQLite such as LiteFS) and the web and worker processes made safe to
run twice. Until then, 45 seconds per deploy is the price, which is why
deploys are hand-started and timed for quiet hours.

What `fly.toml` does make safe (Dec 13):

- `[[http_service.checks]]`: Fly asks `GET /health` every 15 s (5 s timeout,
  30 s grace after start) and only routes to a machine that answers 200.
- `[deploy] wait_timeout = "5m"`: how long a deploy waits for the new machine
  to pass that check before it's called failed.
- `kill_signal = "SIGTERM"`, `kill_timeout = 30`: on a stop the server drains
  (`garmin_mcp/drain.py`). New requests, `/health` included, get `503` with
  `Retry-After: 5`; calls already running finish, for up to 20 s; writes held
  in memory are flushed; then uvicorn closes anything left within 5 s. Fly's
  default 5 s kill timeout used to cut that short. The watchdog stands down
  during a drain, since a `503` then is on purpose, not a freeze.
- After a restart nobody has a Garmin client in memory, so everyone's first
  call signs in again from their stored token. At most
  `GARMIN_SIGNIN_CONCURRENCY` (4) of those sign-ins, and of the token
  refreshes garminconnect makes during calls, go to Garmin at once
  (`gate.SignInCap`); the rest wait their turn for up to 10 s.
- Memory: an email at `GARMIN_MCP_MEMORY_WARN_MB` (600 MB) and a graceful
  restart at `GARMIN_MCP_MEMORY_GUARD_MB` (750 MB) for the web
  process; the worker restarts itself at 600 MB. Both are set for the 1.5 GB
  machine in `fly.toml`. Connections to
  Garmin share one set of trusted certificates (`garmin_mcp/tls.py`): a set each
  was most of what grew with the people using it.

`/health` also carries the deployed commit in an `X-Daash-Version` header. The
**Live is behind main** workflow reads it every morning and goes red in the
Actions tab when main has server changes that aren't deployed. It never
deploys anything.
