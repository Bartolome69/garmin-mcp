import { Redirect, useIsFocused, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useRef } from 'react';
import { Linking } from 'react-native';

import { track } from '../../../analytics/analytics';
import { validate } from '../../../domain/workout';

import { useCoach } from '../../../features/coach/CoachProvider';
import { CoachView, type CardState } from '../../../features/coach/CoachView';
import { contextFrom, filterByTag, handoffRoute, hhmm, inPlanFor, latestChips, searchThread, tagKey, threadRows, withLinks, type CoachMessage } from '../../../features/coach/model';
import type { WatchOp } from '../../../features/watch/queue';
import { useWatch } from '../../../features/watch/WatchProvider';
import { useFlags } from '../../../flags/FlagsProvider';
import { useScreenReader } from '../../../ui/motion';
import { Text } from '../../../ui/Text';
import { Toast } from '../../../ui/Toast';

/** How long the Coach's quiet toast stays (with a screen reader on it stays until the screen is left). */
export const COACH_TOAST_MS = 3000;

/** One state for a proposal's watch operations: a failure first, then sending, then on the watch once every one is. */
function batchState(ops: WatchOp[]): CardState['batch'] {
  if (!ops.length) return null;
  const failed = ops.find((o) => o.state === 'failed');
  if (failed) return { state: 'failed', at: null, error: failed.error, opId: failed.id };
  if (ops.some((o) => o.state === 'sending')) return { state: 'sending', at: null, error: null, opId: null };
  if (ops.every((o) => o.state === 'on_watch')) {
    const at = Math.max(...ops.map((o) => o.onWatchAt ?? 0));
    return { state: 'on_watch', at: at ? hhmm(at) : null, error: null, opId: null };
  }
  return { state: 'changed_pending_sync', at: null, error: null, opId: null };
}

