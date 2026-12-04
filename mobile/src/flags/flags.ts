// Feature flags and config (build prompt, section 10). Server-driven per person,
// so a change takes effect without an app update; cached on the device so the app
// opens with the last answer, offline included. Pure: no React, no network here.

export type ReadinessConfig = {
  /** Sleep counts as low when last night is this many hours under the 28-day median. */
  sleepShortHours: number;
  sleepMedianNights: number;
  /** HRV counts as low below this percentile of the 60-day personal range. */
  hrvRangeNights: number;
  hrvLowPercentile: number;
  hrvHighPercentile: number;
  /** 7-day / 28-day load ratio: in range between these. */
  loadRatioLow: number;
  loadRatioHigh: number;
};

export type MergeConfig = { startWithinSeconds: number; distanceWithinPct: number };

export type Flags = {
  coach_enabled: boolean;
  /** The session screen's Easier / Harder row (the server-driven re-step of a session's paces). Off: it is out of the UI and one line turns it back on. */
  session_adjust: boolean;
  providers: Record<string, boolean>;
  readiness: ReadinessConfig;
  merge: MergeConfig;
};

// coach_enabled is off only until the server answers (signed out, or the first launch offline): see parseFlags.
// TODO(sports-science): readiness thresholds are the build prompt's placeholders
// (section 6), pending sign-off. They live here and on the server, never in code paths.
export const DEFAULT_FLAGS: Flags = {
  coach_enabled: false,
  session_adjust: false,
  providers: { garmin: true },
  readiness: {
    sleepShortHours: 1,
    sleepMedianNights: 28,
    hrvRangeNights: 60,
    hrvLowPercentile: 10,
    hrvHighPercentile: 90,
    loadRatioLow: 0.8,
    loadRatioHigh: 1.3,
  },
  merge: { startWithinSeconds: 60, distanceWithinPct: 2 },
};

const num = (v: unknown, fallback: number) => (typeof v === 'number' && Number.isFinite(v) ? v : fallback);

/**
 * The server's answer, read leniently: unknown keys are ignored, missing or malformed ones keep
 * the default.
 *
 * The Coach is on for every signed-in person (4 Dec 2026): any answer from /app/api/features means
 * someone is signed in, so it turns the Coach on, whatever else it says. Only an explicit
 * `coach_enabled: false` (a server-side off switch, which no server sends today) turns it off. The
 * runner's own switch in You still hides it (FlagsProvider). Before this the Coach followed the
 * pilot's answer, and an allowlisted person's answer, {"chat": true, "coach": {"text": ...}}, read
 * as off: `coach` (an object, the top bar's question) was taken ahead of `chat` and is not a boolean.
 */
export function parseFlags(raw: unknown, base: Flags = DEFAULT_FLAGS): Flags {
  if (!raw || typeof raw !== 'object') return base;
  const r = raw as Record<string, unknown>;
  const readiness = (r.readiness && typeof r.readiness === 'object' ? r.readiness : {}) as Record<string, unknown>;
  const merge = (r.merge && typeof r.merge === 'object' ? r.merge : {}) as Record<string, unknown>;
  const providers = r.providers && typeof r.providers === 'object'
    ? Object.fromEntries(Object.entries(r.providers as Record<string, unknown>).map(([k, v]) => [k, v === true]))
    : base.providers;
  return {
    coach_enabled: r.coach_enabled !== false,
    session_adjust: r.session_adjust === true,
    providers,
    readiness: Object.fromEntries(Object.entries(base.readiness).map(([k, v]) => [k, num(readiness[k], v)])) as ReadinessConfig,
    merge: { startWithinSeconds: num(merge.startWithinSeconds, base.merge.startWithinSeconds),
             distanceWithinPct: num(merge.distanceWithinPct, base.merge.distanceWithinPct) },
  };
}

export type TabName = 'today' | 'plan' | 'progress' | 'coach' | 'you';

/**
 * Today · Plan · Progress · (Coach) · You: five tabs, four with the Coach off (signed out, or the
 * runner switched it off in You).
 */
export function tabsFor(flags: Pick<Flags, 'coach_enabled'>): TabName[] {
  return flags.coach_enabled ? ['today', 'plan', 'progress', 'coach', 'you'] : ['today', 'plan', 'progress', 'you'];
}
