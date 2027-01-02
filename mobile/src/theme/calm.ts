// Daash design system, app tokens (dark), 15 Dec 2026. Dark only for now: this is the one theme, and the one source of
// every colour, type size and spacing value in the app. Hand-written from the design system's "App dark" token sheet
// (the native restyle bundle's tokens.ts). The app keeps its older names where the system renamed a token:
//   bg = ground, line = hairline, text = ink, text2 = ink-2, accent = red, onAccent = on-brand, good = easy (status),
//   warn = amber, over = hard (status). The system's light palette is not drawn yet, so it is not here.
// scripts/check-tokens.js keeps the widgets' colours (widget-colors.json) equal to these.

export const colors = {
  bg: '#161614',         // ground: screen background, tab bar
  surface: '#222220',    // cards (with a 1 px line border), sheets, inputs
  sunken: '#2C2B28',     // tracks, table headers, the segmented control's track, the runner's chat bubble
  line: '#3A3936',       // hairline: 1 px card and row borders, dividers, chart gridlines
  button: '#4A4844',     // the secondary pill's border, the selected tab's pill, round icon buttons
  text: '#F4F3EE',       // ink: primary text, selected tab, active segment fill, the inverse pill's fill
  text2: '#E2E1DB',      // ink-2: supporting copy
  muted: '#A6A59F',      // labels, captions, units, unselected tabs, axis text

  accent: '#DD2C25',     // red: THE brand red, the one main action of a screen (the red pill), the splash wordmark
  onAccent: '#FFFFFF',   // on-brand: the words on the red pill
  redText: '#FF6A61',    // red as words or a thin line: today's date, TODAY, today's outline, a chart's "now" marks
  redSoft: '#2E2422',    // today's session card fill (the only big red surface)
  redSoftLine: '#6B3530',

  good: '#8CC08F',       // easy: on plan, done (always with a check)
  goodTint: '#22352A',   // a done set's row in a strength workout: always with the check
  warn: '#E8C35F',       // amber: short or missed (always with an arrow or !)
  over: '#E8A15F',       // hard: over plan (always with an arrow)
  danger: '#FF6B66',     // destructive text only
  dangerFill: '#D93A35', // destructive button fill only
  onDanger: '#FFFFFF',

  // These four are the web app's too: design/shared-colors.json has the values, scripts/build_tokens.py --write puts them here.
  statusOnTrack: '#8CC08F',  // readiness, always beside its word: on track
  statusBuilding: '#FFC21A', // building
  statusBehind: '#E8A15F',   // behind
  pro: '#DCC29A',            // Daash Pro alone: its badge, chip, locks, labels and card outline (features/pro)
} as const;

export type ColorName = keyof typeof colors;

/** Session-type colours. Always paired with a word, never colour alone. */
export const sessionType = {
  easy: '#8CC08F',       // Easy; also warm-ups and cool-downs in a workout bar
  quality: '#E8A15F',    // Quality: every hard session (Threshold, Intervals, Marathon pace); the design system's "hard"
  race: '#FF6A61',       // Race: red-text, always with the flag icon and the word Race
  long: '#74A3DB',       // Long run
  strength: '#B39DDB',   // Strength
} as const;

export type SessionTypeName = keyof typeof sessionType;

/**
 * A race's own segment in a workout bar and its step's mark: the race colour (red-text), so the race stands out from
 * the green warm-up and cool-down.
 */
export const raceSegment = sessionType.race;

/**
 * Workout bar segments that are not a session type: strides (pink, only inside an easy run's bar, the tag stays Easy)
 * and the recovery jogs between reps (rec grey, also rest days), so the reps stand apart.
 */
export const segment = {
  strides: '#E07AA8',
  rec: '#4A4844',
} as const;

/** Today: the 1.5 px outline round today's rows, its date and the word TODAY (red-text). */
export const todayMark = colors.redText;

/** Every colour a Text or Icon tone can name: the colours and the session types (names never collide). */
export const tones = { ...colors, ...sessionType } as const;
export type ToneName = keyof typeof tones;

/**
 * The type scale, in Geist (typography.ts picks the face for the weight). Tabular numerals on every pace, time,
 * distance and heart rate. t34 is a screen's title; the kicker (typography.ts) is 12 Geist Mono caps.
 */
export const type = {
  t34: { fontSize: 34, lineHeight: 36, fontWeight: '700', letterSpacing: -1.19 }, // screen title
  t28: { fontSize: 28, lineHeight: 32, fontWeight: '700', letterSpacing: -0.56 }, // hero number, a session's title
  t20: { fontSize: 20, lineHeight: 26, fontWeight: '600', letterSpacing: -0.2 },  // card headline sentence, key numbers
  t15: { fontSize: 15, lineHeight: 21, fontWeight: '400' },                        // body, rows, buttons (600)
  t12: { fontSize: 12, lineHeight: 16, fontWeight: '500', letterSpacing: 0.24 },  // labels, captions, axis
} as const;

export const space = { s1: 4, s2: 8, s3: 12, s4: 16, s5: 24, s6: 32 } as const;

export const layout = {
  screenMargin: 16,      // page sides
  cardGap: 16,
  sectionGap: 20,        // between sections
  cardPadding: 14,
  cardRadius: 12,
  cardBorder: 1,         // the hairline round every card
  controlRadius: 999,    // buttons are pills
  nestedRadius: 10,      // inputs, nested boxes
  pillRadius: 999,       // segmented controls, chips, round buttons
  minTouch: 44,
  buttonHeight: 44,      // the one pill
  buttonHeightTall: 48,
} as const;
