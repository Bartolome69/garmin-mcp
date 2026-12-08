# End-to-end flows (Maestro)

The build prompt's E2E flows (section 13) for a device or simulator, with
[Maestro](https://maestro.mobile.dev). **Not run in this repo's CI**: it has no
simulator. The same four flows run on every push as Jest integration tests over
the real routes and watch queue (`src/flows.test.tsx`, and `src/onboarding.flows.test.tsx`
for onboarding); keep the two in step. Flows 1 to 4 open `daash://today` to start past
onboarding; flow 5 starts from a fresh install.

The sample is dated from the phone's own day, so no flow holds a date, a weekday or a plan week
written for a design: ids (`open-<date>-<type>`) and words ("Found 56 runs since …", "London
Marathon, Sun … Apr") are matched by their shape (Maestro reads them as regular expressions).
`src/dates.test.ts` fails if a date or the old Saturday turns up in these files or in the
walkthrough docs. Flow 1 needs next week to have two sessions still to run (it always does) and flow 4 a day with any
session planned; everything else runs on any day.

Run against a development build, which shows the design's persona and sends to
a stand-in Garmin (`EXPO_PUBLIC_DAASH_WATCH=fail` makes the first send fail):

```bash
maestro test e2e/
```

| Flow | File |
|---|---|
| Plan session Swap → new week → confirm → on your watch | `1-swap-on-watch.yaml` |
| Life happened → new week → confirm | `2-life-happened.yaml` |
| Send fails → Resend | `3-send-fail-resend.yaml` (needs `EXPO_PUBLIC_DAASH_WATCH=fail`) |
| Remove from watch | `4-remove-from-watch.yaml` |
| Onboarding → first workout lands | `5-onboarding.yaml` (clears the app's data first) |
