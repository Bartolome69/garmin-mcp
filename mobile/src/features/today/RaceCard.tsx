// "New on your Garmin calendar": a race no plan covers, with a plan for it one tap away (the web app's race card).
// "Not now" folds it to one line for a week; "It's not a goal race" ends it. The offer is extra on Today: when it
// can't be read, nothing is drawn. Its button is the ink pill, so Today keeps its one red one.
import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { sourceName } from '../source';
import { raceSource, type RaceAction, type RacePrompt } from './racePrompt';

/** How long what "Not now" did stays under the card's place. */
export const RACE_SAID_MS = 6000;

export function RaceSlot({ brand = true, onBuild }: { brand?: boolean; onBuild: (key: string) => void }) {
  const [race, setRace] = useState<RacePrompt | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const asked = useRef(0);
  const read = useCallback(async () => {
    const mine = ++asked.current;
    const got = await raceSource.current.read().catch(() => undefined);
    // Not read (offline, or the builder isn't open here): what was drawn stays.
    if (mine === asked.current && got !== undefined) setRace(got);
  }, []);
  useFocusEffect(useCallback(() => { void read(); return () => { asked.current += 1; }; }, [read]));
  useEffect(() => {
    if (!said) return undefined;
    const t = setTimeout(() => setSaid(null), RACE_SAID_MS);
    return () => clearTimeout(t);
  }, [said]);

  const act = async (action: RaceAction) => {
    if (!race || busy) return;
    if (action === 'cta') {
      raceSource.current.act(race, action).catch(() => {});   // only counted: the builder opens either way
      onBuild(race.key);
      return;
    }
    setBusy(true);
    try {
      setSaid(await raceSource.current.act(race, action));
      await read();
    } catch (err) {
      setSaid(err instanceof Error && err.message ? err.message : 'That didn’t save. Try again in a moment.');
    } finally {
      setBusy(false);
    }
  };
  if (!race && !said) return null;
  return (
    <View testID="race-slot" style={{ gap: 8 }}>
      {race ? <RaceCard race={race} brand={brand} busy={busy} onAct={act} /> : null}
      {said ? <Text testID="race-said" variant="t12" tone="muted" accessibilityLiveRegion="polite">{said}</Text> : null}
    </View>
  );
}

export function RaceCard({ race, brand = true, busy = false, onAct }: { race: RacePrompt; brand?: boolean; busy?: boolean; onAct: (a: RaceAction) => void }) {
  const { colors, derived } = useTheme();
  if (race.mode === 'row') {
    return (
      <Pressable testID="race-row" accessibilityRole="button" accessibilityLabel={`${race.name}, ${race.when}. ${race.row_sub}. ${race.cta}`}
        onPress={() => onAct('cta')}
        style={({ pressed }) => ({ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', columnGap: 12, minHeight: 56, paddingVertical: 8,
          borderBottomWidth: 1, borderBottomColor: colors.line, backgroundColor: pressed ? derived.pressed : 'transparent' })}>
        <View style={{ flexShrink: 1, gap: 2 }}>
          <Text variant="t15" weight="semibold">{`${race.name} · ${race.when}`}</Text>
          <Text variant="t12" tone="muted">{race.row_sub}</Text>
        </View>
        <Text variant="t15" weight="semibold">{race.cta}</Text>
      </Pressable>
    );
  }
  return (
    <Card testID="race-card">
      <Text variant="label">{`New on your ${sourceName()} calendar`}</Text>
      <View style={{ gap: 4 }}>
        <Text variant="t20" accessibilityRole="header">{race.title}</Text>
        <Text variant="t15" tone="text2">{race.sub}</Text>
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 16 }}>
        {race.facts.map((f) => (
          <View key={f.l} accessible accessibilityLabel={`${f.v} ${f.l}`} style={{ flexGrow: 1 }}>
            <Text variant="t15" weight="semibold" numeric>{f.v}</Text>
            <Text variant="t12" tone="muted">{f.l}</Text>
          </View>
        ))}
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Button label={race.cta} kind="inverse" brand={brand} onPress={() => onAct('cta')} style={{ flexGrow: 2 }} />
        <Button testID="race-not-now" label="Not now" disabled={busy} onPress={() => onAct('snooze')} style={{ flexGrow: 1 }} />
      </View>
      <TextLink testID="race-not-goal" label="It’s not a goal race" chevron={false} disabled={busy} onPress={() => onAct('not_goal')} />
    </Card>
  );
}
