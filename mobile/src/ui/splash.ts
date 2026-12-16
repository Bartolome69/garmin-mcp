// How long the launch splash stays up. The app is ready to draw as soon as its local database
// opens, which on a recent phone is a few hundred milliseconds after the tap: the splash then only
// flashes and reads as not there at all. So a cold start keeps it up for at least SPLASH_MIN_MS
// from when the JS bundle started, and then until the app is current and Today is filled in
// (data/launchUpdate.ts, data/launch.ts), but never past SPLASH_MAX_MS: a slow or missing
// connection shows the phone's last copy instead of holding the splash. The 2 s cap is the owner's
// call (16 Dec 2026): the first sync check gets 2 s, then the splash fades into Today.
export const SPLASH_MIN_MS = 1000;
export const SPLASH_MAX_MS = 2000;
export const SPLASH_FADE_MS = 200;

// What's left of the minimum, in milliseconds, at `now` for a launch that started at `startedAt`.
export function splashWait(startedAt: number, now: number, min = SPLASH_MIN_MS): number {
  return Math.max(0, min - Math.max(0, now - startedAt));
}
