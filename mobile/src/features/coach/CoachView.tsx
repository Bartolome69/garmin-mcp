// The Coach tab (design N08): one conversation under an in-content header (the 28 title
// "Coach" alone, like Plan and You (Dec 6), and a small More button for search, filter and
// memory). It opens on the latest message, with the days before above it (Dec 26). Messages are words only: the coach's
// replies are plain 15 pt text on the background (no card, no border, no chart, no source chips),
// the runner's own words a bordered bubble on the right. When a reply is about a run or a session,
// a plain link under it opens Run detail or Session detail. Thumbs are plain 44 pt icons. A proposed
// change keeps its behaviour (the shared diff, the watch confirm) but is drawn as words and text
// links: Send is the screen's one primary, so Review is never a fill. Starter chips (secondary
// pills) show only on an empty conversation, docked above the composer; they wrap, never cut off.
// Follow-up chips (Dec 18) sit under the latest finished reply only, chosen by the server by rule (never a model
// call), with "How did that feel?" under a run review.
//
// The keyboard (milestone 12): the screen never moves. The header stays, the thread
// (a virtualised list) shrinks and stays on the newest message, the composer sits on
// the keyboard, and the tab bar hides while it's up. Each message row is memoised, so a
// streamed token redraws only the reply it belongs to.
import { memo, useCallback, useContext, useEffect, useRef, useState, type ComponentRef } from 'react';
import { ActivityIndicator, FlatList, Pressable, Text as RNText, ScrollView, TextInput, useWindowDimensions, View, type LayoutChangeEvent } from 'react-native';
import { SafeAreaInsetsContext } from 'react-native-safe-area-context';
import { useBottomBar } from '../../ui/safeArea';

import type { FailureKind } from '../../data/resource';
import type { GuardKind } from '../../domain/replyGuard';
import { layout, tones } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { keyboardOverlap, useKeyboard } from '../../ui/keyboard';
import { useRenderCount, useStableActions } from '../../ui/hooks';
import { useAnnounce } from '../../ui/motion';
import { READABLE } from '../../ui/Screen';
import { FailureBanner } from '../../ui/StateViews';
import { WatchStatus } from '../../ui/session/WatchStatus';
import { TYPE_TOKEN } from '../../ui/session/types';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import type { WatchState } from '../today/model';
import type { DiffSession, Proposal } from '../watch/model';
import { MEDICAL } from '../watch/proposals';
import { askingReply, inPlanFor, isNoteTool, type CoachLink, type CoachMessage, type ContextTag, type DiffDays, type FeelLevel, type Followup, type HandoffTarget, type RunFeel, type ThreadRow } from './model';
import { proAdds } from '../pro/pro';
import { Benefits, ProBadge, ProCard, WithMark } from '../pro/ProParts';
import { usePro } from '../pro/ProProvider';
import { isOut, leftWords, OUT_STAYS, outWords, type Allowance } from './allowance';
import { FeelInput } from './FeelInput';
import { composerHeight, composerMaxHeight } from './composer';
import { replyRuns, replyWords } from './words';
import { BODY_FONT } from '../../theme/typography';

/** Where a proposal stands: still to review, or following its watch operations. */
export type CardState = {
  proposal: Proposal | null;          // staged on the phone, when it could be worked out
  canReview: boolean;                 // it can open the shared diff (the server said how)
  batch: { state: WatchState; at: string | null; error: string | null; opId: string | null } | null;
};

export type CoachActions = {
  send: (text: string, starter?: boolean) => void;
  sendAgain: (id: string) => void;
  /** While a reply streams, Send becomes Stop (the composer stays open). */
  stop: () => void;
  /** Membership on You, from the count of free messages. */
  seePro?: () => void;
  retry: (replyId: string) => void;
  removeContext: () => void;
  /** A thumb, sent as soon as it is pressed (the chosen one stays lit). */
  feedback: (id: string, value: 'up' | 'down') => void;
  /** After a thumbs-down: the small sheet asking what was wrong (chips and an optional note). */
  whyDown?: (id: string) => void;
  review: (m: CoachMessage) => void;
  decline: (id: string) => void;
  /** Put back a quick reschedule the Coach made straight away (Dec 22). */
  undo?: (id: string) => void;
  /** Save a proposed line or race target (isNoteTool): kept by Daash, no watch confirm. */
  keep?: (id: string) => void;
  /** Finish a proposal in Plan (inPlanFor says where and what to do there). */
  inPlan: (m: CoachMessage) => void;
  resend: (opId: string) => void;
  editMemory: (id: string) => void;
  retryLoad: () => void;
  endSearch: () => void;
  clearFilter: () => void;
  /** A link under a reply: Run detail or Session detail. */
  openLink: (link: CoachLink) => void;
  /** The header's More button: search, filter, memory. */
  more: () => void;
  /** A handoff's button (Dec 8): the plan builder, or Claude or ChatGPT (their link, or the connect guide). */
  handoff?: (m: CoachMessage, target: HandoffTarget) => void;
  /** A follow-up chip under the latest reply (Dec 18): sent as an ordinary message, tagged starter, with its kind. */
  followup?: (f: Followup) => void;
  /** "How did that feel?" under the latest run review (Dec 18). Throws with words to show on a refusal. */
  saveFeel?: (replyId: string, level: FeelLevel, note: string) => Promise<void>;
};

