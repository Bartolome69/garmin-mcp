// This week (design brief): seven columns of day letter, date, marker and type word. Done is a 22 pt
// disc with a check in the type colour; the next session is a 2 pt ring in the text colour; a planned day
// is a 12 pt dot in its type colour; rest is a muted dash. Each day has its word under the marker in the
// type colour ("Qual." is the strip's short form; a screen reader hears the full word), so colour is never
// alone. Today's date is underlined 2 pt in the accent (never red) and is said as ", today". Rest days
// count: no "Missed!". Every day is a whole column, at least 44 wide: a done day opens its run (with no
// recorded run, that day's session), a planned day (today or later) opens its session, as the Plan tab
// does; a rest day, and a planned day that has passed, is plain, with no pressed state.
import { Platform, Pressable, useWindowDimensions, View } from 'react-native';

import { longDate } from '../../domain/format';
import { tones } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { TYPE_TOKEN } from '../../ui/session/types';
import { Text } from '../../ui/Text';
import type { WeekDay } from './model';
import { fmtKm } from '../plan/weekProgress';
import { distance, unitName } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';

// The words a screen reader says for each type (the strip shows short ones).
const SPOKEN: Partial<Record<WeekDay['type'], string>> = {
  easy: 'Easy', recovery: 'Recovery', tempo: 'Tempo', intervals: 'Intervals', long: 'Long run', race: 'Race', strength: 'Strength', rest: 'Rest',
};
// The strip's own short words: seven columns fit a 360 pt phone.
const STRIP_WORDS: Partial<Record<WeekDay['type'], string>> = {
  easy: 'Easy', recovery: 'Easy', tempo: 'Qual.', intervals: 'Qual.', long: 'Long', race: 'Race', strength: 'Str.', rest: 'Rest',
};

// A day is as wide as its widest word, and never under 44: on a phone the strip goes from seven in a row to
// four and three when the text is large enough that a word wouldn't fit a seventh of the width; the
// web build has no text size to read, so there the days wrap by what their words need.
export const DAY_MIN = 44;
const WEB_MIN = { minWidth: `max(${DAY_MIN}px, min-content)` } as unknown as { minWidth: number };
const LARGE = 1.3;
// The card pads 16 a side: the strip takes 10 of that back, so seven 44-wide days fit a 360 px phone.
const BLEED = 10;

export const DONE_DISC = 22;
export const PLANNED_DOT = 12;

/** The day the next session is on: the first planned (not done, not rest) day from today on. */
export function nextDay(days: WeekDay[], today: string): string | null {
  return days.find((d) => d.status === 'planned' && d.date >= today)?.date ?? null;
}

/** What a day draws, by its status. */
export function markerOf(d: WeekDay, next: string | null): 'done' | 'next' | 'planned' | 'rest' {
  if (d.status === 'rest' || d.status === 'rest_done') return 'rest';
  if (d.status === 'done') return 'done';
  return d.date === next ? 'next' : 'planned';
}

function Marker({ marker, colour }: { marker: ReturnType<typeof markerOf>; colour: string }) {
  const { colors } = useTheme();
  return (
    <View testID={`marker-${marker}`} style={{ width: DONE_DISC, height: DONE_DISC, alignItems: 'center', justifyContent: 'center' }}>
      {marker === 'done' ? (
        <View style={{ width: DONE_DISC, height: DONE_DISC, borderRadius: DONE_DISC / 2, alignItems: 'center', justifyContent: 'center', backgroundColor: colour }}>
          <Icon name="check" size={13} tone="bg" />
        </View>
      ) : marker === 'next' ? (
        <View style={{ width: DONE_DISC, height: DONE_DISC, borderRadius: DONE_DISC / 2, borderWidth: 2, borderColor: colors.text }} />
      ) : marker === 'planned' ? (
        <View style={{ width: PLANNED_DOT, height: PLANNED_DOT, borderRadius: PLANNED_DOT / 2, backgroundColor: colour }} />
      ) : (
        <View style={{ width: 14, height: 3, borderRadius: 2, backgroundColor: colors.muted }} />
      )}
    </View>
  );
}

