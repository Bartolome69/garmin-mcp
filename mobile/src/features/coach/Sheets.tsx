// The Coach's sheets (board P3-Coach-menu): the ⋯ menu, filter by run
// or session, and the confirm before clearing the conversation. No
// chevrons: none of these rows opens a screen of its own. Also (Dec 4) the small sheet a
// thumbs-down opens: what was wrong, as chips (any number), and an optional note.
import { useState } from 'react';
import { Linking, Pressable, TextInput, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Icon, type IconName } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import { REPLY_REASONS, type Consent, type ReplyReason } from './api';
import type { ContextTag } from './model';
import { BODY_FONT } from '../../theme/typography';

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

export const WHY_NOTE_MAX = 1000;

/**
 * After a thumbs-down: one chip for what was wrong (a single choice, the same word set the server keeps: REPLY_REASONS) and an
 * optional note. Send needs one or the other; Skip sends nothing more.
 */
export function WhySheet({ onSend, onSkip }: { onSend: (reason: ReplyReason | null, note: string) => void; onSkip: () => void }) {
  const { colors } = useTheme();
  const [chosen, setChosen] = useState<ReplyReason | null>(null);
  const [note, setNote] = useState('');
  const ready = chosen !== null || !!note.trim();
  return (
    <View testID="why-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">What was wrong?</Text>
      <Text variant="t12" tone="muted">Pick the one that fits best. It goes with this reply, to help the coach get better.</Text>
      <View accessibilityRole="radiogroup" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8 }}>
        {REPLY_REASONS.map((t) => {
          const on = chosen === t.code;
          return (
            <Pressable key={t.code} testID={`why-${t.code}`} accessibilityRole="radio" accessibilityState={{ checked: on }} accessibilityLabel={t.label}
              onPress={() => setChosen(on ? null : t.code)} style={{ minHeight: MIN_TOUCH, justifyContent: 'center' }}>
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
        style={{ color: colors.text, fontSize: 15, fontFamily: BODY_FONT, paddingHorizontal: 14, paddingTop: 12, paddingBottom: 12, minHeight: MIN_TOUCH + 4, maxHeight: 120,
          borderRadius: 16, backgroundColor: colors.bg, borderWidth: 1, borderColor: colors.line }} />
      <Button label="Send" kind="primary" testID="why-send" disabled={!ready} onPress={() => onSend(chosen, note.trim())} />
      <Button label="Skip" testID="why-skip" onPress={onSkip} />
    </View>
  );
}

/** What the Coach sends to its AI, and to whom, in the words both apps use (the web app's consentWords). */
export function consentWords(c: Pick<Consent, 'company' | 'model'>): string {
  return `To answer you, the Coach sends your messages and the training data it reads (your plan, runs, heart rate, sleep, `
    + `readiness and what you’ve asked it to remember) to ${c.company}, whose ${c.model} AI writes the replies. `
    + `${c.company} doesn’t use it to train its models, and Daash never sells it.`;
}

/**
 * Apple's guideline 5.1.2(i) (Dec 20): before the first message, the runner is told what the Coach sends, names who gets
 * it, and says yes or not now. Nothing is sent until they agree; the message they wrote waits.
 */
export function ConsentSheet({ consent, onAgree, onNotNow, busy = false, error = null }: {
  consent: Consent; onAgree: () => void; onNotNow: () => void; busy?: boolean; error?: string | null;
}) {
  return (
    <View testID="coach-consent-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">Before you use the Coach</Text>
      <Text variant="t15" tone="muted">{consentWords(consent)}</Text>
      <Text variant="t12" tone="muted">You can turn this off any time in You › Privacy.</Text>
      {consent.privacy ? (
        <Pressable testID="coach-consent-privacy" accessibilityRole="link" onPress={() => { Linking.openURL(consent.privacy as string).catch(() => {}); }}
          style={{ minHeight: MIN_TOUCH, justifyContent: 'center' }}>
          <Text variant="t15" tone="text" style={{ textDecorationLine: 'underline' }}>Privacy policy</Text>
        </Pressable>
      ) : null}
      {error ? (
        <View testID="coach-consent-error" accessible accessibilityLiveRegion="polite" style={{ flexDirection: 'row', gap: 6, alignItems: 'center' }}>
          <Icon name="error" tone="warn" />
          <Text variant="t12" tone="warn" style={{ flex: 1 }}>{error}</Text>
        </View>
      ) : null}
      <Button label={busy ? 'Saving…' : 'Agree and continue'} kind="primary" testID="coach-consent-agree" disabled={busy} onPress={onAgree} />
      <Button label="Not now" testID="coach-consent-not-now" onPress={onNotNow} />
    </View>
  );
}