export function flagWords(flags: GuardKind[]): string | null {
  if (flags.includes('medical') || flags.includes('diagnosis')) return MEDICAL;
  if (flags.includes('cause') || flags.includes('certainty')) return 'Read this as an observation. Daash can’t tell what caused it, or what will happen.';
  return null;
}

function Tag({ tag }: { tag: ContextTag }) {
  const { colors } = useTheme();
  return (
    <View testID="context-tag" accessible accessibilityLabel={tag.label}
      style={{ alignSelf: 'flex-end', flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 28, paddingHorizontal: 10, paddingVertical: 4,
        borderRadius: 999, borderWidth: 1, borderColor: colors.line }}>
      <Icon name="link" tone="muted" />
      <Text variant="t12" tone="muted" numeric style={{ flexShrink: 1 }}>{tag.label}</Text>
    </View>
  );
}

/** Thumbs: plain 44 pt icons, no ring; the chosen one is drawn in the text colour on a quiet tile. */
function Thumb({ up, on, words, onPress }: { up: boolean; on: boolean; words?: string; onPress: () => void }) {
  const { colors, derived } = useTheme();
  // With words it is a pill, on the reply that asks "Did this help?"; without, the plain icon.
  const pill = { minWidth: MIN_TOUCH, minHeight: MIN_TOUCH, flexDirection: 'row', gap: 6, paddingHorizontal: 14, borderWidth: 1, borderColor: colors.line } as const;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={up ? 'Helpful' : 'Not helpful'} accessibilityState={{ selected: on }}
      testID={up ? 'thumb-up' : 'thumb-down'} onPress={onPress}
      style={{ ...(words ? pill : { width: MIN_TOUCH, height: MIN_TOUCH }), borderRadius: MIN_TOUCH / 2, alignItems: 'center', justifyContent: 'center',
        backgroundColor: on ? derived.band : 'transparent' }}>
      <Icon name={up ? 'thumbUp' : 'thumbDown'} tone={on || words ? 'text' : 'text2'} />
      {words ? <Text variant="t15">{words}</Text> : null}
    </Pressable>
  );
}

/** The list the Coach points to by name (chat_pilot.PROMPT, Dec 22): a reply or a settled note that names it links to it. */
const KNOWS = 'What the coach knows';
const KnowsLink = ({ id, actions }: { id: string; actions: CoachActions }) => (
  <TextLink label={KNOWS} testID={`knows-link-${id}`} hint="Opens the list, to see and edit it" onPress={() => actions.editMemory(id)} />
);

const Reply = memo(function Reply({ m, asks, actions }: { m: CoachMessage; asks: boolean; actions: CoachActions }) {
  const { colors } = useTheme();
  const streaming = m.status === 'streaming';
  const note = flagWords(m.flags ?? []);
  const links = streaming ? [] : m.links ?? [];
  useRenderCount(`coach-row:${m.id}`);
  // Said once it's finished, not token by token (a live region on the text would read every word as it lands).
  useAnnounce(!streaming && m.text ? `The coach: ${replyWords(m.text)}` : null);
  return (
    <View testID={`coach-reply-${m.id}`} style={{ alignSelf: 'stretch', gap: 8 }}>
      {m.text ? (
        <Text variant="t15" testID={`reply-text-${m.id}`} style={{ lineHeight: 22 }}>
          {replyRuns(m.text).map((r, i) => (r.bold ? <Text key={i} variant="t15" weight="semibold" style={{ lineHeight: 22 }}>{r.text}</Text> : r.text))}
        </Text>
      ) : null}
      {streaming ? (
        <View testID="streaming" accessible accessibilityLabel={m.working ?? 'Writing'} accessibilityLiveRegion="polite" style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <ActivityIndicator size="small" color={colors.muted} />
          <Text variant="t12" tone="muted">{m.working ?? 'Writing'}</Text>
        </View>
      ) : null}
      {note ? (
        <View testID={`flag-${m.id}`} accessible accessibilityLabel={note} style={{ flexDirection: 'row', gap: 6, alignItems: 'flex-start' }}>
          <Icon name="info" tone="muted" />
          <Text variant="t12" tone="muted" style={{ flex: 1 }}>{note}</Text>
        </View>
      ) : null}
      {links.length ? (
        <View testID={`reply-links-${m.id}`}>
          {links.map((l) => (
            <TextLink key={`${l.kind}:${l.id}`} label={l.label} testID={`coach-link-${l.kind}-${l.id}`}
              hint={l.kind === 'run' ? 'Opens the run' : 'Opens the session'} onPress={() => actions.openLink(l)} />
          ))}
        </View>
      ) : null}
      {!streaming && m.text.toLowerCase().includes(KNOWS.toLowerCase()) ? <KnowsLink id={m.id} actions={actions} /> : null}
      {m.error ? (
        <View style={{ gap: 6 }}>
          <View accessible accessibilityLabel={m.error} style={{ flexDirection: 'row', gap: 6, alignItems: 'center' }}>
            <Icon name="error" tone="warn" />
            <Text variant="t12" tone="warn" style={{ flex: 1 }} testID={`reply-error-${m.id}`}>{m.error}</Text>
          </View>
          <Button label="Try again" small onPress={() => actions.retry(m.id)} style={{ alignSelf: 'flex-start' }} />
        </View>
      ) : null}
      {(m.status === 'done' || m.status === 'partial') && !/^local:/.test(m.id) ? (
        // Thumbs on every reply. The chosen one stays lit (kept with the thread, and the server's rating wins once it sends one).
        // A thumbs-down is sent at once, then asks what was wrong in a small sheet (chips and a note), which can be skipped.
        // The latest reply asks in words until it is rated (Dec 22), as on the web; the rest keep the plain icons.
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8, marginLeft: asks ? 0 : -10 }}>
          {asks ? <Text variant="t12" tone="muted">Did this help?</Text> : null}
          <Thumb up on={m.feedback === 'up'} words={asks ? 'Yes' : undefined} onPress={() => actions.feedback(m.id, 'up')} />
          <Thumb up={false} on={m.feedback === 'down'} words={asks ? 'No' : undefined} onPress={() => { actions.feedback(m.id, 'down'); actions.whyDown?.(m.id); }} />
        </View>
      ) : null}
    </View>
  );
});