// The Coach (build prompt, section 5.10). Only reachable with coach_enabled; the tab is hidden otherwise.
export default function CoachScreen() {
  const { flags } = useFlags();
  const coach = useCoach();
  const watch = useWatch();
  const router = useRouter();
  const focused = useIsFocused();
  const params = useLocalSearchParams<{ about?: string; run?: string; session?: string; label?: string; draft?: string; entry?: string }>();
  const resolving = useRef(new Set<string>());
  const screenReader = useScreenReader();
  useEffect(() => {
    if (!coach.toast || screenReader) return;
    const t = setTimeout(coach.dismissToast, COACH_TOAST_MS);
    return () => clearTimeout(t);
  }, [coach.toast, screenReader]); // eslint-disable-line react-hooks/exhaustive-deps
  // Leaving the Coach takes the toast with it.
  useEffect(() => { if (!focused && coach.toast) coach.dismissToast(); }, [focused]); // eslint-disable-line react-hooks/exhaustive-deps

  // coach_opened (Dec 4): the Coach came into view, once per visit. `entry` says which screen's Ask the
  // coach brought the runner here; none means the tab bar. Counted with a known word only, never what
  // was asked, and the param is cleared so the next visit from the tab isn't counted as that screen.
  useEffect(() => {
    if (!focused || !flags.coach_enabled) return;
    const entry = params.entry === 'today' || params.entry === 'plan' || params.entry === 'run' ? params.entry : 'tab';
    track('coach_opened', { entry });
    if (params.entry) router.setParams({ entry: undefined as unknown as string });
  }, [focused]); // eslint-disable-line react-hooks/exhaustive-deps

  // A message is waiting for the runner's yes to the Coach using its AI (Dec 20): the question opens over the thread.
  useEffect(() => {
    if (focused && coach.consentAsked) router.push('/coach/consent');
  }, [coach.consentAsked, focused]); // eslint-disable-line react-hooks/exhaustive-deps

  // Opened from Today, a run or a session: the next question carries that tag.
  const paramKey = [params.about, params.run, params.session, params.label].join('|');
  const lastKey = useRef('');
  useEffect(() => {
    if (paramKey === lastKey.current) return;
    lastKey.current = paramKey;
    const tag = contextFrom(params);
    if (tag) coach.setContext(tag);
  }, [paramKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // A proposal the server described is staged on the phone, so its card shows the changed days.
  useEffect(() => {
    for (const m of coach.messages) {
      if (m.role !== 'action' || m.status !== 'pending' || m.proposalId || resolving.current.has(m.id)) continue;
      if (m.proposal) { watch.stage(m.proposal); coach.linkProposal(m.id, m.proposal.id); continue; }
      if (!m.request) continue;
      resolving.current.add(m.id);
      watch.propose(m.request).then((p) => coach.linkProposal(m.id, p.id)).catch(() => {}).finally(() => resolving.current.delete(m.id));
    }
  }, [coach.messages]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!flags.coach_enabled) return <Redirect href="/today" />;

  const cards: Record<string, CardState> = {};
  for (const m of coach.messages) {
    if (m.role !== 'action') continue;
    const batch = m.proposalId ? batchState(watch.ops.filter((o) => o.batch.startsWith(`${m.proposalId}@`))) : null;
    // A workout the Coach made opens in the workout editor (when it is a valid daash.workout.v1); the app never reads its words.
    const canReview = !!(m.proposal || m.request || (m.workout && validate(m.workout).length === 0));
    cards[m.id] = { proposal: (m.proposalId ? watch.draft(m.proposalId) : null) ?? m.proposal ?? null, canReview, batch };
  }

  // Each reply with its plain links (the server's, else the run or session its question was about).
  let shown: CoachMessage[] = withLinks(coach.messages);
  if (coach.filter) shown = filterByTag(shown, tagKey(coach.filter));
  const searching = coach.searching;
  if (searching) shown = searchThread(shown, coach.query);
  const now = Date.now();
  const rows = threadRows(shown, now, coach.showEarlier || searching || !!coach.filter);

  const review = async (m: CoachMessage) => {
    if (m.workout && !m.proposal && !m.request) { router.push({ pathname: '/plan/builder', params: { coach: m.id } }); return; }
    let p = m.proposalId ? watch.draft(m.proposalId) : null;
    try {
      if (!p && m.proposal) { watch.stage(m.proposal); p = m.proposal; }
      if (!p && m.request) p = await watch.propose(m.request);
    } catch { p = null; }
    if (!p) { router.push('/plan'); return; }
    coach.linkProposal(m.id, p.id);
    router.push({ pathname: '/coach/new-week', params: { id: p.id } });
  };

  return (
    <>
      <CoachView
        rows={rows}
        latest={latestChips(coach.messages)}
        empty={!coach.messages.length}
        starters={coach.starters}
        offline={coach.failure === 'offline'}
        streaming={coach.streaming}
        context={coach.context}
        searching={searching}
        query={coach.query}
        onQuery={coach.setQuery}
        filter={coach.filter}
        cards={cards}
        brand={focused}
        draft={params.draft ?? null}
        loadFailed={coach.loaded && coach.failure === 'server' ? coach.error ?? 'Daash didn’t answer. Try again in a moment.' : null}
        authFailure={coach.failure === 'signedOut' || coach.failure === 'reconnect' ? coach.failure : null}
        authProvider={coach.provider}
        actions={{
          send: (text, starter) => { coach.send(text, { starter }); },
          sendAgain: (id) => { coach.sendAgain(id); },
          // A follow-up chip (Dec 18): an ordinary message, tagged starter with its kind. It counts toward the day's messages like any other.
          followup: (f) => { coach.send(f.text, { starter: true, followup: f.kind, context: null }); },
          saveFeel: (id, level, note) => coach.saveFeel(id, level, note),
          stop: () => { coach.stop(); },
          retry: (replyId) => {
            const i = coach.messages.findIndex((m) => m.id === replyId);
            const q = [...coach.messages.slice(0, i)].reverse().find((m) => m.role === 'user');
            if (q) coach.send(q.text, { context: q.context ?? null });
          },
          removeContext: () => coach.setContext(null),
          feedback: (id, v) => { coach.feedback(id, v); },
          whyDown: (id) => router.push({ pathname: '/coach/why', params: { id } }),
          review: (m) => { review(m); },
          decline: (id) => { coach.decline(id); },
          keep: (id) => { coach.keep(id); },
          inPlan: (m) => router.push(inPlanFor(m.tool).href),
          resend: (opId) => watch.resend(opId),
          showEarlier: () => coach.setShowEarlier(true),
          // A line saved from the chat is in What the coach knows, with Forget beside it.
          editMemory: () => router.push('/you/memory'),
          retryLoad: () => { coach.refresh(); },
          endSearch: () => { coach.setSearching(false); coach.setQuery(''); },
          clearFilter: () => coach.setFilter(null),
          // Run detail and Session detail live in the Plan stack: the link pushes across tabs.
          openLink: (l) => router.push(l.kind === 'run' ? { pathname: '/plan/run/[id]', params: { id: l.id } } : { pathname: '/plan/session/[id]', params: { id: l.id } }),
          newConversation: () => router.push('/coach/clear'),
          more: () => router.push('/coach/menu'),
          // A plan Coach doesn't build (Dec 8): counted on the server, then the builder or their assistant.
          handoff: (m, target) => {
            if (!m.handoff) return;
            coach.handoff(m.id, target);
            if (target === 'plan_builder') router.push(handoffRoute(m.handoff));
            else Linking.openURL(m.handoff.secondary.url).catch(() => {});
          },
        }}
      />
      {coach.toast ? (
        <Toast testID="coach-toast" padded>
          <Text variant="t15" tone="text2">{coach.toast}</Text>
        </Toast>
      ) : null}
    </>
  );
}