function Day({ d, today, next, onRun, onPlanned, perRow }: {
  d: WeekDay; today: string; next: string | null; onRun?: (id: string) => void; onPlanned?: (date: string) => void; perRow: number;
}) {
  const { colors, derived } = useTheme();
  const token = TYPE_TOKEN[d.type];
  const marker = markerOf(d, next);
  const rest = marker === 'rest';
  const done = d.status === 'done' || d.status === 'rest_done';
  const state = rest ? 'rest day' : done ? 'done' : 'planned';
  // A done day opens its run; with no recorded run (the server has none to point to) it opens that day's session
  // instead, so no done day is a dead end. A planned day from today on opens its session (what the Plan tab opens).
  // A rest day and a planned day that has passed have nothing to open: plain, no pressed state.
  const run = done && !rest && d.runId && onRun ? d.runId : null;
  const planned = !rest && !run && (done ? true : d.date >= today) && onPlanned ? d.date : null;
  const press = run ? () => onRun!(run) : planned ? () => onPlanned!(planned) : null;
  // "Tuesday 1 December, Tempo, done"; "Thursday 3 December, rest day"; today adds ", today".
  const label = `${longDate(d.date)}, ${rest ? 'rest day' : `${SPOKEN[d.type] ?? d.label}, ${state}`}${d.today ? ', today' : ''}`;
  const look = (pressed: boolean) => ({
    flexGrow: 1, flexBasis: perRow === 7 ? DAY_MIN : '24%', ...(Platform.OS === 'web' ? WEB_MIN : null), minHeight: MIN_TOUCH,
    alignItems: 'center' as const, gap: 6, paddingVertical: 2, borderRadius: 10,
    backgroundColor: pressed ? derived.band : 'transparent',
  });
  const inside = (
    <>
      <Text variant="t12" tone="muted" maxFontSizeMultiplier={1.5}>{d.letter}</Text>
      {/* Today: the date underlined 2 pt in the accent (design brief), never red and never a fill. */}
      <View testID={d.today ? 'today-date' : undefined}
        style={d.today ? { borderBottomWidth: 2, borderBottomColor: colors.accent, paddingBottom: 0 } : { paddingBottom: 2 }}>
        <Text variant="t15" tone="text" numeric maxFontSizeMultiplier={1.5}
          style={{ fontWeight: '600', textAlign: 'center' }}>{String(d.day)}</Text>
      </View>
      <Marker marker={marker} colour={tones[token]} />
      <Text variant="t12" tone={rest ? 'muted' : token} maxFontSizeMultiplier={1.5} style={{ textAlign: 'center', fontWeight: '600' }}>
        {STRIP_WORDS[d.type] ?? d.label}
      </Text>
    </>
  );
  if (!press) {
    return <View accessible accessibilityRole="summary" accessibilityLabel={label} testID={`day-${d.date}`} style={look(false)}>{inside}</View>;
  }
  return (
    <Pressable accessible accessibilityRole="button" accessibilityLabel={label} accessibilityHint={run ? 'Opens the run' : 'Opens the session'}
      testID={`day-${d.date}`} onPress={press} style={({ pressed }) => look(pressed)}>
      {inside}
    </Pressable>
  );
}

/** The seven days on their own (the strip inside whatever card holds it). */
export function WeekDays({ days, today, onRun, onPlanned }: {
  days: WeekDay[]; today: string; onRun?: (id: string) => void; onPlanned?: (date: string) => void;
}) {
  const { fontScale } = useWindowDimensions();
  const perRow = fontScale >= LARGE ? 4 : 7;
  const next = nextDay(days, today);
  return (
    <View testID="week-days" style={{ flexDirection: 'row', flexWrap: 'wrap', rowGap: 8, marginHorizontal: -BLEED }}>
      {days.map((d) => <Day key={d.date} d={d} today={today} next={next} onRun={onRun} onPlanned={onPlanned} perRow={perRow} />)}
    </View>
  );
}

/**
 * This week (design brief, N01): "This week" (20) and "19 of 60 km" over a card holding the seven days and,
 * when the server sends it, one line about the week's shape.
 */
export function WeekStrip({ week, today, onRun, onPlanned }: {
  week: { doneKm: number; plannedKm: number; activeWeeks: number; days: WeekDay[]; summary?: string | null };
  /** The device's date (ISO): a planned day before it has nothing to open. */
  today: string;
  onRun?: (id: string) => void;
  onPlanned?: (date: string) => void;
}) {
  useUnits();
  return (
    <View testID="week" style={{ gap: 8 }}>
      {/* The title keeps its own width and the figures take what is left, wrapping below it when they don't fit. A
          baseline-aligned wrapping row with nothing holding the title's width is what let it shrink to "This". */}
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', columnGap: 12, flexWrap: 'wrap' }}>
        <Text variant="t20" accessibilityRole="header" testID="week-heading" style={{ flexShrink: 0 }}>This week</Text>
        <Text variant="t15" tone="text2" numeric testID="week-km" style={{ flexShrink: 1 }}>
          <Text variant="t15" weight="semibold" numeric>{fmtKm(distance(week.doneKm))}</Text>
          {` of ${fmtKm(distance(week.plannedKm))} ${unitName()}`}
        </Text>
      </View>
      <Card testID="week-card">
        <WeekDays days={week.days} today={today} onRun={onRun} onPlanned={onPlanned} />
        {week.summary ? <Text variant="t15" testID="today-week-summary">{week.summary}</Text> : null}
      </Card>
    </View>
  );
}