const Question = memo(function Question({ m, actions, blocked }: { m: CoachMessage; actions: CoachActions; blocked: boolean }) {
  useRenderCount(`coach-row:${m.id}`);
  const { colors } = useTheme();
  return (
    <View style={{ gap: 6, alignSelf: 'stretch' }}>
      {m.context ? <Tag tag={m.context} /> : null}
      <View testID={`question-${m.id}`} style={{ alignSelf: 'flex-end', maxWidth: '85%', paddingHorizontal: 14, paddingVertical: 12,
        borderRadius: 20, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line, opacity: m.status === 'sending' ? 0.7 : 1 }}>
        <Text variant="t15" style={{ lineHeight: 22 }}>{m.text}</Text>
      </View>
      {m.status === 'not_sent' ? (
        <View style={{ alignSelf: 'flex-end', alignItems: 'flex-end', gap: 4 }}>
          <View accessible accessibilityLabel={`Not sent. ${m.error ?? ''}`} style={{ flexDirection: 'row', gap: 6, alignItems: 'center' }}>
            <Icon name="error" tone="warn" />
            <Text variant="t12" tone="warn" testID={`not-sent-${m.id}`}>{`Not sent. ${m.error ?? ''}`.trim()}</Text>
          </View>
          {!blocked ? <Button label="Send again" small onPress={() => actions.sendAgain(m.id)} /> : null}
        </View>
      ) : null}
    </View>
  );
});

const sessionWords = (s: DiffSession | null) => (s ? s.title : 'Rest');
const sameCard = (a: CardState, b: CardState) => a.proposal === b.proposal && a.canReview === b.canReview
  && a.batch?.state === b.batch?.state && a.batch?.at === b.batch?.at && a.batch?.error === b.batch?.error && a.batch?.opId === b.batch?.opId;
const NO_CARD: CardState = { proposal: null, canReview: false, batch: null };

const rowKey = (r: ThreadRow, i: number) => (r.kind === 'message' ? r.m.id : `day-${r.label}-${i}`);

/** A proposal's action as a text link; the test id keeps the button's name the flows already press. */
const Act = ({ label, onPress }: { label: string; onPress: () => void }) => <TextLink label={label} testID={`button-${label}`} onPress={onPress} />;

/**
 * A proposed change, as words in the thread (no card): the changed days, then text links. Its behaviour is the
 * old card's: Review opens the shared diff and the watch confirm; a failed send offers Resend and Do it in Plan.
 */
