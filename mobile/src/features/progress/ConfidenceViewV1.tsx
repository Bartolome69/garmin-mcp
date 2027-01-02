// The Goal confidence screen as it was, for an answer without a version: accounts the new one isn't on for yet
// (garmin_mcp/confidence_switch.py). ConfidenceView.tsx picks. Goes when it is on for everyone.
// Goal confidence, the same content as the web app's #/confidence: race and target, the score,
// Daash's estimate range, the factors, one next step, and how it is calculated. Words are the server's.
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Screen } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import type { ConfidenceAnswer } from './confidence';

function Dot({ tone }: { tone: 'good' | 'warn' | 'muted' }) {
  const { colors } = useTheme();
  const color = tone === 'good' ? colors.good : tone === 'warn' ? colors.over : colors.muted;
  return <View style={{ width: 8, height: 8, borderRadius: 4, marginTop: 6, backgroundColor: color }} />;
}

/** The score out of 100, so it isn't read as a percentage, and its word. */
function Score({ said, band }: { said: string; band: string }) {
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', columnGap: 10 }}>
      <Text testID="confidence-score" variant="t28" numeric>{said}<Text variant="t15" tone="text2">{' of 100'}</Text></Text>
      <Text variant="t15" weight="semibold">{band}</Text>
    </View>
  );
}

export function ConfidenceSummaryV1({ answer, onOpen }: { answer: ConfidenceAnswer; onOpen: () => void }) {
  return (
    <Card testID="goal-confidence">
      <Text variant="label">Goal confidence</Text>
      {answer.race ? (
        <Text variant="t15" tone="text2" numeric>
          {[answer.race.name, answer.race.distance, answer.race.target ? `Target ${answer.race.target}` : null].filter(Boolean).join(' · ')}
        </Text>
      ) : null}
      {answer.state === 'ok' && answer.score_said ? (
        <Score said={answer.score_said} band={answer.band_said} />
      ) : (
        <Text variant="t15" weight="semibold">{answer.band_said}</Text>
      )}
      {answer.estimate ? <Text variant="t15" numeric>{`Daash estimate ${answer.estimate.said} (${answer.estimate.range_said})`}</Text> : null}
      <Text variant="t12" tone="text2">{answer.honest}</Text>
      <TextLink testID="confidence-open" label="See goal confidence" onPress={onOpen} />
    </Card>
  );
}

export function ConfidenceViewV1({ answer, onSetTarget, onBuild }: { answer: ConfidenceAnswer; onSetTarget?: () => void; onBuild?: () => void }) {
  const race = answer.race;
  return (
    <Screen testID="confidence-screen">
      <Text variant="label">Goal confidence</Text>
      <Text variant="t28" accessibilityRole="header">{answer.headline}</Text>
      {race ? (
        <Text variant="t15" tone="text2" numeric>
          {[race.name, race.distance, race.date_said, race.target ? `Target ${race.target}` : null].filter(Boolean).join(' · ')}
        </Text>
      ) : null}
      <Card testID="confidence-result">
        {answer.state === 'ok' && answer.score_said ? (
          <Score said={answer.score_said} band={answer.band_said} />
        ) : (
          <Text variant="t20" weight="semibold">{answer.band_said}</Text>
        )}
        <Text variant="t12" tone="text2">{answer.honest}</Text>
      </Card>
      {answer.estimate ? (
        <Card testID="confidence-estimate">
          <Text variant="label">Daash estimate</Text>
          <Text variant="t28" numeric>{answer.estimate.said}</Text>
          <Text variant="t15" tone="text2" numeric>{`Likely range ${answer.estimate.range_said}`}</Text>
          {answer.garmin ? <Text variant="t12" tone="text2">{answer.garmin.line}</Text> : null}
        </Card>
      ) : answer.garmin ? (
        <Card><Text variant="t12" tone="text2">{answer.garmin.line}</Text></Card>
      ) : null}
      {answer.factors.length ? (
        <Card testID="confidence-factors">
          <Text variant="label">What this rests on</Text>
          {answer.factors.map((f) => (
            <View key={f.key} style={{ flexDirection: 'row', gap: 10 }}>
              <Dot tone={f.tone} />
              <View style={{ flex: 1, gap: 2 }}>
                <Text variant="t15" weight="semibold">{f.title}</Text>
                <Text variant="t12" tone="text2" numeric>{f.line}</Text>
              </View>
            </View>
          ))}
        </Card>
      ) : null}
      {/* Absent when the server sends the score and the finish time alone (Dec 31). */}
      {answer.next_step || answer.set_target || answer.build ? <Card testID="confidence-next">
        <Text variant="label">Next step</Text>
        {answer.next_step ? <Text variant="t15" weight="semibold">{answer.next_step}</Text> : null}
        {answer.set_target ? <Text variant="t12" tone="text2">{answer.set_target}</Text> : null}
        {answer.set_target && onSetTarget ? <TextLink label="Set a target" onPress={onSetTarget} /> : null}
        {answer.build && onBuild ? <Button label="Build a plan" kind="primary" onPress={onBuild} /> : null}
      </Card> : null}
      {answer.how ? <Card testID="confidence-how">
        <Text variant="label">How this is calculated</Text>
        <Text variant="t15" tone="text2">{answer.how}</Text>
      </Card> : null}
    </Screen>
  );
}
