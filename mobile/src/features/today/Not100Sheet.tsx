// Not feeling 100% (the web app's sheet, ported 4 Dec 2026; app.js notSheet). Pure: the server's answer in, the choice
// out. The title and every line are the server's, worded for the session's own day ("Sunday's 12 km becomes 9.6 km"),
// so each choice says what it will do before anything changes. The choices are the session's kind's (a hard session:
// Make it easy, Lighter run, Swap, Skip; an easy or long run: Lighter run, Swap, Skip), with "Back to the original"
// first for a session already changed. A few days off is a bigger decision than today's run, so it sits under them as a
// quieter "Need a few days off?" link that opens its 2, 3 and 5 days, each saying what comes off and the week's new
// total. With the Coach, "Ask the coach" puts the question in its composer. Picking changes nothing: "Change my week" does.
import { useState } from 'react';
import { Pressable, ScrollView, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { Segmented } from '../../ui/Segmented';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import type { Not100Body, Not100Option, Not100Sheet as Sheet, Not100Span } from './not100';

type Picked = { option: Not100Option; days?: number };

/** One choice: its name and what it will do; picked, it says so with a tick as well as its state. */
function ChoiceRow({ o, picked, first, onPick }: { o: Not100Option; picked: boolean; first: boolean; onPick: () => void }) {
  const { colors, derived } = useTheme();
  const off = !!o.unavailable;
  const line = o.unavailable ?? o.said ?? '';
  return (
    <Pressable accessibilityRole="radio" accessibilityState={{ checked: picked, disabled: off }} disabled={off}
      accessibilityLabel={`${o.label}. ${line}`} testID={`not100-${o.choice}`} onPress={onPick}
      style={({ pressed }) => ({ minHeight: Math.max(56, MIN_TOUCH), paddingHorizontal: 14, paddingVertical: 12, flexDirection: 'row',
        alignItems: 'center', gap: 10, borderTopWidth: first ? 0 : 1, borderTopColor: colors.line,
        backgroundColor: picked ? derived.band : pressed && !off ? derived.pressed : 'transparent' })}>
      <View style={{ flex: 1, gap: 2 }}>
        <Text variant="t15" weight="semibold" tone={off ? 'muted' : 'text'}>{o.label}</Text>
        {line ? <Text variant="t15" tone="muted" numeric>{line}</Text> : null}
      </View>
      {picked ? <Icon name="check" tone="text" /> : null}
    </Pressable>
  );
}

/** What a span of days off takes off, each touched week's new total, the first run back, races that stay, the taper note. */
function SpanDetail({ s }: { s: Not100Span }) {
  return (
    <View testID="not100-span" style={{ gap: 6 }}>
      {s.off?.length ? (
        <View accessibilityLabel={`Comes off: ${s.off.map((x) => `${x.day} ${x.name}${x.km ? `, ${x.km} km` : ''}`).join('; ')}`} accessible style={{ gap: 2 }}>
          {s.off.map((x, i) => (
            <View key={`${x.day}-${i}`} style={{ flexDirection: 'row', gap: 10 }}>
              <Text variant="t15" tone="muted" style={{ width: 40 }}>{x.day}</Text>
              <Text variant="t15" style={{ flex: 1 }}>{x.name}</Text>
              {x.km ? <Text variant="t15" tone="muted" numeric>{`${x.km} km`}</Text> : null}
            </View>
          ))}
        </View>
      ) : <Text variant="t15" tone="muted">{s.said}</Text>}
      {(s.totals ?? []).map((t) => (
        <Text key={t.label} variant="t15" tone="text2" numeric>{`${t.label}: ${t.from} km → `}<Text variant="t15" weight="semibold" numeric>{`${t.to} km`}</Text></Text>
      ))}
      {s.back ? <Text variant="t15" tone="muted">{s.back}</Text> : null}
      {(s.stays ?? []).map((x) => <Text key={x} variant="t15" tone="muted">{x}</Text>)}
      {s.note ? <Text variant="t15" tone="warn" testID="not100-note">{s.note}</Text> : null}
    </View>
  );
}

export function Not100SheetView({ sheet, error = null, busy = false, initialOff = false, onConfirm, onCancel, onAsk }: {
  /** The server's answer; null while it loads. */
  sheet: Sheet | null;
  /** Why it didn't load, or why the change didn't go (the sheet stays open). */
  error?: string | null;
  busy?: boolean;
  /** Open with the days off showing (a link, the screenshots). */
  initialOff?: boolean;
  onConfirm: (body: Omit<Not100Body, 'schedule_id'>, label: string) => void;
  onCancel: () => void;
  /** "Ask the coach": the Coach, with the server's question in its composer. */
  onAsk?: (o: Not100Option) => void;
}) {
  const { colors } = useTheme();
  const [picked, setPicked] = useState<Picked | null>(null);
  const [offOpen, setOffOpen] = useState(initialOff);
  const title = sheet?.title ?? 'Not feeling 100%?';
  if (!sheet) {
    return (
      <ScrollView testID="not100-sheet" style={{ backgroundColor: colors.surface }} contentContainerStyle={{ padding: 20, paddingTop: 16, gap: 12 }}>
        <Text variant="t20" accessibilityRole="header">{title}</Text>
        <Text variant="t15" tone="muted" testID="not100-status">{error ? `That didn’t load. ${error}` : 'Working out what each choice would do…'}</Text>
        {error ? <Button label="Close" onPress={onCancel} /> : null}
      </ScrollView>
    );
  }
  const off = sheet.options.find((o) => o.choice === 'days_off' && o.spans?.length && !o.unavailable) ?? null;
  const ask = sheet.options.find((o) => o.choice === 'ask' && o.coach) ?? null;
  const rows = sheet.options.filter((o) => o.choice !== 'days_off' && o.choice !== 'ask');
  const span = off && picked?.option === off ? off.spans!.find((s) => s.days === picked.days) ?? null : null;
  const ready = !!picked && (picked.option !== off || !!span);
  return (
    <ScrollView testID="not100-sheet" style={{ backgroundColor: colors.surface }} contentContainerStyle={{ padding: 20, paddingTop: 16, gap: 12 }}>
      <View style={{ gap: 4 }}>
        <Text variant="t20" accessibilityRole="header" testID="not100-title">{title}</Text>
        <Text variant="t15" tone="text2">{`${sheet.name} · ${sheet.sub}`}</Text>
      </View>
      <View accessibilityRole="radiogroup" testID="not100-choices"
        style={{ borderColor: colors.line, borderWidth: 1, borderRadius: 12, overflow: 'hidden' }}>
        {rows.map((o, i) => (
          <ChoiceRow key={o.choice} o={o} first={i === 0} picked={picked?.option === o} onPick={() => setPicked({ option: o })} />
        ))}
      </View>
      {off && !offOpen ? (
        <TextLink label="Need a few days off?" testID="not100-more" chevron={false} onPress={() => setOffOpen(true)} />
      ) : null}
      {off && offOpen ? (
        <View testID="not100-days-off" style={{ gap: 10, padding: 14, borderColor: colors.line, borderWidth: 1, borderRadius: 12 }}>
          <Text variant="t15" weight="semibold" accessibilityRole="header">{off.label}</Text>
          <Segmented tone="bg" testID="not100-spans" value={picked?.option === off ? String(picked.days) : ''}
            options={off.spans!.map((s) => ({ key: String(s.days), label: s.label, testID: `not100-days-${s.days}` }))}
            onChange={(k) => setPicked({ option: off, days: Number(k) })} />
          {span ? <SpanDetail s={span} /> : <Text variant="t15" tone="muted">Pick how many days to see what comes off.</Text>}
        </View>
      ) : null}
      {ask && onAsk ? (
        <Pressable accessibilityRole="button" testID="not100-ask" onPress={() => onAsk(ask)}
          accessibilityLabel="Ask the coach. Talk it through in Coach. Your question is ready to edit and send."
          style={({ pressed }) => ({ minHeight: MIN_TOUCH, justifyContent: 'center', gap: 2, opacity: pressed ? 0.6 : 1 })}>
          <Text variant="t15" weight="semibold">Ask the coach</Text>
          <Text variant="t15" tone="muted">Talk it through in Coach. Your question is ready to edit and send.</Text>
        </Pressable>
      ) : null}
      {error ? <Text variant="t15" tone="warn" testID="not100-error">{error}</Text> : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Button label="Cancel" full onPress={onCancel} disabled={busy} />
        <Button label={busy ? 'Changing…' : 'Change my week'} kind="primary" full disabled={!ready || busy}
          onPress={() => {
            if (!picked || !ready) return;
            const choice = picked.option.choice as Not100Body['choice'];
            onConfirm(picked.days ? { choice, days: picked.days } : { choice }, picked.days ? `${off!.label}, ${span!.label}` : picked.option.label);
          }} />
      </View>
    </ScrollView>
  );
}
