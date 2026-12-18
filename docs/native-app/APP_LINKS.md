# Open in Daash links open the native app

Chat cards, the app line in a chat and the welcome emails link to
`https://mcp.garmin.daash.run/app/#/<route>?login=<code>&source=…`. With the native app installed,
Android App Links and iOS Universal Links open the app instead of the browser, and the app spends the
single-use code for this person's tokens (the same `POST /app/api/sign-in/handoff` the web app uses).
Without the app, nothing changes: the browser opens the web app as before.

## How it fits together

| Piece | Where |
| --- | --- |
| Android intent filter for `https://mcp.garmin.daash.run/app` and `/app/` (`autoVerify`) | `mobile/app.json` `android.intentFilters` |
| iOS associated domain `applinks:mcp.garmin.daash.run` | `mobile/app.json` `ios.associatedDomains` |
| `/.well-known/assetlinks.json` | `garmin_mcp/hosted.py` `android_asset_links`, from `DAASH_ANDROID_CERT_SHA256` |
| `/.well-known/apple-app-site-association` (paths `/app`, `/app/` only) | `garmin_mcp/hosted.py` `apple_app_site_association`, from `DAASH_IOS_TEAM_ID` |
| https link to `/link?to=…&code=…` | `mobile/src/app/+native-intent.tsx`, `mobile/src/api/handoff.ts` |
| Spending the code, then the screen | `mobile/src/app/link.tsx` |

Web routes map to the app's screens: `today`, `plan` (and a dated `session/…`, which the app has no
route for), `coach`, `progress`, `you`, and `run/<id>` (Today's run screen). Anything else opens Today.

Signed in already, the code is only spent (`signed_in: true`) and the app opens the screen. A spent or
expired code shows "Not signed in" with Sign in, and "Email me a fresh link" when the server answers
`fresh: true` (welcome links today, chat links once the email fallback is in).

The server counts these opens as `app_magic_link_opened` / `app_signed_in` with `opened_in: native`.

Only `/app` is claimed: `/authorize`, `/connect`, the API and every other page stay in the browser,
so the app's own sign-in (which runs `/authorize` in a browser session) is unaffected.

## Turning it on

The files claim nothing until their settings are set, so the server can ship first.

1. **Android fingerprint.** `npx eas-cli@latest credentials -p android`, pick the build profile you
   install from (preview today), and copy the keystore's SHA-256 fingerprint. Once the app is on
   Google Play with Play App Signing, also add the app signing key's SHA-256 from Play Console
   (Test and release › App integrity), comma separated.
2. **iOS team id** (when iOS builds start): the 10-character Team ID from developer.apple.com ›
   Membership details.
3. Stage both on Fly so they ride the next deploy instead of restarting the machine now:
   `fly secrets set --stage -a garmin-mcp-1b4387 DAASH_ANDROID_CERT_SHA256=<sha256> DAASH_IOS_TEAM_ID=<team>`
4. Deploy the server. Check `https://mcp.garmin.daash.run/.well-known/assetlinks.json` lists the
   fingerprint, and Google's view of it:
   `https://digitalassetlinks.googleapis.com/v1/statements:list?source.web.site=https://mcp.garmin.daash.run&relation=delegate_permission/common.handle_all_urls`
5. **New native build** (an OTA can't add intent filters or entitlements):
   `eas build -p android --profile preview`, and `eas build -p ios` when iOS is set up (EAS turns on
   the Associated Domains capability from `app.json`). Android checks the file when the app is
   installed, so install the new build after step 4. Check on the phone: Settings › Apps › Daash ›
   Open by default should list `mcp.garmin.daash.run` as verified (or
   `adb shell pm get-app-links run.daash.app`).

## Where it may still open the browser

- An app that opens links in its own in-app browser instead of handing them to the system can keep
  the link there. Test a card's Open in Daash in the Claude and ChatGPT apps on both phones.
- iOS doesn't open a Universal Link that the person reaches by typing it or from a page already on
  `mcp.garmin.daash.run`; a tap from another app or an email does.
- A long-press › Open in browser is always honoured.
