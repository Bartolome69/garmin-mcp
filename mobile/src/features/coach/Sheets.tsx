// The Coach's sheets (board P3-Coach-menu): the ⋯ menu, filter by run
// or session, and the confirm before clearing the conversation. No
// chevrons: none of these rows opens a screen of its own. Also (Dec 4) the small sheet a
// thumbs-down opens: what was wrong, as chips (any number), and an optional note.
import { useState } from 'react';
import { Pressable, TextInput, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Icon, type IconName } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import type { ContextTag } from './model';

function Row({ icon, title, sub, onPress, testID, first }: {
  icon: IconName; title: string; sub: string; onPress: () => void; testID: string; first: boolean;
}) {
  const { colors } = useTheme();
  return (
    <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={`${title}. ${sub}`} onPress={onPress}
      style={{ minHeight: Math.max(MIN_TOUCH, 56), flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 14, paddingVertical: 8,
        borderTopWidth: first ? 0 : 1, borderTopColor: colors.line }}>
      <Icon name={icon} tone="text" />
      <View style={{ flex: 1 }}>
        <Text variant="t15" tone="text">{title}</Text>
        <Text variant="t12" tone="muted">{sub}</Text>
      </View>
    </Pressable>
  );
}

function List({ children }: { children: React.ReactNode }) {
  const { derived } = useTheme();
  return <View style={{ borderRadius: 12, backgroundColor: derived.band, overflow: 'hidden' }}>{children}</View>;
}

export function MenuSheet({ memoryCount, actions }: {
  memoryCount: number;
  actions: { search: () => void; filter: () => void; memory: () => void; clear: () => void; close: () => void };
}) {
  return (
    <View testID="coach-menu" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">One conversation</Text>
      <Text variant="t12" tone="muted">The coach keeps one running conversation with you. Questions from a run or a session land here too, tagged so you can find them.</Text>
      <List>
        <Row first testID="menu-search" icon="search" title="Search the conversation" sub="Find anything you asked" onPress={actions.search} />
        <Row first={false} testID="menu-filter" icon="link" title="Filter by run or session" sub="Questions tagged to a run or session" onPress={actions.filter} />
        <Row first={false} testID="menu-memory" icon="info" title="What the coach knows" sub={`${memoryCount} thing${memoryCount === 1 ? '' : 's'} the coach keeps in mind`} onPress={actions.memory} />
        <Row first={false} testID="menu-clear" icon="close" title="Clear conversation" sub="Memory and your plan stay" onPress={actions.clear} />
      </List>
      <Button label="Close" onPress={actions.close} />
    </View>
  );
}

export function FilterSheet({ tags, onPick, onClose }: { tags: ContextTag[]; onPick: (t: ContextTag) => void; onClose: () => void }) {
  return (
    <View testID="coach-filter-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">Filter by run or session</Text>
      {tags.length ? (
        <List>
          {tags.map((t, i) => <Row key={`${t.kind}:${t.id}`} first={i === 0} testID={`filter-${t.id ?? i}`} icon="link" title={t.label.replace(/^About · /, '')}
            sub={t.kind === 'run' ? 'Run' : 'Session'} onPress={() => onPick(t)} />)}
        </List>
      ) : <Text variant="t15" tone="muted">No questions about a run or a session yet. Ask from post-run or a session to tag one.</Text>}
      <Button label="Close" onPress={onClose} />
    </View>
  );
}

export function ClearSheet({ onClear, onKeep, error = null, busy = false, offline = false }: {
  onClear: () => void; onKeep: () => void;
  /** The server couldn't clear it: the thread is kept, and this says so. */
  error?: string | null;
  busy?: boolean;
  /** Clearing needs the server (else the thread comes back on the next load). */
  offline?: boolean;
}) {
  return (
    <View testID="coach-clear-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">Clear the conversation?</Text>
      <Text variant="t15" tone="muted">Every message in the thread goes. Memory and your plan stay, and nothing changes on your watch.</Text>
      {error || offline ? (
        <View testID="coach-clear-error" accessible accessibilityLiveRegion="polite" style={{ flexDirection: 'row', gap: 6, alignItems: 'center' }}>
          <Icon name="error" tone="warn" />
          <Text variant="t12" tone="warn" style={{ flex: 1 }}>{error ?? 'Clearing needs a connection. The conversation is still here.'}</Text>
        </View>
      ) : null}
      <Button label={busy ? 'Clearing…' : 'Clear conversation'} kind="danger" onPress={onClear} disabled={busy || offline} />
      <Button label="Keep it" onPress={onKeep} />
    </View>
  );
}

/** What a thumbs-down can say was wrong, as the server stores it (POST /app/api/chat/feedback tags). */
export const WHY_TAGS = [
  { key: 'wrong', label: 'Wrong' },
  { key: 'too_generic', label: 'Too generic' },
  { key: 'too_long', label: 'Too long' },
  { key: 'didnt_answer', label: 'Didn’t answer' },
] as const;
export type WhyTag = typeof WHY_TAGS[number]['key'];
export const WHY_NOTE_MAX = 1000;

/** After a thumbs-down: chips for what was wrong (any number) and an optional note. Send needs one or the other; Skip sends nothing more. */
export function WhySheet({ onSend, onSkip }: { onSend: (tags: WhyTag[], note: string) => void; onSkip: () => void }) {
  const { colors } = useTheme();
  const [tags, setTags] = useState<WhyTag[]>([]);
  const [note, setNote] = useState('');
  const toggle = (t: WhyTag) => setTags((was) => (was.includes(t) ? was.filter((x) => x !== t) : [...was, t]));
  const ready = tags.length > 0 || !!note.trim();
  return (
    <View testID="why-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">What was wrong?</Text>
      <Text variant="t12" tone="muted">Pick any that fit. It goes with this reply, to help the coach get better.</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8 }}>
        {WHY_TAGS.map((t) => {
          const on = tags.includes(t.key);
          return (
            <Pressable key={t.key} testID={`why-${t.key}`} accessibilityRole="checkbox" accessibilityState={{ checked: on }} accessibilityLabel={t.label}
              onPress={() => toggle(t.key)} style={{ minHeight: MIN_TOUCH, justifyContent: 'center' }}>
              <View style={{ minHeight: 32, paddingHorizontal: 14, borderRadius: 999, justifyContent: 'center',
                backgroundColor: on ? colors.text : 'transparent', borderWidth: 1, borderColor: on ? colors.text : colors.muted }}>
                <Text variant="t15" tone={on ? 'bg' : 'text'} style={{ fontWeight: '600' }}>{t.label}</Text>
              </View>
            </Pressable>
          );
        })}
      </View>
      <TextInput testID="why-note" accessibilityLabel="Anything else about this reply? Optional" value={note} onChangeText={setNote}
        multiline maxLength={WHY_NOTE_MAX} placeholder="Anything else? Optional" placeholderTextColor={colors.muted}
        style={{ color: colors.text, fontSize: 15, paddingHorizontal: 14, paddingTop: 12, paddingBottom: 12, minHeight: MIN_TOUCH + 4, maxHeight: 120,
          borderRadius: 16, backgroundColor: colors.bg, borderWidth: 1, borderColor: colors.line }} />
      <Button label="Send" kind="primary" testID="why-send" disabled={!ready} onPress={() => onSend(tags, note.trim())} />
      <Button label="Skip" testID="why-skip" onPress={onSkip} />
    </View>
  );
}
