// No plan yet, on Today and Plan (Dec 8): the two ways to one, side by side. "Create a plan" starts
// onboarding's plan steps here; the second opens a new chat in the assistant this person last used
// Daash from (the server's askPlan: Claude or ChatGPT, with the question already typed). Nothing
// reaches the watch without a confirm.
import { Linking, View } from 'react-native';

import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';

export type AskPlan = { assistant: string; url: string };

export function askPlanLabel(ask: AskPlan): string {
  return `Ask ${ask.assistant} to build one`;
}

export function NoPlanCard({ brand, ask = null, onCreate, onWeekByWeek, testID = 'no-plan' }: {
  brand: boolean; ask?: AskPlan | null; onCreate?: () => void; onWeekByWeek?: () => void; testID?: string;
}) {
  const lead = onCreate
    ? `Pick a race or a goal and Daash builds the weeks${ask ? `, or ask ${ask.assistant} to build it with you` : ''}.`
    : ask ? `Ask ${ask.assistant} to build a plan with you.` : 'Plan your sessions week by week.';
  return (
    <Card testID={testID} style={{ alignItems: 'center', paddingVertical: 32 }}>
      <Text variant="t20" accessibilityRole="header" style={{ textAlign: 'center' }}>No plan yet</Text>
      <Text variant="t15" tone="muted" style={{ textAlign: 'center' }}>
        {`${lead} Nothing goes to your watch until you confirm it.`}
      </Text>
      <View style={{ alignSelf: 'stretch', gap: 8, marginTop: 4 }}>
        {onCreate ? <Button label="Create a plan" kind="primary" brand={brand} onPress={onCreate} /> : null}
        {ask ? (
          <Button label={askPlanLabel(ask)} kind={onCreate ? 'secondary' : 'primary'} brand={brand}
            accessibilityHint={`Opens ${ask.assistant}`} onPress={() => { Linking.openURL(ask.url).catch(() => {}); }} />
        ) : null}
        {onWeekByWeek ? (
          <Button label="Or plan week by week" kind={onCreate || ask ? 'secondary' : 'primary'} brand={brand} onPress={onWeekByWeek} />
        ) : null}
      </View>
    </Card>
  );
}
