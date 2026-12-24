// The Change sheet (matching version 2, the web week's changeSheet): how a run counted, changed from its row's
// "· Change". ?id= a session (its run counts as another session, as an extra run, or goes back as it was; a partial
// chooses again what to do with the rest, or chooses for the first time) or an extra run (which session it was).
// Each choice goes straight to the server, which keeps what it replaced, so Undo walks it back.
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { ApiError, SERVER_TROUBLE } from '../../../api/errors';
import { applyMatch, type MatchAction } from '../../../features/plan/matchApi';
import { usePlan } from '../../../features/plan/PlanProvider';
import { Button } from '../../../ui/Button';
import { Text } from '../../../ui/Text';

type Choice = { label: string; action: MatchAction };

export default function ChangeSheet() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const plan = usePlan();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const vm = plan.shown;
  const week = vm?.weeks.find((w) => w.days.some((d) => d.sessions.some((s) => s.id === id) || (d.extras ?? []).some((x) => x.id === id)));
  const session = week?.days.flatMap((d) => d.sessions).find((s) => s.id === id) ?? null;
  const extra = week?.days.flatMap((d) => d.extras ?? []).find((x) => x.id === id) ?? null;
  if (!week || (!session && !extra)) {
    return <View testID="change-missing" style={{ padding: 20 }}><Text variant="t15" tone="muted">This run isn’t in your plan any more.</Text></View>;
  }
  const aid = session?.matchAid ?? extra?.matchAid ?? null;
  const sid = session?.scheduleId ?? null;
  const choices: Choice[] = [];
  let title = 'Change how this run counted';
  let sub: string | null = null;
  let pickHeading: string | null = 'Count it as another session';
  if (extra?.question && aid) {
    title = extra.question.text;
    pickHeading = null;
    for (const o of extra.question.options) choices.push({ label: o.label, action: { kind: 'session', aid, scheduleId: o.scheduleId } });
    choices.push({ label: 'Extra run', action: { kind: 'extra', aid } });
  } else if (session?.followup && session.followup.scheduleId != null) {
    const f = session.followup;
    const at = f.scheduleId!;
    title = 'The rest of this run';
    sub = f.text;
    pickHeading = null;
    choices.push({ label: 'Leave it', action: { kind: 'partial', choice: 'leave', scheduleId: at } });
    choices.push({ label: f.add, action: { kind: 'partial', choice: 'add', scheduleId: at } });
    choices.push({ label: 'Skip the rest', action: { kind: 'partial', choice: 'skip', scheduleId: at } });
  } else if (aid) {
    if (session?.decided && sid != null) {
      choices.push({ label: session.decided === 'add' ? 'Take the added km back off, and choose again' : 'Choose again what to do with the rest',
        action: { kind: 'partial', choice: 'reopen', scheduleId: sid } });
    }
  }
  // A session saved as several recordings: any but its longest can be taken out on its own (the web's changeSheet).
  if (session && aid) {
    for (const p of session.matchParts ?? []) choices.push({ label: p.label, action: { kind: 'extra', aid: p.aid } });
  }
  const picks = !pickHeading || !aid ? [] : (week.pick ?? []).filter((p) => p.scheduleId !== sid);
  const tail: Choice[] = pickHeading && aid ? [
    ...(sid != null ? [{ label: 'Mark as an extra run', action: { kind: 'extra', aid } as MatchAction }] : []),
    { label: 'Undo how it was counted', action: { kind: 'undo', aid } },
  ] : [];

  const run = async (a: MatchAction) => {
    setBusy(true);
    setError(null);
    try {
      await applyMatch(a);
      router.back();
    } catch (e) {
      setBusy(false);
      setError(e instanceof ApiError && e.message ? e.message : SERVER_TROUBLE);
    }
  };
  const button = (c: Choice, key: string) => (
    <Button key={key} label={c.label} disabled={busy} onPress={() => run(c.action)}
      testID={`change-${key}`} />
  );
  return (
    <View testID="change-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">{title}</Text>
      {sub ? <Text variant="t15" tone="text2">{sub}</Text> : null}
      <View style={{ gap: 8 }}>
        {choices.map((c, i) => button(c, `c${i}`))}
        {picks.length ? <Text variant="t12" tone="muted" style={{ marginTop: 4 }}>{pickHeading}</Text> : null}
        {picks.map((p) => button({ label: p.label, action: { kind: 'session', aid: aid!, scheduleId: p.scheduleId } }, `p${p.scheduleId}`))}
        {tail.map((c, i) => button(c, `t${i}`))}
      </View>
      {error ? <Text testID="change-error" variant="t12" tone="warn">{error}</Text> : null}
      <Button label="Cancel" onPress={() => router.back()} disabled={busy} />
    </View>
  );
}
