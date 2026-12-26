// Recent activities, on Today and Plan when there is no plan (the web app's Recent runs, which holds every sport too): the last few, newest first. A run the run
// screen can open is a button; one it can't is plain. Under them, why some runs can't be shown, when the server says so.
import { Pressable, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { TYPE_TOKEN } from '../../ui/session/types';
import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { unitText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import type { RecentRuns } from './model';

export function RecentRunsCard({ recent, onOpen }: { recent?: RecentRuns | null; onOpen?: (id: string) => void }) {
  const { colors, derived } = useTheme();
  useUnits();
  const runs = recent?.runs ?? [];
  if (!recent || (!runs.length && !recent.note)) return null;
  return (
    <View testID="recent-runs" style={{ gap: 8 }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap', columnGap: 12 }}>
        <Text variant="t20" accessibilityRole="header">Recent activities</Text>
        {recent.source ? <Text variant="t12" tone="muted">{`from ${recent.source}`}</Text> : null}
      </View>
      {runs.length ? (
        <Card style={{ padding: 0, gap: 0, overflow: 'hidden' }}>
          {runs.map((r, i) => {
            const opens = !!r.runId && !!onOpen;
            return (
              <Pressable key={r.runId ?? `${r.when}-${i}`} testID={`recent-${r.runId ?? i}`} disabled={!opens}
                accessible accessibilityRole={opens ? 'button' : undefined}
                accessibilityLabel={[r.title, r.when, r.line ? unitText(r.line) : null].filter(Boolean).join(', ')}
                onPress={opens ? () => onOpen!(r.runId!) : undefined}
                style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 64, paddingVertical: 12, paddingHorizontal: 16,
                  borderTopWidth: i ? 1 : 0, borderTopColor: colors.line, backgroundColor: pressed ? derived.pressed : 'transparent' })}>
                <Mark mark="check" tone={TYPE_TOKEN[r.type]} />
                <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
                  {r.when ? <Text variant="t12" tone="muted" numeric>{r.when}</Text> : null}
                  <Text variant="t15" weight="semibold" own>{r.title}</Text>
                  {r.line ? <Text variant="t12" tone="text2" numeric>{r.line}</Text> : null}
                </View>
                {opens ? <Icon name="chevronRight" size={16} tone="muted" /> : null}
              </Pressable>
            );
          })}
        </Card>
      ) : null}
      {recent.note ? <Card><Text variant="t15" tone="text2">{recent.note}</Text></Card> : null}
    </View>
  );
}
