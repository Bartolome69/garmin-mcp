// What a send put on the watch (milestone 14): the screen a send ends on lists the
// workouts that were sent, each with its own date and its watch status (the watch icon
// and "On your watch · 07:02", or where it is on the way there), instead of one sentence
// over empty space. Used by onboarding's landing screen (week 1) and by the New week
// screen once its changes are confirmed.
//
// The status is the one every other screen shows for that session (ui/session/WatchStatus,
// from the queue's own state), so the same send reads the same everywhere. Each row is
// one element for a screen reader, and says all of it.
import { View } from 'react-native';

import { DAYS, shortDate, weekday } from '../../domain/format';
import { useTheme } from '../../theme/ThemeProvider';
import { TYPE_TOKEN } from '../../ui/session/types';
import { WatchStatus, watchWords } from '../../ui/session/WatchStatus';
import { Text } from '../../ui/Text';
import type { SessionType, WatchState } from '../today/model';
import { opWatch, type WatchOp } from './queue';
import { tones } from '../../theme/calm';

export type SentRow = {
  id: string;
  /** The session's own date (YYYY-MM-DD), printed as "Mon 7 Dec". */
  date: string;
  /** Null for a rest day or a session taken off the watch: a dashed bar, as elsewhere. */
  type: SessionType | null;
  title: string;
  /** "Easy · 8 km · 5:10–5:20" */
  sub: string | null;
  state: WatchState;
  /** When the watch got it ("07:02"), once it has. */
  at: string | null;
};

/** "Mon 7 Dec", from the date itself. */
export const dayDate = (iso: string): string => `${DAYS[weekday(iso)]} ${shortDate(iso)}`;

/** A confirmed batch as rows, in date order: what each operation put on (or took off) the watch. */
export function opRows(ops: WatchOp[]): SentRow[] {
  return [...ops].sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0)).map((o) => {
    const off = o.kind === 'remove';
    const s = off ? o.before : o.after;
    return {
      id: o.id, date: o.date, type: off ? null : s?.type ?? null,
      title: off ? `${o.what}, off your watch` : s?.title ?? o.withWhat ?? o.what,
      sub: off ? null : s?.sub ?? null,
      ...opWatch(o),
    };
  });
}

export const rowWords = (r: SentRow): string => [dayDate(r.date), r.title, r.sub?.replace('–', ' to '), watchWords(r.state, r.at)].filter(Boolean).join(', ');

export function SentList({ rows, kicker, testID = 'sent-list' }: { rows: SentRow[]; kicker: string; testID?: string }) {
  const { colors } = useTheme();
  if (!rows.length) return null;
  return (
    <View testID={testID} style={{ borderRadius: 12, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 14, paddingVertical: 6 }}>
      <Text variant="label" accessibilityRole="header" tone="muted" style={{ paddingVertical: 6 }}>{kicker}</Text>
      {rows.map((r, i) => (
        <View key={r.id} testID={`sent-${r.id}`} accessible accessibilityLabel={rowWords(r)}
          style={{ flexDirection: 'row', gap: 12, paddingVertical: 10, borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
          <View style={{ width: 4, alignSelf: 'stretch', borderRadius: 2,
            backgroundColor: r.type && r.type !== 'rest' ? tones[TYPE_TOKEN[r.type]] : 'transparent',
            borderWidth: r.type && r.type !== 'rest' ? 0 : 1.5, borderStyle: 'dashed', borderColor: colors.muted }} />
          <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
            <Text testID={`sent-date-${r.id}`} variant="t12" tone="muted" numeric>{dayDate(r.date)}</Text>
            <Text variant="t15" weight="semibold" numeric>{r.title}</Text>
            {r.sub ? <Text variant="t12" tone="muted" numeric>{r.sub}</Text> : null}
            <WatchStatus state={r.state} at={r.at} />
          </View>
        </View>
      ))}
    </View>
  );
}