const ProposalNote = memo(function ProposalNote({ m, card, actions }: { m: CoachMessage; card: CardState; actions: CoachActions }) {
  const { colors } = useTheme();
  const p = card.proposal;
  const n = p?.ops.length ?? 0;
  const pending = m.status === 'pending' && !card.batch;
  const inPlan = inPlanFor(m.tool);
  const note = isNoteTool(m.tool) && !!actions.keep;
  return (
    <View testID={`proposal-${m.id}`} style={{ alignSelf: 'stretch', gap: 8 }}>
      <Text variant="label" accessibilityRole="header">Proposed change</Text>
      {p && p.days.some((d) => d.changed) ? (
        <View testID={`proposal-days-${m.id}`} style={{ gap: 4 }}>
          {p.days.filter((d) => d.changed).map((d) => (
            <View key={d.date} accessible accessibilityLabel={`${d.label}: ${sessionWords(d.before)}, becomes ${sessionWords(d.after)}`}
              style={{ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 32 }}>
              <Text variant="label" style={{ width: 52 }} maxFontSizeMultiplier={1.5}>{d.label}</Text>
              <Text variant="t15" tone="muted" style={{ flex: 1, textDecorationLine: 'line-through' }}>{sessionWords(d.before)}</Text>
              <View style={{ width: 4, height: 16, borderRadius: 2, backgroundColor: d.after ? tones[TYPE_TOKEN[d.after.type]] : 'transparent',
                borderWidth: d.after ? 0 : 1.5, borderStyle: 'dashed', borderColor: colors.muted }} />
              <Text variant="t15" weight="semibold" style={{ flex: 1 }}>{sessionWords(d.after)}</Text>
            </View>
          ))}
        </View>
      ) : (
        <>
          <Text variant="t15" testID={`proposal-text-${m.id}`} style={{ lineHeight: 22 }}>{m.text}</Text>
          {pending && m.diff?.length ? <DiffRows id={m.id} days={m.diff} /> : null}
        </>
      )}

      {card.batch ? (
        <View testID={`proposal-sent-${m.id}`} style={{ gap: 4 }}>
          <WatchStatus state={card.batch.state} at={card.batch.at} />
          {card.batch.state === 'failed' ? (
            <>
              {card.batch.error ? <Text variant="t12" tone="warn">{card.batch.error}</Text> : null}
              <View style={{ flexDirection: 'row', columnGap: 20, flexWrap: 'wrap' }}>
                <Act label="Resend" onPress={() => card.batch?.opId && actions.resend(card.batch.opId)} />
                <Act label="Do it in Plan" onPress={() => actions.inPlan(m)} />
              </View>
              <Text variant="t12" tone="muted">Nothing changed on your watch.</Text>
            </>
          ) : null}
        </View>
      ) : pending && note ? (
        <View style={{ flexDirection: 'row', columnGap: 20, flexWrap: 'wrap' }}>
          <Act label="Save" onPress={() => actions.keep?.(m.id)} />
          <Act label="Not now" onPress={() => actions.decline(m.id)} />
        </View>
      ) : pending ? (
        <>
          {!card.canReview ? <Text variant="t12" tone="muted" testID={`proposal-hint-${m.id}`}>{inPlan.hint}</Text> : null}
          <View style={{ flexDirection: 'row', columnGap: 20, flexWrap: 'wrap' }}>
            {card.canReview
              ? <Act label={n ? `Review ${n} watch change${n === 1 ? '' : 's'}` : m.workout ? 'Review the workout' : 'Review the change'} onPress={() => actions.review(m)} />
              : <Act label={inPlan.label} onPress={() => actions.inPlan(m)} />}
            <Act label="Not now" onPress={() => actions.decline(m.id)} />
          </View>
        </>
      ) : (
        <Text variant="t12" tone="muted" testID={`proposal-status-${m.id}`}>
          {m.status === 'declined' ? 'Not now · nothing changed' : m.status === 'expired' ? 'This proposal expired. Ask again for a new one.'
            : m.partial ? 'Partly done' : m.status === 'done' ? (note ? 'Saved' : 'Done') : m.status === 'failed' ? 'Not made. Nothing changed.' : note ? 'Saving' : 'Being made now'}
        </Text>
      )}
      {!pending && m.tool === 'update_coach_notes' ? <KnowsLink id={m.id} actions={actions} /> : null}
    </View>
  );
}, (a, b) => a.m === b.m && a.actions === b.actions && sameCard(a.card, b.card));

/** What a change made straight away says over its words. */
const madeWords = (m: CoachMessage) => (m.undone ? 'Undone' : m.status === 'running' ? 'Making the change' : m.partial ? 'Partly done'
  : m.status === 'done' ? 'Change made' : m.status === 'failed' ? 'Didn’t go through' : 'Change');

/** A quick reschedule the Coach made straight away (Dec 22): what moved, and Undo while the server offers it. */
const MadeNote = memo(function MadeNote({ m, actions }: { m: CoachMessage; actions: CoachActions }) {
  const { colors } = useTheme();
  const running = m.status === 'running';
  useAnnounce(running ? null : `${madeWords(m)}. ${m.text}`);
  return (
    <View testID={`made-${m.id}`} style={{ alignSelf: 'stretch', gap: 8 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        {running ? <ActivityIndicator size="small" color={colors.muted} /> : null}
        <Text variant="label" accessibilityRole="header" testID={`made-status-${m.id}`}>{madeWords(m)}</Text>
      </View>
      <Text variant="t15" testID={`made-text-${m.id}`} style={{ lineHeight: 22 }}>{m.text}</Text>
      {m.undo && m.status === 'done' && actions.undo
        ? <TextLink label="Undo" chevron={false} testID={`made-undo-${m.id}`} hint="Puts it back where it was" onPress={() => actions.undo?.(m.id)} /> : null}
    </View>
  );
});

const namesOf = (list: string[]) => (list.length ? list.join(', ') : 'Rest');

/** A change's days as the server worked them out (Dec 8): what's there now, struck through, then what will be. */
function DiffRows({ id, days }: { id: string; days: DiffDays }) {
  return (
    <View testID={`proposal-diff-${id}`} style={{ gap: 4 }}>
      {days.map((d) => (
        <View key={d.date} accessible accessibilityLabel={`${d.label}: ${namesOf(d.before)}, becomes ${namesOf(d.after)}`}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 32 }}>
          <Text variant="label" style={{ width: 52 }} maxFontSizeMultiplier={1.5}>{d.label.split(' ').slice(0, 2).join(' ')}</Text>
          <Text variant="t15" tone="muted" style={{ flex: 1, textDecorationLine: 'line-through' }}>{namesOf(d.before)}</Text>
          <Text variant="t15" weight="semibold" style={{ flex: 1 }}>{namesOf(d.after)}</Text>
        </View>
      ))}
    </View>
  );
}

