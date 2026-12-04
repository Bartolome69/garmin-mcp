// What the coach knows (Dec 5), on You with the Coach on: the short lines the runner agreed to keep,
// from the Coach (each through its Save card) or from Claude on the Daash connector. The server keeps
// them (GET /app/api/chat/memory) and puts them in every Coach answer ahead of Garmin's estimates.
// Each line has Forget. Nothing here is a number the app computes with. Apart from Coach memory
// (memory.ts), which stays on the phone.
import { useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { SectionLabel } from '../../ui/SectionLabel';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import type { KnownLine } from './api';
import { CoachApiContext, defaultCoachApi } from './source';

export const KNOWS_EMPTY = 'Nothing yet. When you tell the coach something worth keeping, like a goal time or a pace you trust, it asks before saving it here.';
export const KNOWS_NOTE = 'The coach reads these before every answer, ahead of Garmin’s estimates.';

/** The lines, loaded when `active` (You in focus with the Coach on); null until the first answer. */
export function useKnown(active: boolean) {
  const given = useContext(CoachApiContext);
  const api = useMemo(() => given ?? defaultCoachApi(), [given]);
  const [lines, setLines] = useState<KnownLine[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!active || !api.knows) return;
    let live = true;
    api.knows().then((a) => { if (live) { setLines(a.lines); setFailed(false); } }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [active, api]);
  const forget = useCallback(async (id: string) => {
    if (!api.forgetLine) return;
    const before = lines;
    setLines((l) => (l ?? []).filter((x) => x.id !== id));
    try { setLines((await api.forgetLine(id)).lines); } catch { setLines(before); setFailed(true); }
  }, [api, lines]);
  return { lines, failed, forget, available: !!api.knows };
}

export function KnowsView({ lines, failed, onForget }: { lines: KnownLine[] | null; failed: boolean; onForget: (id: string) => void }) {
  const { colors } = useTheme();
  return (
    <View testID="you-knows" style={{ gap: 8 }}>
      <View style={{ paddingHorizontal: 4 }}><SectionLabel>What the coach knows</SectionLabel></View>
      <View style={{ backgroundColor: colors.surface, borderRadius: layout.cardRadius, paddingHorizontal: layout.cardPadding, paddingVertical: 4 }}>
        {lines?.length ? lines.map((l, i) => (
          <View key={l.id} testID={`known-${l.id}`}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 56, paddingVertical: 6, borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
            <Text variant="t15" style={{ flex: 1, minWidth: 0 }}>{l.text}</Text>
            <TextLink label="Forget" chevron={false} testID={`known-forget-${l.id}`} hint={`Forget “${l.text}”`} onPress={() => onForget(l.id)} />
          </View>
        )) : (
          <Text testID="you-knows-empty" variant="t15" tone="text2" style={{ paddingVertical: 12 }}>
            {lines ? KNOWS_EMPTY : failed ? 'Couldn’t load this just now. Open You again to retry.' : 'Loading what the coach knows.'}
          </Text>
        )}
      </View>
      {lines?.length ? <Text variant="t12" tone="muted" style={{ paddingHorizontal: 4 }}>{KNOWS_NOTE}</Text> : null}
      {failed && lines ? <Text variant="t12" tone="warn" style={{ paddingHorizontal: 4 }}>That didn’t go through. Try again in a moment.</Text> : null}
    </View>
  );
}
