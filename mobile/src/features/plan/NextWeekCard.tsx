// Plan · Week's "Next week" card (design N05): the week after this one at a glance. "Next week" and its
// planned km (the plan model's, left out when it does not know), the week's title and days in the app's
// words ("Week 6 of 25 · Base · 7 to 13 Dec": the same title Block says), one row a day (weekday, type
// dot and name, km or minutes) and "See next week". While that week's sessions are on their way, or
// cannot be had, the card says so in the Week's own words; never another week's sessions, never invented ones.
import { View } from 'react-native';

import { tones } from '../../theme/calm';
import { Card } from '../../ui/Card';
import { TYPE_TOKEN } from '../../ui/session/types';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import type { PlanWeek } from './model';
import { spoken } from './planModel';
import type { SlotView } from './weekStore';
import { fmtKm, nextWeekFigure } from './weekProgress';
import { distance, unitName } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';

export const NEXT_WEEK_STATE: Record<Exclude<SlotView['kind'], 'week'>, string> = {
  loading: 'Loading next week.',
  error: 'Couldn’t load next week.',
  offline: 'You’re offline. Next week isn’t saved on your phone yet.',
  unsupported: 'Next week isn’t available from this server yet.',
  outside: 'Nothing is planned next week.',
  not_read: 'Next week’s sessions aren’t available yet.',
};

export function NextWeekCard({ title, range, plannedKm, week, state, onSee }: {
  /** "Week 6 of 25 · Base". */
  title: string;
  /** "7 to 13 Dec". */
  range: string;
  plannedKm: number | null;
  /** The week's sessions, when held. */
  week: PlanWeek | null;
  /** What the slot says while the week is not held. */
  state: Exclude<SlotView['kind'], 'week'> | null;
  onSee: () => void;
}) {
  useUnits();
  const sub = [title, range].filter(Boolean).join(' · ');
  return (
    <Card testID="next-week">
      <View style={{ gap: 2 }}>
        <View style={{ flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', columnGap: 12, flexWrap: 'wrap' }}>
          <Text variant="t20" accessibilityRole="header">Next week</Text>
          {plannedKm != null ? (
            <Text testID="next-week-km" variant="t15" tone="text2" numeric>
              <Text variant="t15" weight="semibold" numeric>{fmtKm(distance(plannedKm))}</Text>{` ${unitName()} planned`}
            </Text>
          ) : null}
        </View>
        <Text testID="next-week-sub" variant="t12" tone="text2" numeric accessibilityLabel={spoken(sub)}>{sub}</Text>
      </View>
      {week ? (
        <View style={{ gap: 0 }}>
          {week.days.map((d) => {
            const s = d.sessions.find((x) => x.type !== 'rest') ?? null;
            const figure = s ? nextWeekFigure(s) : null;
            const dow = `${d.dow.charAt(0)}${d.dow.slice(1).toLowerCase()}`;
            const words = s ? [dow, s.title, figure].filter(Boolean).join(', ') : `${dow}, rest day`;
            return (
              <View key={d.date} testID={`next-${d.date}`} accessible accessibilityLabel={words}
                style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 36, paddingVertical: 4 }}>
                <Text variant="label" style={{ minWidth: 40 }} maxFontSizeMultiplier={1.5}>{d.dow}</Text>
                {s ? <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: tones[TYPE_TOKEN[s.type]] }} /> : <View style={{ width: 8 }} />}
                <Text variant="t15" tone={s ? 'text' : 'muted'} style={{ flex: 1, minWidth: 0 }}>{s ? s.title : 'Rest day'}</Text>
                {figure ? <Text variant="t15" tone="text2" numeric>{figure}</Text> : null}
              </View>
            );
          })}
        </View>
      ) : state ? (
        <Text testID="next-week-state" variant="t15" tone="text2">{NEXT_WEEK_STATE[state]}</Text>
      ) : null}
      <TextLink testID="next-week-see" label="See next week" onPress={onSee} />
    </Card>
  );
}
