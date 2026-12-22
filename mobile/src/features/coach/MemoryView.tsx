// What the coach knows (Coach on) or Training preferences (Coach off) in You (build prompt, section 5.11;
// boards P1-You-memory-on-ios, P1-You-prefs-off-ios; merged with the server's list Dec 6): the server's
// lines under small headings by kind, each with Edit (Dec 22) and Forget, a line added by hand, and with the Coach on
// "Clear memory". The phone's older items that didn't fit the 12 lines are listed last as "Not saved yet",
// each with Forget, so the runner chooses. Also its add sheet and Clear memory's confirm.
import { useState } from 'react';
import { Pressable, ScrollView, TextInput, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { READABLE } from '../../ui/Screen';
import { SectionLabel } from '../../ui/SectionLabel';
import { Text } from '../../ui/Text';
import { MEDICAL } from '../watch/proposals';
import type { KnownLine, PlanKnown } from './api';
import { EXAMPLES, groupLines, kindLabel, kindsFor, LEFT_HEADINGS, MAX_CHARS, MAX_LINES, savedWords, type LeftItem, type LeftReason, type MemoryKind } from './memory';
import { BODY_FONT } from '../../theme/typography';

export const KNOWS_EMPTY = 'Nothing yet. Add what your plan can’t know, or tell the coach and it asks before saving it here. For example:';
export const KNOWS_FAILED = 'Couldn’t load this just now. Open it again to retry.';

function List({ children, testID }: { children: React.ReactNode; testID?: string }) {
  const { colors } = useTheme();
  return <View testID={testID} style={{ borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, overflow: 'hidden' }}>{children}</View>;
}

/** A line's action, in words: at least 44 pt square. */
function LineAct({ word, id, of, onPress }: { word: 'Edit' | 'Forget'; id: string; of: string; onPress: () => void }) {
  return (
    <Pressable testID={`memory-${word.toLowerCase()}-${id}`} accessibilityRole="button" accessibilityLabel={`${word} ${of}`} onPress={onPress}
      style={({ pressed }) => ({ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, paddingHorizontal: 8, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.6 : 1 })}>
      <Text variant="t15" weight="semibold">{word}</Text>
    </Pressable>
  );
}

/** One line with its Edit and Forget: the words take the width and wrap, never cut. */
function LineRow({ id, text, label, first, muted, saved, onKeep, onEdit, onForget }: {
  id: string; text: string; label: string; first: boolean; muted?: boolean;
  /** "Saved 8 Dec", under the words. */
  saved?: string;
  /** An old injury line (Dec 22): asked about, and kept for another four weeks with one tap. */
  onKeep?: () => void;
  onEdit?: () => void; onForget: () => void;
}) {
  const { colors } = useTheme();
  return (
    <View testID={`memory-${id}`} style={{ flexDirection: 'row', alignItems: 'center', gap: 8, paddingLeft: 16, paddingRight: 8, paddingVertical: 6,
      minHeight: 56, borderTopWidth: first ? 0 : 1, borderTopColor: colors.line }}>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text variant="t15" tone={muted ? 'text2' : 'text'} numeric accessibilityLabel={`${label}: ${text}`}>{text}</Text>
        {saved ? <Text variant="t12" tone="muted" numeric>{onKeep ? `${saved}. Still the case?` : saved}</Text> : null}
        {onKeep ? (
          <Pressable testID={`memory-keep-${id}`} accessibilityRole="button" accessibilityLabel={`Yes, keep ${label}: ${text}`} onPress={onKeep}
            style={({ pressed }) => ({ minHeight: MIN_TOUCH, alignSelf: 'flex-start', justifyContent: 'center', opacity: pressed ? 0.6 : 1 })}>
            <Text variant="t15" weight="semibold">Yes, keep it</Text>
          </Pressable>
        ) : null}
      </View>
      <View style={{ flexDirection: 'row' }}>
        {onEdit ? <LineAct word="Edit" id={id} of={`${label}: ${text}`} onPress={onEdit} /> : null}
        <LineAct word="Forget" id={id} of={`${label}: ${text}`} onPress={onForget} />
      </View>
    </View>
  );
}

/** What the coach takes from the plan (Dec 22): read only here, changed in Plan. */
function FromPlan({ plan, onOpen }: { plan: PlanKnown | null; onOpen: () => void }) {
  const { colors } = useTheme();
  const rows = plan && !plan.failed ? plan.rows : [];
  return (
    <View testID="memory-plan" style={{ gap: 8 }}>
      <Text variant="t20" accessibilityRole="header">From your plan</Text>
      <List>
        {rows.map((r, n) => (
          <View key={r.key} accessible accessibilityLabel={`${r.label}: ${r.text}`} style={{ paddingHorizontal: 16, paddingVertical: 10, borderTopWidth: n ? 1 : 0, borderTopColor: colors.line }}>
            <Text variant="t12" tone="muted">{r.label}</Text>
            <Text variant="t15" numeric>{r.text}</Text>
          </View>
        ))}
        {!rows.length ? (
          <Text variant="t15" tone="muted" style={{ paddingHorizontal: 16, paddingVertical: 12 }}>
            {!plan ? 'Reading your plan.' : plan.failed ? 'Couldn’t read your plan just now. Open this again to retry.'
              : 'No plan yet. Your goal, races and running days come from it once you have one.'}
          </Text>
        ) : null}
        <Pressable testID="memory-open-plan" accessibilityRole="button" onPress={onOpen}
          style={({ pressed }) => ({ minHeight: 48, justifyContent: 'center', paddingHorizontal: 16, borderTopWidth: 1, borderTopColor: colors.line, opacity: pressed ? 0.6 : 1 })}>
          <Text variant="t15" weight="semibold">{rows.length ? 'Change it in Plan' : 'Open Plan'}</Text>
        </Pressable>
      </List>
    </View>
  );
}

export function MemoryView({ lines, failed, left, plan = null, coach, actions, bottomInset = 0 }: {
  lines: KnownLine[] | null;
  failed: boolean;
  left: LeftItem[];
  /** What the coach takes from the plan; null while it's read. The same with the Coach on or off. */
  plan?: PlanKnown | null;
  coach: boolean;
  actions: { openPlan: () => void; keep: (line: KnownLine) => void; example: (kind: MemoryKind, text: string) => void; edit: (id: string) => void; forget: (id: string) => void; forgetLeft: (id: string) => void; add: () => void; clear: () => void };
  /** Android: the gesture bar's height, so the last row clears it. */
  bottomInset?: number;
}) {
  const { colors } = useTheme();
  const groups = lines ? groupLines(lines, coach) : [];
  const full = !!lines && lines.length >= MAX_LINES;
  const leftBy = (reason: LeftReason) => left.filter((l) => reason === l.reason && kindLabel(l.item.kind, coach) != null);
  return (
    <ScrollView testID="memory" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: 16, paddingBottom: 16 + bottomInset, gap: layout.cardGap }}>
      <Text variant="t15" tone="muted">
        {coach ? 'The coach reads these before every answer, ahead of Garmin’s estimates. Edit or forget anything; nothing here changes your numbers.'
          : 'Kept with your account. Edit or forget anything; nothing here changes your numbers.'}
      </Text>
      <FromPlan plan={plan} onOpen={actions.openPlan} />
      <Text variant="t20" accessibilityRole="header">{coach ? 'What you’ve told the coach' : 'What you’ve added'}</Text>
      {!lines ? (
        <Text variant="t15" tone="text2" testID={failed ? 'memory-failed' : 'memory-loading'}>{failed ? KNOWS_FAILED : 'Loading.'}</Text>
      ) : groups.length ? (
        <View testID="memory-list" style={{ gap: layout.cardGap }}>
          {groups.map((g) => (
            <View key={g.key} testID={`memory-group-${g.key}`} style={{ gap: 8 }}>
              <View style={{ paddingHorizontal: 4 }}><SectionLabel>{g.label}</SectionLabel></View>
              <List>
                {g.lines.map((l, n) => <LineRow key={l.id} id={l.id} text={l.text} label={g.label} first={!n}
                  saved={l.savedAt ? savedWords(l.savedAt) : undefined} onKeep={l.check ? () => actions.keep(l) : undefined}
                  onEdit={() => actions.edit(l.id)} onForget={() => actions.forget(l.id)} />)}
              </List>
            </View>
          ))}
          <Text variant="t12" tone="muted" style={{ paddingHorizontal: 4 }} testID="memory-count">{`${lines.length} of ${MAX_LINES} lines kept`}</Text>
        </View>
      ) : (
        <View testID="memory-empty" style={{ gap: 8 }}>
          <Text variant="t15" tone="muted">{coach ? KNOWS_EMPTY : 'No preferences yet. For example:'}</Text>
          {EXAMPLES.map((e) => <Button key={e.kind} label={e.text} onPress={() => actions.example(e.kind, e.text)} />)}
        </View>
      )}
      {failed && lines ? <Text variant="t12" tone="warn" testID="memory-trouble">That didn’t go through. Try again in a moment.</Text> : null}
      {(['full', 'too_long'] as const).map((reason) => {
        const these = leftBy(reason);
        if (!these.length) return null;
        const heading = LEFT_HEADINGS[reason];
        return (
          <View key={reason} testID={`memory-left-${reason}`} style={{ gap: 8 }}>
            <View style={{ paddingHorizontal: 4 }}><SectionLabel>{heading}</SectionLabel></View>
            <List>
              {these.map((l, n) => <LineRow key={l.item.id} id={l.item.id} text={l.item.text} muted first={!n}
                label={`${kindLabel(l.item.kind, coach)}, not saved yet`} onForget={() => actions.forgetLeft(l.item.id)} />)}
            </List>
            <Text variant="t12" tone="muted" style={{ paddingHorizontal: 4 }}>
              {reason === 'full' ? 'Kept on this phone only. Forget a line above to make room, then open this again.' : 'Kept on this phone only. Add it again in fewer words.'}
            </Text>
          </View>
        );
      })}
      {lines && !full ? <Button label={coach ? 'Add something to remember' : 'Add a preference'} onPress={actions.add} /> : null}
      {full ? <Text variant="t12" tone="muted" testID="memory-full">{`That’s ${MAX_LINES} lines, the most kept. Forget one to add another.`}</Text> : null}
      {coach && lines && (lines.length || left.length) ? (
        <List>
          <Pressable testID="memory-clear" accessibilityRole="button" accessibilityLabel="Clear memory. Plan, runs and conversation stay" onPress={actions.clear}
            style={{ minHeight: 60, justifyContent: 'center', paddingHorizontal: 16, paddingVertical: 8 }}>
            <Text variant="t15" tone="text">Clear memory</Text>
            <Text variant="t12" tone="muted">Plan, runs and conversation stay</Text>
          </Pressable>
        </List>
      ) : null}
      <Text variant="t12" tone="muted">{MEDICAL}</Text>
    </ScrollView>
  );
}

