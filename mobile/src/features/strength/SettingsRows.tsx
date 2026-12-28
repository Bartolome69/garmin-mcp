// You > Training > Strength workouts (design WS11). The rest and the step open in place into a few choices; the alert and
// the screen are switches. Turning the alert on asks to send notifications: with the app closed, that is what tells them.
import { useState, type ReactNode } from 'react';
import { Pressable, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Icon } from '../../ui/Icon';
import { ListGroup, SectionTitle, SwitchRow } from '../../ui/List';
import { Text } from '../../ui/Text';
import { askNotifications } from '../onboarding/notify';
import { Pill } from '../planBuilder/parts';
import { RESTS } from './Menus';
import { restWords } from './model';
import { useStrength } from './StrengthProvider';
import { WEIGHT_STEPS } from './weight';

function Opens({ title, sub, value, children, testID }: { title: string; sub: string; value: string; children: ReactNode; testID: string }) {
  const { derived } = useTheme();
  const [open, setOpen] = useState(false);
  return (
    <View>
      <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={`${title}, ${value}. ${sub}`} accessibilityState={{ expanded: open }} onPress={() => setOpen(!open)}
        style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 56, paddingVertical: 10, paddingHorizontal: 16, backgroundColor: pressed ? derived.pressed : 'transparent' })}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text variant="t15">{title}</Text>
          <Text variant="t12" tone="muted">{sub}</Text>
        </View>
        <Text variant="t15" own numeric tone="text2">{value}</Text>
        <Icon name={open ? 'chevronUp' : 'chevronDown'} size={16} tone="muted" />
      </Pressable>
      {open ? <View accessibilityRole="radiogroup" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8, paddingHorizontal: 16, paddingBottom: 10 }}>{children}</View> : null}
    </View>
  );
}

export function StrengthSettingsRows() {
  const { settings: s, unit, setSettings } = useStrength();
  return (
    <View testID="strength-settings" style={{ gap: 8 }}>
      <SectionTitle>Strength workouts</SectionTitle>
      <ListGroup>
        <Opens testID="strength-rest" title="Default rest" sub="Used when an exercise has none" value={restWords(s.defaultRest)}>
          {RESTS.map((r) => <Pill key={r} testID={`strength-rest-${r}`} label={restWords(r)} spoken={r ? `Rest ${restWords(r)}` : 'No rest'} on={s.defaultRest === r} onPress={() => setSettings({ defaultRest: r })} />)}
        </Opens>
        <Opens testID="strength-step" title="Weight steps" sub="For the − and + keys" value={`${s.step[unit]} ${unit}`}>
          {WEIGHT_STEPS[unit].map((n) => <Pill key={n} testID={`strength-step-${n}`} label={`${n} ${unit}`} spoken={`Step ${n} ${unit}`} on={s.step[unit] === n} onPress={() => setSettings({ step: { ...s.step, [unit]: n } })} />)}
        </Opens>
        <SwitchRow testID="strength-alert" title="Rest timer alert" sub="Vibrates when the rest is over" value={s.alert === 'vibrate'}
          onChange={(on) => { setSettings({ alert: on ? 'vibrate' : 'off' }); if (on) void askNotifications(); }} />
        <SwitchRow testID="strength-awake" title="Keep screen on" sub="During a workout" value={s.keepAwake} onChange={(keepAwake) => setSettings({ keepAwake })} />
      </ListGroup>
      <Text variant="t12" tone="muted" style={{ paddingHorizontal: 4 }}>Settings only. Your workouts and exercise history are in Plan and Progress.</Text>
    </View>
  );
}
