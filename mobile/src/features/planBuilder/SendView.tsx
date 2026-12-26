// After "Put it on my Garmin": how far it has got, that it's done, or that it wasn't taken (the web app's
// buildSendView). The server does the sending, so leaving this screen doesn't stop it.
import { View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { READABLE } from '../../ui/Screen';
import { useScreenInsets } from '../../ui/safeArea';
import { Text } from '../../ui/Text';
import { onGarmin, sourceName } from '../source';
import { landing, timeLeft, type SendClock, type SendJob } from './model';
import { Caution } from './parts';
import { calendarName } from './steps';

export function SendView({ job, clock, today, now, busy, problem, onLeave, onDone, onBack, onRetry }: {
  job: SendJob; clock: SendClock; today: string; now: number; busy: boolean; problem: string | null;
  onLeave: () => void; onDone: () => void; onBack: () => void; onRetry: () => void;
}) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  const sent = job.sent ?? 0, total = job.total ?? 0;
  const body = () => {
    if (job.state === 'done') {
      return (
        <View testID="build-done" style={{ gap: 12 }}>
          <View style={{ width: 52, height: 52, borderRadius: 26, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.good }}><Icon name="check" size={26} tone="bg" /></View>
          <Text variant="t28" accessibilityRole="header" maxFontSizeMultiplier={1.5}>{onGarmin() ? 'On your watch at its next sync' : `On ${calendarName()}`}</Text>
          <Text variant="t15" tone="text2">
            {`${total} sessions over ${job.weeks} weeks. ${job.first ?? ''}${job.replaced_later ? ' Your current plan carries on until then.' : job.replaced ? ' This week’s sessions stay as they were.' : ''}`}
          </Text>
        </View>
      );
    }
    if (job.state === 'error') {
      return (
        <View testID="build-error" style={{ gap: 12 }}>
          <Text variant="t28" accessibilityRole="header" maxFontSizeMultiplier={1.5}>{`${sourceName()} didn’t take the plan`}</Text>
          <Text variant="t15" tone="text2">{sent ? 'Your answers are saved.' : `Nothing new went on ${calendarName()}, and your answers are saved.`}{job.replaced ? ' Some of your current plan’s sessions may already have come off.' : ''}</Text>
          <Caution>{job.said === 'ANOTHER PLAN IS ON THOSE WEEKS' ? 'Another plan is already on those weeks, so nothing was sent. Change or remove that plan on Plan first.'
            : sent ? `${sourceName()} was busy and turned it away after ${sent} of ${total} sessions. Trying again sends the rest.`
              : `${sourceName()} turned it away before any sessions went on. Try again in a moment.`}</Caution>
          {job.said ? <Text variant="label">{job.said}</Text> : null}
          {problem ? <Text variant="t15" tone="warn" accessibilityLiveRegion="polite">{problem}</Text> : null}
        </View>
      );
    }
    return (
      <View testID="build-sending" style={{ gap: 12 }}>
        <Text variant="label">{`Sending to ${sourceName()}`}</Text>
        <Text variant="t28" accessibilityRole="header" maxFontSizeMultiplier={1.5}>{onGarmin() ? 'Putting it on your Garmin' : `Putting it on ${calendarName()}`}</Text>
        <View accessible accessibilityRole="progressbar" accessibilityLabel={`${sent} of ${total} sessions`} accessibilityValue={{ min: 0, max: total, now: sent }}
          style={{ height: 6, borderRadius: 3, backgroundColor: colors.sunken, overflow: 'hidden' }}>
          <View style={{ height: 6, borderRadius: 3, width: `${Math.round((sent / Math.max(1, total)) * 100)}%`, backgroundColor: colors.text }} />
        </View>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', columnGap: 12 }}>
          <Text variant="t12" tone="muted" numeric>{`${sent} of ${total} sessions`}</Text>
          <Text variant="t12" tone="muted">{timeLeft(job, clock, now)}</Text>
        </View>
        <Text variant="t15" tone="muted">You can leave this screen. It carries on, and Plan shows it when it’s done.</Text>
      </View>
    );
  };
  return (
    <View style={{ flex: 1, backgroundColor: colors.bg }}>
      <View style={{ ...READABLE, flex: 1, justifyContent: 'center', paddingHorizontal: layout.screenMargin }}>{body()}</View>
      <View style={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: 12, paddingBottom: Math.max(28, insets.bottom + 12), gap: 8 }}>
        {job.state === 'done' ? <Button label={landing(job, today).to === 'today' ? 'See your first run' : 'See the first week'} kind="inverse" onPress={onDone} />
          : job.state === 'error' ? (
            <>
              <Button label={busy ? 'Trying again…' : 'Try again'} kind="inverse" disabled={busy} onPress={onRetry} />
              <Button label="Back to preview" onPress={onBack} />
            </>
          ) : <Button label="Leave it running" onPress={onLeave} />}
      </View>
    </View>
  );
}
