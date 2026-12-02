// This week (build prompt, section 5.1): seven days, each a type-coloured square
// (filled with a tick when done, outlined when planned, dashed for rest) and a
// word. Today's date sits on a sunken tile with a neutral ring (the text colour, never
// red: red is for destructive actions only), and is said as ", today". Rest days count:
// no "Missed!". Every day is a whole column, at least 44 wide: a done day opens its run (with no recorded run,
// that day's session), a planned day (today or later) opens its session, as the Plan tab does; a rest day, and
// a planned day that has passed, is plain, with no pressed state.
import { Platform, Pressable, useWindowDimensions, View } from 'react-native';

import { longDate } from '../../domain/format';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { TYPE_TOKEN } from '../../ui/session/types';
import { Text } from '../../ui/Text';
import type { WeekDay } from './model';
import { tones } from '../../theme/calm';

// The strip's short words ("Int", "Str") said in full.
const SPOKEN: Partial<Record<WeekDay['type'], string>> = {
  easy: 'Easy', recovery: 'Recovery', tempo: 'Tempo', intervals: 'Intervals', long: 'Long run', race: 'Race', strength: 'Strength', rest: 'Rest',
};

// A day is as wide as its widest word, and never under 44: on a phone the strip goes from seven in a row to
// four and three when the text is large enough that a word like "Tempo" wouldn't fit a seventh of the width; the
// web build has no text size to read, so there the days wrap by what their words need.
export const DAY_MIN = 44;
const WEB_MIN = { minWidth: `max(${DAY_MIN}px, min-content)` } as unknown as { minWidth: number };
const LARGE = 1.3;
// The card pads 14 a side: the strip takes 10 of that back, so seven 44-wide days fit a 360 px phone (298 inside the card).
const BLEED = 10;

function Day({ d, today, onRun, onPlanned, perRow }: {
  d: WeekDay; today: string; onRun?: (id: string) => void; onPlanned?: (date: string) => void; perRow: number;
}) {
  const { colors, derived } = useTheme();
  const colour = tones[TYPE_TOKEN[d.type]];
  const rest = d.status === 'rest' || d.status === 'rest_done';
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
    alignItems: 'center' as const, gap: 5, paddingVertical: 6, borderRadius: 10,
    // Pressed: the sunken tile (today's own tile is already sunken, so it goes to the button grey).
    backgroundColor: pressed ? (d.today ? colors.line : derived.band) : d.today ? derived.band : 'transparent',
  });
  const inside = (
    <>
      <Text variant="t12" tone="muted" maxFontSizeMultiplier={1.5}>{d.letter}</Text>
      <View style={{ minWidth: 26, paddingHorizontal: 2, borderRadius: 13, borderWidth: 1.5, borderColor: d.today ? colors.text : 'transparent' }}
        testID={d.today ? 'today-ring' : undefined}>
        <Text variant="t15" tone="text" numeric maxFontSizeMultiplier={1.5}
          style={{ fontWeight: d.today ? '700' : '600', textAlign: 'center' }}>{String(d.day)}</Text>
      </View>
      <View style={{ width: 24, height: 24, borderRadius: 7, alignItems: 'center', justifyContent: 'center',
        backgroundColor: done && !rest ? colour : 'transparent',
        borderWidth: done && !rest ? 0 : rest ? 1.5 : 2, borderStyle: rest ? 'dashed' : 'solid', borderColor: colour }}>
        {done ? <Icon name="check" tone={rest ? 'muted' : 'bg'} /> : null}
      </View>
      <Text variant="t12" tone="muted" maxFontSizeMultiplier={1.5} style={{ textAlign: 'center' }}>{d.label}</Text>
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

export function WeekStrip({ week, today, onRun, onPlanned }: {
  week: { doneKm: number; plannedKm: number; activeWeeks: number; days: WeekDay[] };
  /** The device's date (ISO): a planned day before it has nothing to open. */
  today: string;
  onRun?: (id: string) => void;
  onPlanned?: (date: string) => void;
}) {
  const { fontScale } = useWindowDimensions();
  const perRow = fontScale >= LARGE ? 4 : 7;
  return (
    <Card testID="week" style={{ paddingVertical: 12 }}>
      {/* The title keeps its own width and the figures take what is left, wrapping below it when they don't fit. A
          baseline-aligned wrapping row with nothing holding the title's width is what let it shrink to "This". */}
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', columnGap: 8, flexWrap: 'wrap' }}>
        <Text variant="t15" weight="semibold" testID="week-heading" style={{ flexShrink: 0 }}>This week</Text>
        <Text variant="t12" tone="muted" numeric testID="week-km" style={{ flexShrink: 1 }}>
          <Text variant="t12" numeric style={{ fontWeight: '700' }}>{String(week.doneKm)}</Text>
          {` of ${week.plannedKm} km · ${week.activeWeeks} active weeks`}
        </Text>
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -BLEED }}>
        {week.days.map((d) => <Day key={d.date} d={d} today={today} onRun={onRun} onPlanned={onPlanned} perRow={perRow} />)}
      </View>
    </Card>
  );
}
