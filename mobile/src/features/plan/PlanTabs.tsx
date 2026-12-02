// Week / Block / Trends: the design's segmented control (ui/Segmented), the same on iOS and Android: a pill
// track in surface, the selected view filled with the text colour. Trends leaves with the Progress tab.
import { View } from 'react-native';

import { layout } from '../../theme/calm';
import { Segmented } from '../../ui/Segmented';

export const PLAN_TABS = ['Week', 'Block', 'Trends'] as const;
export type PlanTab = (typeof PLAN_TABS)[number];

const OPTIONS = PLAN_TABS.map((t) => ({ key: t, label: t, testID: `plan-tab-${t}` }));

export function PlanTabs({ value, onChange }: { value: PlanTab; onChange: (t: PlanTab) => void }) {
  return (
    <View style={{ paddingHorizontal: layout.screenMargin, paddingTop: 16 }}>
      <Segmented testID="plan-tabs" options={OPTIONS} value={value} onChange={onChange} />
    </View>
  );
}
