# The store reviewers' demo account

App Store and Google Play review need an account that signs in and shows the
whole app. Daash signs in with a Garmin login, so the server has one address
and password that sign in to a demo runner instead (`garmin_mcp/review_demo.py`):
a half-marathon block around today, with runs, sleep and readiness. Nothing
reaches Garmin, and what a reviewer sends to the "watch" stays on the server
until the next day or restart.

## Turning it on

Pick an address on a domain you own and a long random password, then:

```sh
fly secrets set -a garmin-mcp-1b4387 \
  REVIEW_DEMO_EMAIL=review@daash.run \
  REVIEW_DEMO_PASSWORD='<16+ random characters>'
```

Setting secrets restarts the server. With either secret unset, or a password
under 12 characters, there is no demo account and the address signs in
through Garmin like any other. To close it after review: `fly secrets unset
-a garmin-mcp-1b4387 REVIEW_DEMO_PASSWORD`. The demo account's stored
session then reads as signed out.

## What to give the stores

App Store Connect, App Review Information, and Play Console, App access:

> Sign in: tap "Sign in", then use the email and password below on the Garmin
> Connect sign-in page. This is a demo account: it shows a sample runner's
> training plan, runs and recovery, and nothing is sent to a real Garmin
> account or watch. The Coach tab asks for permission before anything is sent
> to the AI provider (Anthropic).

The reviewer can delete the account from You, Privacy. Signing in again makes
it afresh.
