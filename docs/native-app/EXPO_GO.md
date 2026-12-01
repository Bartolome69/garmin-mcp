# Running Daash in Expo Go

The native app runs in the store **Expo Go** app (SDK 58) on a phone, end to end, on
sample data. The Android preview APK is different: it starts the new-runner flow against
the live API, with Daash's real sign-in (below). Purchases, widgets and remote push need a
development build.

## From your phone (no computer)

Once it's set up, each push to `claude/native-app-m12` publishes an update for Expo Go,
through the Expo workflow in `mobile/.eas/workflows/expo-go-preview.yml`.

- **One-time owner step:** on expo.dev, open the project's GitHub settings, link this
  repository and set the base directory to `mobile/`. Until that's done, pushes publish
  nothing.
- **Not yet seen to run:** the workflow was written in a container that can't reach
  expo.dev, so no run of it has been checked. Look at the first run in the **Workflows**
  tab after linking; if it fails, the computer route below still works.

1. On expo.dev, open the project, then **Updates**.
2. Open the latest update on branch **expo-go**, and open it in Expo Go (or scan its QR
   code from another screen: the Camera app on iOS, Expo Go itself on Android).
3. The **Workflows** tab shows each run; a new push publishes a new update in a few
   minutes. Close and reopen the app in Expo Go to load the newest one.

The workflow publishes to its own branch, **expo-go**, which no build channel follows, so
these updates never reach the preview APK or a store build. It sets no sample data flag:
Expo Go falls back to sample data by itself when nobody is signed in on the phone.
(Until milestone 13 it published to **preview** with the flag, which is why a fresh preview
APK opened on sample data.)

The app version, which is also the runtime version, is **0.1.1** from milestone 13 on. The
old workflow still on `claude/native-app-m12` publishes sample-mode updates to **preview**
for runtime 0.1.0 on every push there; an APK on 0.1.1 can't take them. Keep the version
above 0.1.0 until that workflow is gone from every branch that can push.

## Android preview APK (installs without Expo Go)

The `preview` profile in `mobile/eas.json` builds an APK on the `preview` channel. A fresh
install opens on the welcome and runs the new-runner flow against the live API
(`https://mcp.garmin.daash.run`): Sign in, or Set up my plan → goal → import (Connect Garmin
runs Daash's sign-in, with Garmin's behind it) or four questions → the plan → week 1 through
the confirm sheet → landed. No sample data, ever: a build on the `preview` or `production`
channel ignores `EXPO_PUBLIC_DAASH_FIXTURE` (`src/data/sample.ts`), so a screen whose
endpoint isn't on the server yet says it couldn't load, never shows the persona.

```sh
cd mobile
eas login
eas build --platform android --profile preview --non-interactive --no-wait
```

An APK on sample data, when someone asks for one, is the `sample` profile: its own `sample`
channel and `EXPO_PUBLIC_DAASH_FIXTURE=1`, labelled "Sample data" on every screen.

```sh
eas build --platform android --profile sample --non-interactive --no-wait
```

EAS makes an Android keystore on the first build. When the build finishes, open its page on
expo.dev on the phone and install the APK (Android asks to allow installs from the browser).
`eas build:list --limit 1` shows the latest build's status.

## From a computer

```sh
cd mobile
npm install
npx expo start            # add --tunnel if the phone isn't on the same Wi-Fi
```

Scan the QR code with Expo Go (Android) or the Camera app (iOS). The dev server bundle is
a development build of the JavaScript (`__DEV__`), so it also falls back to the fixtures.

## Sign-in

Daash's own OAuth (the web app's, `garmin_mcp/app/app.js`), from the app: PKCE, an
`expo-web-browser` auth session on `/authorize` for the first-party client `daash-app`,
back to `daash://oauth/callback`, then `/token`. Access and refresh tokens live in
expo-secure-store and refresh by themselves (`src/api/tokens.ts`).

- It needs the server to accept `daash://oauth/callback` for `daash-app` (the server half
  of milestone 13, `garmin_mcp/oauth.py`). Until that's deployed, Sign in ends on the
  server's "invalid redirect" page and the app says the sign-in didn't complete.