/** Add a line by hand, or edit one that's kept (`line`): pick what it's about, say it in one line. The server's words say why one isn't kept. */
export function MemoryEditSheet({ coach, line, defaultKind, defaultText = '', onSave, onCancel }: {
  coach: boolean;
  /** The line being edited; none for a new one. */
  line?: KnownLine | null;
  defaultKind?: MemoryKind;
  /** An example tapped on the empty list: its words, to change and save. */
  defaultText?: string;
  /** kind null: the line has none and none was picked, so it stays as it is. */
  onSave: (kind: MemoryKind | null, text: string) => Promise<string | null>;
  onCancel: () => void;
}) {
  const { colors } = useTheme();
  const [kind, setKind] = useState<MemoryKind | null>(line ? kindsFor(coach).find((k) => k === line.kind) ?? null : defaultKind && kindsFor(coach).includes(defaultKind) ? defaultKind : 'note');
  const [text, setText] = useState(line?.text ?? defaultText);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const label = (kind && kindLabel(kind, coach)) ?? 'Note';
  const save = async () => {
    setBusy(true);
    const said = await onSave(kind, text);
    setBusy(false);
    setProblem(said);
  };
  return (
    <ScrollView testID="memory-edit" style={{ backgroundColor: colors.surface }} contentContainerStyle={{ ...READABLE, padding: 20, gap: 12 }} keyboardShouldPersistTaps="handled">
      <Text variant="t20" accessibilityRole="header">{line ? (coach ? 'Edit what the coach knows' : 'Edit this preference') : coach ? 'Add something to remember' : 'Add a preference'}</Text>
      <View accessibilityRole="radiogroup" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {kindsFor(coach).map((k) => {
          const on = k === kind;
          return (
            <Pressable key={k} testID={`kind-${k}`} accessibilityRole="radio" accessibilityState={{ checked: on }} onPress={() => setKind(k)}
              style={{ minHeight: MIN_TOUCH, justifyContent: 'center' }}>
              <View style={{ minHeight: 34, paddingHorizontal: 14, justifyContent: 'center', borderRadius: 999, borderWidth: 1,
                borderColor: on ? colors.text : colors.muted, backgroundColor: on ? colors.text : 'transparent' }}>
                <Text variant="t15" weight="semibold" tone={on ? 'bg' : 'text'}>{kindLabel(k, coach)}</Text>
              </View>
            </Pressable>
          );
        })}
      </View>
      <TextInput testID="memory-text" value={text} onChangeText={(t) => { setText(t); setProblem(null); }} multiline accessibilityLabel={label}
        maxLength={MAX_CHARS}
        placeholder={kind === 'travel' ? '1 to 3 Dec · treadmill only' : kind === 'injury' ? 'Left achilles · 12 Nov' : 'In your words, in one line'}
        placeholderTextColor={colors.muted}
        style={{ minHeight: 88, padding: 16, borderRadius: layout.nestedRadius, backgroundColor: colors.sunken, color: colors.text, fontSize: 15, fontFamily: BODY_FONT, textAlignVertical: 'top' }} />
      <Text variant="t12" tone="muted" numeric>{`${text.trim().length} of ${MAX_CHARS} characters`}</Text>
      {problem ? <Text variant="t12" tone="warn" testID="memory-problem">{problem}</Text> : null}
      {kind === 'injury' ? <Text variant="t12" tone="muted">{MEDICAL}</Text> : null}
      <Button label="Save" kind="primary" disabled={!text.trim() || busy} onPress={() => { save(); }} />
      <Button label="Cancel" onPress={onCancel} />
    </ScrollView>
  );
}

export function MemoryClearSheet({ onClear, onKeep, failed = false }: { onClear: () => void; onKeep: () => void; failed?: boolean }) {
  return (
    <View testID="memory-clear-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">Clear memory?</Text>
      <Text variant="t15" tone="muted">Everything the coach keeps in mind goes. Your plan, runs and the conversation stay.</Text>
      {failed ? <Text variant="t12" tone="warn" testID="memory-clear-error">Couldn’t clear it just now. It’s still there. Try again in a moment.</Text> : null}
      <Button label="Clear memory" kind="danger" onPress={onClear} />
      <Button label="Keep it" onPress={onKeep} />
    </View>
  );
}
