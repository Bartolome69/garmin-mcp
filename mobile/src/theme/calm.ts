// Daash calm design tokens. Dark only: this is the one theme, and the one source of every
// colour, type size and spacing value in the app. Hand-written from the design brief's
// token sheet (the PWA keeps its own tokens in garmin_mcp/app/app.css; nothing here is generated).
// scripts/check-tokens.js keeps the widgets' colours (widget-colors.json) equal to these.

export const colors = {
  bg: '#161614',         // screen background, tab bar
  surface: '#222220',    // the one card style, sheets, inputs
  line: '#3A3936',       // dividers, borders, chart gridlines, track backgrounds
  text: '#F4F3EE',       // primary text, selected tab, active segment fill
  text2: '#C4C2BB',      // secondary text
  muted: '#9A9892',      // labels, captions, unselected tabs, axis text

  accent: '#FF8A3D',     // primary actions only (+ "now" dot on charts, "this week so far" bar)
  onAccent: '#161614',

  good: '#8CC08F',       // done / on target / improving (always with a check)
  warn: '#E8C35F',       // slightly off (always with an arrow or !)
  danger: '#FF6B66',     // destructive text only
  dangerFill: '#D93A35', // destructive button fill only
  onDanger: '#FFFFFF',
} as const;

export type ColorName = keyof typeof colors;

/** Session-type colours. Always paired with a word, never colour alone. */
export const sessionType = {
  easy: '#8CC08F',       // Easy
  quality: '#F2A35E',    // Quality, Threshold, Intervals, Marathon pace (a shade off the accent)
  race: '#F4F3EE',       // Race, with the flag icon
  long: '#7FA8E0',       // Long run
  strength: '#B6A1E0',   // Strength
} as const;

export type SessionTypeName = keyof typeof sessionType;

/**
 * A race's own segment in a workout bar and its step's mark: red (the owner, 4 Dec 2026), so the race stands out from
 * the green warm-up and cool-down. Bars and marks only, never words: the Race tag and the goal flag stay white.
 */
export const raceSegment = colors.danger;

/**
 * Today on the Plan week: the outline round today's rows, its date and the word TODAY, in the PWA's red (its --red-text;
 * the owner, 10 Dec 2026). Its own value, not colors.danger, so the red-is-destructive checks still catch the danger
 * token anywhere else; the source lint (scripts/check-colours.js) keeps this name to the week's row.
 */
export const todayMark = '#FF6A61';

/** Every colour a Text or Icon tone can name: the colours and the session types (names never collide). */
export const tones = { ...colors, ...sessionType } as const;
export type ToneName = keyof typeof tones;

/** Four sizes only. Tabular numerals on every pace, time, distance and heart rate (typography.ts). */
export const type = {
  t28: { fontSize: 28, lineHeight: 32, fontWeight: '700', letterSpacing: -0.56 }, // screen title, hero number
  t20: { fontSize: 20, lineHeight: 26, fontWeight: '600', letterSpacing: -0.2 },  // card headline sentence, key numbers
  t15: { fontSize: 15, lineHeight: 22, fontWeight: '400' },                        // body, rows, buttons (600)
  t12: { fontSize: 12, lineHeight: 16, fontWeight: '500', letterSpacing: 0.24 },  // labels, captions, axis
} as const;

export const space = { s1: 4, s2: 8, s3: 12, s4: 16, s5: 24, s6: 32 } as const;

export const layout = {
  screenMargin: 20,
  cardGap: 16,
  cardPadding: 16,
  cardRadius: 16,
  controlRadius: 12,     // buttons, inputs, nested boxes
  pillRadius: 999,       // segmented controls, chips, round buttons
  minTouch: 44,
  buttonHeight: 48,
} as const;
