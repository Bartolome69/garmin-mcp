// No plan yet (the board's "Empty plan"): what a plan is, and that nothing reaches
// the watch without a confirm. "Create a plan" starts onboarding's plan steps (goal,
// paces, reveal, week 1 to the watch); sessions can still be planned one by one.
import { ScrollView, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { useScreenInsets } from '../../ui/safeArea';
import { Text } from '../../ui/Text';

export function EmptyPlan({ brand, onCreate, onWeekByWeek }: { brand: boolean; onCreate?: () => void; onWeekByWeek: () => void }) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  return (
    <ScrollView testID="plan-empty" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ paddingHorizontal: layout.screenMargin, paddingTop: 16 + insets.top, paddingBottom: 16 + insets.bottom }}>
      <Card style={{ alignItems: 'center', paddingVertical: 32 }}>
        <Text variant="t20" accessibilityRole="header" style={{ textAlign: 'center' }}>No plan yet</Text>
        <Text variant="t15" tone="muted" style={{ textAlign: 'center' }}>
          Pick a race or a goal and Daash builds the weeks. Nothing goes to your watch until you confirm it.
        </Text>
        <View style={{ alignSelf: 'stretch', gap: 8, marginTop: 4 }}>
          {onCreate ? <Button label="Create a plan" kind="primary" brand={brand} onPress={onCreate} /> : null}
          <Button label="Or plan week by week" kind={onCreate ? 'secondary' : 'primary'} brand={brand} onPress={onWeekByWeek} />
        </View>
      </Card>
    </ScrollView>
  );
}