- Not in Expo Go: Expo Go doesn't own the `daash` scheme, so the browser can't hand the
  code back. Sign in from the APK (or a development build).

## Sample data

Sample data is one switch for the whole app (the London persona, dated from the phone's own
day). It is decided again whenever the sign-in state changes, not only at launch:

- **On** with no token on the phone, in Expo Go (the Expo Go preview), in a development build
  (`__DEV__`), and in a bundle made with `EXPO_PUBLIC_DAASH_FIXTURE=1` that isn't on the
  `preview` or `production` channel (the `sample` profile, a local run).
- **Off** the moment a token is on the phone (sign in), outside those builds without the
  switch, and always on the `preview` and `production` channels. Every screen then asks the
  server; one that can't answer shows its own error, never a sample number. Signing out turns
  it on again where the build allows it.
- To switch it on for a local run: copy `mobile/.env.example` to `mobile/.env` (it's
  git-ignored), keep `EXPO_PUBLIC_DAASH_FIXTURE=1`, and restart `npx expo start -c`.
  Remove the line (or set it to anything else) to switch it off.

With sample data on:

- a neutral **Sample data** strip sits above every screen (and is gone with a real
  account), so test numbers are never mistaken for real ones;
- the dates are the phone's: this week's Monday, today, and the London Marathon on its real
  Sunday (25 Apr 2027; next year's last Sunday of April once it has passed). The plan is the
  engine's own for that race, so for most of a year it starts later ("Your plan starts Mon 7
  Dec") with this week's sessions offered;
- nothing the sample shows is kept on the phone, so signing in has nothing of it to clear;
- the first screen goes straight to Today (no sign-in wall). To walk through onboarding,
  use **Sign out** in You, which ends on the welcome. (**Try onboarding** and **Reset to
  new user** are in You › Debug, which only a development build has: `npx expo start`
  with Expo Go, not a published update.);
- the Coach is on and talks only to its stand-in (the fake client), never the server's
  model (`features/coach/source.ts`);
- Make it easier, Rest and Swap work on the sample plan; Life happened and Trim need a
  connected account and say so;
- sending to the watch goes to the stand-in Garmin (`FakeGarmin`): nothing reaches a real
  watch, but every send state (sending, on the watch, failed and Resend) shows;
- Plus uses the fake store: the free week starts without paying anything.

## What works in Expo Go, and what needs a development build

| Works in Expo Go | Needs a development build |
|---|---|
| Every screen and flow on sample data: Today, Plan, post-run, the builder, the diff and watch confirm, Connections, onboarding, the paywall, the Coach | **Purchases**: no in-app purchase library is installed yet (`features/plus/store.ts`); Expo Go uses `FakeStore` |
| Light and dark, large text, VoiceOver and TalkBack | **Widgets**: the `DaashWidgets` module and the WidgetKit / Glance targets (`mobile/native/widgets/`); the widget bridge loads it optionally and writes nowhere without it; the setup screen says so |
| The notification permission and local notifications (the trial reminder) | **Remote push**: Expo Go has none on Android since SDK 53; the app never asks for a push token in Expo Go (`features/settings/push.ts`) |
| The keyboard with the Coach's composer | `softwareKeyboardLayoutMode` and other `app.json` native settings (Expo Go uses its own) |

The next step for purchases and widgets is a development build: add `expo-dev-client`
(not installed now; `eas.json`'s `development` profile expects it), a purchase library
behind the `Store` interface, and the widgets module, then
`npx eas-cli@latest build --profile development`.

## Checks

- `src/expoGo.test.ts` fails if a dependency or an import under `src/` isn't one Expo Go
  ships (or loaded through `requireOptionalNativeModule` with a fallback).
- `npx expo export --platform ios --platform android --output-dir /tmp/expo-export-check`
  bundles both platforms with no unresolved imports (checked 28 Nov; delete the output).
- `npx expo config --type public` shows `runtimeVersion` (`appVersion` policy),
  `updates.url` and `extra.eas.projectId`, which Expo Go needs to load EAS updates.
- The Expo project's slug is assumed to be `daash`; if the project on expo.dev has another
  slug, change `slug` in `mobile/app.json`.