/** A plan Coach doesn't build (Dec 8): the reply above says why; Build it in Plan first, then Ask Claude or ChatGPT. */
const HandoffNote = memo(function HandoffNote({ m, actions }: { m: CoachMessage; actions: CoachActions }) {
  const h = m.handoff;
  if (!h) return null;
  return (
    <View testID={`handoff-${m.id}`} style={{ alignSelf: 'stretch', gap: 8 }}>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        <Button label={h.primary.label} kind="primary" small testID="handoff-plan" onPress={() => actions.handoff?.(m, 'plan_builder')} />
        <Button label={h.secondary.label} small testID="handoff-llm" onPress={() => actions.handoff?.(m, 'llm')} />
      </View>
      {h.secondary.note ? <Text variant="t12" tone="muted" testID={`handoff-note-${m.id}`}>{h.secondary.note}</Text> : null}
    </View>
  );
});

const MemoryNote = memo(function MemoryNote({ m, actions }: { m: CoachMessage; actions: CoachActions }) {
  const onEdit = () => m.memoryId && actions.editMemory(m.memoryId);
  return (
    <View testID={`memory-note-${m.id}`} style={{ flexDirection: 'row', alignItems: 'center', gap: 6, flexWrap: 'wrap', alignSelf: 'flex-start' }}>
      <Icon name="check" tone="muted" />
      <Text variant="t12" tone="muted" style={{ flexShrink: 1 }}>{`Saved to memory: ${m.text}`}</Text>
      <Pressable accessibilityRole="button" accessibilityLabel={`Edit memory: ${m.text}`} onPress={onEdit}
        style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 4 }}>
        <Text variant="t12" weight="semibold" style={{ fontWeight: '600', textDecorationLine: 'underline' }}>Edit</Text>
      </Pressable>
    </View>
  );
});

const CHIP_GAP = 8;

// A chip (a secondary pill) is as wide as its words, and never wider than the row: longer words wrap inside it (no line limit, no ellipsis).
function Chip({ label, onPress, disabled, testID }: { label: string; onPress: () => void; disabled: boolean; testID?: string }) {
  const { colors } = useTheme();
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress} testID={testID ?? `chip-${label}`}
      style={{ minHeight: MIN_TOUCH, maxWidth: '100%', justifyContent: 'center', opacity: disabled ? 0.4 : 1 }}>
      <View style={{ minHeight: 36, paddingHorizontal: 14, paddingVertical: 6, justifyContent: 'center', borderRadius: 999, borderWidth: 1, borderColor: colors.muted }}>
        <Text variant="t15" style={{ flexShrink: 1 }}>{label}</Text>
      </View>
    </Pressable>
  );
}

function Banner({ testID, children, onPress, label }: { testID: string; children: React.ReactNode; onPress?: () => void; label: string }) {
  const { colors } = useTheme();
  const body = (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 12, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, minHeight: MIN_TOUCH }}>
      <Icon name="warning" tone="warn" />
      <View style={{ flex: 1 }}>{children}</View>
    </View>
  );
  return onPress
    ? <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={label} onPress={onPress}>{body}</Pressable>
    : <View testID={testID} accessibilityLiveRegion="polite">{body}</View>;
}

/**
 * The in-content header: the title and More. There is one conversation, so nothing here starts another or clears it (Dec 26).
 */
function Header({ actions, top, mark }: { actions: CoachActions; top: number; mark?: React.ReactNode }) {
  const { colors } = useTheme();
  return (
    <View testID="coach-header" style={{ paddingTop: top + 12, paddingBottom: 12, borderBottomWidth: 1, borderBottomColor: colors.line }}>
      <View style={{ ...READABLE, paddingHorizontal: layout.screenMargin, flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 8, rowGap: 8 }}>
        <View style={{ flexGrow: 1, flexShrink: 1, flexBasis: 96, gap: 2 }}>
          <WithMark mark={mark}><Text variant="t34" accessibilityRole="header">Coach</Text></WithMark>
        </View>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 2, flexShrink: 1, marginLeft: 'auto' }}>
          <IconButton icon="more" label="Conversation options" testID="coach-more" onPress={actions.more} />
        </View>
      </View>
    </View>
  );
}

