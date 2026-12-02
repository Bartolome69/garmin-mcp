// Progress: a shell for now. It holds the tab's place (title, one honest line); the race estimate,
// snapshot, fitness and weekly volume sections build on it. No number here is invented.
import { Card } from '../../ui/Card';
import { Screen } from '../../ui/Screen';
import { Text } from '../../ui/Text';

export function ProgressView() {
  return (
    <Screen testID="progress-screen">
      <Text variant="t28" accessibilityRole="header">Progress</Text>
      <Card testID="progress-empty">
        <Text variant="t15" tone="text2">Progress appears after your first synced runs.</Text>
      </Card>
    </Screen>
  );
}