export function CoachView({ rows, empty, starters, offline, streaming, context, searching, query, onQuery, filter, cards,
  brand, actions: given, loadFailed, authFailure = null, authProvider = null, draft = null, latest = null,
  allowance = null, returned = null, mark = null }: {
  rows: ThreadRow[];
  /** The latest reply's follow-up chips and run feel (model.latestChips), drawn under it; null: none. */
  latest?: { id: string; followups: Followup[]; feelFor: RunFeel | null } | null;
  /** No conversation yet (not a search with no results). */
  empty: boolean;
  starters: string[];
  offline: boolean;
  streaming: boolean;
  context: ContextTag | null;
  searching: boolean;
  query: string;
  onQuery: (q: string) => void;
  filter: ContextTag | null;
  cards: Record<string, CardState>;
  /** false while a sheet is open over the Coach: Send loses its fill. */
  brand: boolean;
  actions: CoachActions;
  /** The thread couldn't load and nothing is cached. */
  loadFailed: string | null;
  /** Signed out, or Garmin needs a new sign-in: said over the thread, cached or not, with its own button; nothing can be sent. */
  authFailure?: Extract<FailureKind, 'signedOut' | 'reconnect'> | null;
  /** With authFailure 'reconnect': the provider the server named. */
  authProvider?: string | null;
  /** Opened from "Ask the coach" in the workout editor: words put in the composer, not sent until the runner sends them. */
  draft?: string | null;
  /** Today's messages: the line over the composer, or the card once the free ones are used. */
  allowance?: Allowance | null;
  /** Beside the title: how long a Pro trial has left, or Pro's badge. */
  mark?: React.ReactNode;
  /** Words that weren't taken because the day's messages are used: back in the composer. */
  returned?: { text: string } | null;
}) {
  const { colors } = useTheme();
  const insets = useContext(SafeAreaInsetsContext);
  const bar = useBottomBar();
  const [text, setText] = useState(draft ?? '');
  useEffect(() => { if (draft) setText(draft); }, [draft]);
  useEffect(() => { if (returned) setText((t) => t || returned.text); }, [returned]);
  const list = useRef<ComponentRef<typeof FlatList<ThreadRow>>>(null);
  const actions = useStableActions(given);
  const pro = usePro();
  const blocked = offline || !!authFailure;
  const canSend = !!text.trim() && !streaming && !blocked;

  // The keyboard: how far it covers this screen, from the screen's bottom edge in the window
  // (measured; until it is, the window's own bottom). The dock is padded by that much.
  const keyboard = useKeyboard();
  const { height: windowHeight } = useWindowDimensions();
  const root = useRef<ComponentRef<typeof View>>(null);
  const [bottom, setBottom] = useState<number | null>(null);
  const measure = useCallback((_e?: LayoutChangeEvent) => {
    root.current?.measureInWindow?.((_x: number, y: number, _w: number, h: number) => { if (typeof h === 'number' && h > 0) setBottom(y + h); });
  }, []);
  const inset = keyboardOverlap(bottom ?? windowHeight, keyboard);
  // The composer grows with each wrapped line, as on the web, then scrolls inside at its cap.
  const [contentH, setContentH] = useState(0);
  // Empty, the box is as tall as its placeholder: the input measures one line, but the
  // placeholder wraps on narrow phones (or with larger text) and its second line was cut off.
  const [placeholderH, setPlaceholderH] = useState(0);
  const placeholder = offline ? 'The coach needs a connection' : 'Move a session, add a one-off, or check your data';
  const composerMin = MIN_TOUCH + 4;
  const composerMax = composerMaxHeight(keyboard.visible && keyboard.screenY > 0 ? Math.min(windowHeight, keyboard.screenY) : windowHeight, composerMin);
  const composerH = composerHeight(text ? contentH : placeholderH, composerMin, composerMax);

  // Stay on the newest message while the runner is there: as replies stream in, and when the
  // keyboard shrinks the list. Scrolling up to read stops it until they're back at the end.
  // Only moving up stops it: while a long thread is laid out, the list also reports a position that is short of the end
  // because the end moved, and taking that for the runner's would leave the Coach open part way up.
  const pinned = useRef(true);
  const lastY = useRef(0);
  // After sending, the end is never past the question just sent: a long reply with a card under it is read from its start
  // (Dec 30). The question starts where the thread ended.
  const asked = useRef<number | null>(null);
  const contentEnd = useRef(0);
  const viewH = useRef(0);
  const toEnd = useCallback(() => {
    if (!pinned.current || searching || filter) return;
    if (asked.current != null && viewH.current > 0 && contentEnd.current - viewH.current > asked.current) {
      // Only ever down to it: they may be further on, reading the card.
      if (lastY.current < asked.current) list.current?.scrollToOffset?.({ offset: asked.current, animated: false });
    } else list.current?.scrollToEnd?.({ animated: false });
  }, [searching, filter]);
  const footerH = useRef(0);   // the chips under the last reply, which go when a message is sent
  const fromHere = () => {
    pinned.current = true;
    asked.current = contentEnd.current > 0 ? Math.max(0, contentEnd.current - 16 - (latest && !streaming && footerH.current ? footerH.current + 16 : 0)) : null;
  };

  // Opened with a question about a run or a session, or a draft: back to the end, where it will be asked.
  useEffect(() => { if (context || draft) { pinned.current = true; toEnd(); } }, [context, draft, toEnd]);

  const submit = (words: string, starter = false) => {
    if (!words.trim() || streaming || blocked) return;
    fromHere();
    actions.send(words, starter);
    if (!starter) setText('');
  };

  const asking = streaming || searching || filter ? null : askingReply(rows);

  const renderRow = ({ item: r }: { item: ThreadRow }) => {
    if (r.kind === 'day') return <Text testID="coach-day" variant="label" accessibilityRole="header" style={{ alignSelf: 'center', paddingVertical: 4 }} numeric>{r.label}</Text>;
    const m = r.m;
    if (m.role === 'user') return <Question m={m} actions={actions} blocked={blocked} />;
    if (m.role === 'assistant') return <Reply m={m} asks={m.id === asking} actions={actions} />;
    if (m.role === 'memory') return <MemoryNote m={m} actions={actions} />;
    if (m.role === 'handoff') return <HandoffNote m={m} actions={actions} />;
    if (m.direct) return <MadeNote m={m} actions={actions} />;
    return <ProposalNote m={m} card={cards[m.id] ?? NO_CARD} actions={actions} />;
  };

  const top = loadFailed && empty ? (
    <View testID="coach-error" style={{ gap: 10 }}>
      <Text variant="t15" weight="semibold" accessibilityRole="header">Couldn’t open the conversation</Text>
      <Text variant="t15" tone="muted">{loadFailed}</Text>
      <Button label="Try again" onPress={actions.retryLoad} style={{ alignSelf: 'flex-start' }} />
    </View>
  ) : empty ? (
    <View testID="coach-empty" style={{ gap: 8, paddingTop: 8 }}>
      {/* The app's words about the coach, not the coach's own. */}
      <Text variant="t15" testID="coach-intro" style={{ lineHeight: 22 }}>Ask about your plan, your runs or how today looks. The coach reads the same numbers as the rest of Daash and proposes changes you can review.</Text>
      <Text variant="t12" tone="muted">{MEDICAL}</Text>
    </View>
  ) : (searching || filter) && !rows.length ? (
    <Text variant="t15" tone="muted" testID="coach-no-results">{searching ? (query.trim() ? 'Nothing in the conversation matches.' : 'Type to search the conversation.') : 'Nothing here yet.'}</Text>
  ) : null;

  // Under the latest reply only (Dec 18): its follow-up chips, then "How did that feel?" for a run review. Not while
  // searching or filtered (the latest reply may not be the one shown last), and nothing tappable while one streams.
  const under = latest && !searching && !filter && !streaming ? latest : null;
  const out = isOut(allowance) && !streaming && !searching && !filter && !loadFailed;
  const left = streaming && isOut(allowance) ? null : leftWords(allowance);
  const chipsUnder = under && !out ? under.followups : [];   // each is a message, and there are none left
  const footer = under || out ? (
    <View testID="coach-followups-under" style={{ gap: 12 }} onLayout={(e: LayoutChangeEvent) => { footerH.current = e.nativeEvent.layout.height; }}>
      {under?.feelFor && actions.saveFeel ? (
        <FeelInput testID="coach-feel" feel={under.feelFor} onSave={(level, note) => actions.saveFeel!(under.id, level, note)} />
      ) : null}
      {chipsUnder.length && actions.followup ? (
        <View testID="coach-followups" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: CHIP_GAP }}>
          {chipsUnder.slice(0, 3).map((f) => (
            <Chip key={f.kind} label={f.text} testID={`followup-${f.kind}`} disabled={blocked} onPress={() => { fromHere(); actions.followup?.(f); }} />
          ))}
        </View>
      ) : null}
      {out && pro?.status === 'free' ? (
        <ProCard testID="coach-out">
          <View style={{ gap: 4 }}>
            <WithMark mark={<ProBadge />}><Text variant="t20" style={{ flexShrink: 1 }}>Keep the conversation going</Text></WithMark>
            <Text variant="t12" tone="text2">{outWords(allowance)}</Text>
          </View>
          <Benefits items={proAdds(pro)} />
          <Text variant="t12" tone="text2">{OUT_STAYS}</Text>
        </ProCard>
      ) : out ? (
        <Card testID="coach-out">
          <Text variant="t15" weight="semibold">{outWords(allowance)}</Text>
          <Text variant="t12" tone="text2">{OUT_STAYS}</Text>
        </Card>
      ) : null}
    </View>
  ) : null;

  const pad = { paddingHorizontal: layout.screenMargin };
  // Starters are for an empty conversation only (design N08), and step aside while the keyboard is up or words are typed.
  const chips = empty && !out && starters.length > 0 && !searching && !keyboard.visible && !text.trim();

  return (
    <View ref={root} testID="coach" onLayout={measure} style={{ flex: 1, backgroundColor: colors.bg }}>
      <Header actions={actions} top={insets?.top ?? 0} mark={mark} />
      {offline ? (
        <View style={{ ...pad, paddingTop: 8 }}>
          <Banner testID="coach-offline" label="Offline">
            <Text variant="t15">Offline · the coach needs a connection. Your plan and runs still work.</Text>
            <Button label="Try again" small onPress={actions.retryLoad} style={{ alignSelf: 'flex-start', marginTop: 6 }} />
          </Banner>
        </View>
      ) : null}
      <FailureBanner failure={authFailure} provider={authProvider} onSignedIn={actions.retryLoad} />
      {searching ? (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, ...pad, paddingTop: 8 }}>
          <View style={{ flex: 1, flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 12, borderRadius: 12, backgroundColor: colors.surface,
            borderWidth: 1, borderColor: colors.line, minHeight: MIN_TOUCH }}>
            <Icon name="search" tone="muted" />
            <TextInput testID="coach-search-input" value={query} onChangeText={onQuery} placeholder="Search the conversation" placeholderTextColor={colors.muted}
              autoFocus accessibilityLabel="Search the conversation" style={{ flex: 1, color: colors.text, fontSize: 15, fontFamily: BODY_FONT, minHeight: MIN_TOUCH }} />
          </View>
          <Button label="Done" small onPress={actions.endSearch} />
        </View>
      ) : null}
      {filter ? (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, ...pad, paddingTop: 8 }}>
          <Text variant="t15" tone="muted" style={{ flex: 1 }} testID="coach-filter">{filter.label}</Text>
          <Button label="Show all" small onPress={actions.clearFilter} />
        </View>
      ) : null}

      <FlatList ref={list} testID="coach-thread" data={rows} keyExtractor={rowKey} renderItem={renderRow}
        ListHeaderComponent={top ?? undefined} ListFooterComponent={footer ?? undefined} style={{ flex: 1 }}
        contentContainerStyle={{ ...READABLE, ...pad, paddingVertical: 16, gap: 16 }}
        keyboardDismissMode="interactive" keyboardShouldPersistTaps="handled"
        // Every row at once (the server sends at most 100): the end is then known, so the Coach opens on the latest message.
        initialNumToRender={Math.max(20, rows.length)} windowSize={11} removeClippedSubviews={false}
        onContentSizeChange={(_w: number, h: number) => { contentEnd.current = h; toEnd(); }}
        onLayout={(e: LayoutChangeEvent) => { viewH.current = e.nativeEvent.layout.height; toEnd(); }}
        onScroll={(e) => {
          const { contentOffset, contentSize, layoutMeasurement } = e.nativeEvent;
          const atEnd = contentOffset.y + layoutMeasurement.height >= contentSize.height - 48;
          if (atEnd) {
            pinned.current = true;
            if (asked.current != null && contentOffset.y > asked.current + 1) asked.current = null;   // they went on to the end: follow it again
          }
          else if (contentOffset.y < lastY.current) pinned.current = false;
          lastY.current = contentOffset.y;
        }}
        scrollEventThrottle={64} />

      <View testID="coach-dock" style={{ backgroundColor: colors.bg, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 10,
        paddingBottom: inset ? inset + 8 : 10 + bar, gap: 8 }}>
        {chips ? (
          <ScrollView testID="coach-chips" keyboardShouldPersistTaps="handled" style={{ flexGrow: 0 }}
            contentContainerStyle={{ ...READABLE, flexDirection: 'row', flexWrap: 'wrap', gap: CHIP_GAP, ...pad }}>
            {starters.map((s) => <Chip key={s} label={s} disabled={streaming || blocked} onPress={() => submit(s, true)} />)}
          </ScrollView>
        ) : null}
        {context ? (
          <View style={{ ...READABLE, flexDirection: 'row', alignItems: 'center', gap: 4, ...pad }}>
            <View style={{ flexShrink: 1 }}><Tag tag={context} /></View>
            <Pressable accessibilityRole="button" accessibilityLabel={`Remove ${context.label}`} testID="context-remove" onPress={actions.removeContext}
              style={{ width: MIN_TOUCH, height: MIN_TOUCH, alignItems: 'center', justifyContent: 'center' }}>
              <Icon name="close" tone="muted" />
            </Pressable>
          </View>
        ) : null}
        {left ? (
          <View style={{ ...READABLE, ...pad, flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 12 }}>
            <Text testID="coach-left" variant="t12" tone="text2" numeric>{left}</Text>
            {pro?.status === 'free' && actions.seePro ? <TextLink testID="coach-see-pro" size={12} chevron={false} label="See Pro" onPress={actions.seePro} style={{ marginVertical: -8 }} /> : null}
          </View>
        ) : null}
        <View style={{ ...READABLE, flexDirection: 'row', alignItems: 'flex-end', gap: 8, ...pad }}>
          <View style={{ flex: 1 }}>
            {/* The placeholder laid out unseen at the box's width, only to measure how tall it wraps. */}
            <RNText testID="composer-placeholder-measure" accessible={false} importantForAccessibility="no-hide-descendants" pointerEvents="none"
              onLayout={(e) => setPlaceholderH(e.nativeEvent.layout.height)}
              style={{ position: 'absolute', left: 0, right: 0, top: 0, opacity: 0, fontSize: 15, fontFamily: BODY_FONT, paddingHorizontal: 15, paddingTop: 13, paddingBottom: 13 }}>
              {placeholder}
            </RNText>
            <TextInput testID="composer" value={text} onChangeText={setText} multiline autoFocus={draft ? true : undefined}
              onContentSizeChange={(e) => setContentH(e.nativeEvent.contentSize.height)} scrollEnabled={composerH >= composerMax}
              placeholder={placeholder} placeholderTextColor={colors.muted}
              accessibilityLabel="Message the coach"
              style={{ color: colors.text, fontSize: 15, fontFamily: BODY_FONT, paddingHorizontal: 14, paddingTop: 12, paddingBottom: 12, height: composerH, textAlignVertical: 'top',
                borderRadius: 16, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line }} />
          </View>
          {/* Send is the screen's main action (the inverse pill), filled at rest; with nothing to send it says so and does nothing.
              Stop takes its place while a reply streams. Offline or signed out, nothing can be sent: no fill. */}
          {streaming ? (
            <Button label="Stop" testID="coach-stop" accessibilityLabel="Stop" kind="inverse" brand={brand} small onPress={actions.stop}
              style={{ borderRadius: 999 }} />
          ) : (
            <Button label="Send" testID="coach-send" accessibilityLabel="Send" kind="inverse" brand={brand} small disabled={blocked || undefined}
              accessibilityState={{ disabled: !canSend }} onPress={() => submit(text)} style={{ borderRadius: 999 }} />
          )}
        </View>
      </View>
    </View>
  );
}
