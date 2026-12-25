// "Planned and run" as a table, under the chart in the same card: a mark column, the same marks as over the
// chart's bars (a green check for a rep in its target, an amber "!" for a step short of it, each named
// "Rep 4, short of target"; nothing for a step that is not a rep), the step's name with its
// distance under it, its target, the pace (bold, amber when the pace missed) and the heart rate
// (amber when it ran over). Never red, and never colour alone: the mark and the row's spoken words
// say it (how far off, from the server's miss_text). Recoveries and laps the plan never asked for are
// small rows. A value the run doesn't have is "—"; the heart-rate column goes when the run has none.
import type { ReactNode } from 'react';
import { Pressable, View, type ViewStyle } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Icon } from '../../ui/Icon';
import { Mark, MARK_WORDS, type MarkName } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { bpm, perUnit, shown } from './format';
import type { Row, RunDetail } from './model';

const COL = { step: 1.5, target: 1.15, pace: 0.75, hr: 0.5 } as const;
const MARK = 16;
const NOT_RUN = 'Not run';
const IS_REP = new Set(['interval', 'strides']);

/** An easy run's own miss is a heart rate over its target, so it is never called short of it. */
const missWord = (r: Row) => (!r.rep && r.miss === 'high' ? 'over target' : 'short of target');

/** What a screen reader says for a row: every cell, and an off-target rep says how far off. */
export function rowWords(r: Row, paceUnit: string | undefined, hasHr: boolean): string {
  const unit = perUnit(paceUnit);
  if (r.compact) {
    return [r.label, r.kind === 'extra' ? r.note : r.amount, r.duration, r.pace ? `${r.pace} ${unit}` : null, hasHr && r.hr ? `${r.hr} bpm` : null].filter(Boolean).join(', ');
  }
  const notRun = r.note === NOT_RUN && !r.pace;
  return [r.label, notRun ? NOT_RUN : r.amount ?? r.note, r.target ? `target ${r.target}` : null,
    r.pace ? `pace ${r.pace} ${unit}` : null, hasHr && r.hr ? `${r.hr} bpm` : null,
    r.soft ? `${missWord(r)}${r.miss_text ? `: ${r.miss_text}` : ''}` : null].filter(Boolean).join(', ');
}

/** The row's mark, the same as over the chart's bars: "!" (amber) for any step short of its target, a check (green) for a rep run inside it, else none. */
export function rowMark(r: Row): MarkName | null {
  if (r.compact || !r.pace) return null;
  if (r.soft) return 'bang';
  return IS_REP.has(r.kind) && r.target ? 'check' : null;
}

/** What a row's mark says on its own: "Rep 4, short of target". */
export const markLabel = (r: Row, mark: MarkName) => `${r.label}, ${mark === 'check' ? 'in target' : missWord(r)}`;

type RowProps = { r: Row; d: RunDetail; hasHr: boolean; onOpen?: (id: string) => void };

/** A row's box: a button when the step was recorded as a run of its own, which it opens. */
function RowBox({ r, d, hasHr, onOpen, testID, style, children }: RowProps & { testID: string; style: ViewStyle; children: ReactNode }) {
  const id = r.activity_id;
  const words = rowWords(r, d.pace_unit, hasHr);
  if (!id || !onOpen) return <View testID={testID} accessible accessibilityLabel={words} style={style}>{children}</View>;
  return (
    <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={words} accessibilityHint="Opens this run"
      onPress={() => onOpen(id)} style={({ pressed }) => [style, { minHeight: 48 }, pressed && { opacity: 0.6 }]}>{children}</Pressable>
  );
}

function CompactRow({ r, d, hasHr, onOpen }: RowProps) {
  const { colors } = useTheme();
  const what = r.kind === 'extra' ? r.note : r.amount;
  const figures = [r.duration, r.pace ? `${r.pace} ${d.pace_unit ?? '/km'}` : null, hasHr && r.hr ? bpm(r.hr) : null].filter(Boolean).join(' · ');
  return (
    <RowBox r={r} d={d} hasHr={hasHr} onOpen={onOpen} testID={`step-${r.kind}`}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 6, paddingLeft: MARK + 6, borderTopWidth: 1, borderTopColor: colors.line }}>
      <Text variant="t12" tone="muted" style={{ flex: 1 }}>{what ? `${r.label} · ${what}` : r.label}</Text>
      {figures ? <Text variant="t12" tone="muted" numeric style={{ flexShrink: 1, textAlign: 'right' }}>{figures}</Text> : null}
      {r.activity_id && onOpen ? <Icon name="chevronRight" size={14} tone="muted" /> : null}
    </RowBox>
  );
}

function StepRow({ r, d, hasHr, onOpen }: RowProps) {
  const { colors } = useTheme();
  const notRun = r.note === NOT_RUN && !r.pace;
  const mark = rowMark(r);
  // Pace is amber when the pace missed, the heart-rate cell when the heart rate ran over.
  const paceTone = r.soft && r.miss !== 'high' ? 'warn' : notRun ? 'muted' : 'text';
  const hrTone = r.miss === 'high' ? 'warn' : notRun ? 'muted' : 'text2';
  const sub = notRun ? NOT_RUN : r.amount ?? r.note;
  const rep = IS_REP.has(r.kind);
  const name = <Text variant="t15" weight={rep ? 'semibold' : undefined} tone={notRun ? 'muted' : 'text'}>{r.label}</Text>;
  return (
    <RowBox r={r} d={d} hasHr={hasHr} onOpen={onOpen} testID={`step-${r.label}`}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 10, borderTopWidth: 1, borderTopColor: colors.line }}>
      <View style={{ flex: COL.step, flexDirection: 'row', gap: 6, alignItems: 'flex-start' }}>
        <View testID={mark ? `mark-${r.label}` : undefined} style={{ width: MARK, paddingTop: 3 }}>
          {mark ? <Mark mark={mark} tone={mark === 'check' ? 'good' : 'warn'} label={markLabel(r, mark)} /> : null}
        </View>
        <View style={{ flex: 1, gap: 2 }}>
          {r.activity_id && onOpen ? (
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 2 }}>{name}<Icon name="chevronRight" size={14} tone="muted" /></View>
          ) : name}
          {sub ? <Text variant="t12" tone="muted" numeric>{sub}</Text> : null}
        </View>
      </View>
      <Text variant="t12" tone={r.target ? (notRun ? 'muted' : 'text2') : 'muted'} numeric style={{ flex: COL.target }}>{r.target ?? 'no target'}</Text>
      <Text variant="t15" weight="semibold" tone={paceTone} numeric style={{ flex: COL.pace, textAlign: 'right' }}>{shown(r.pace)}</Text>
      {hasHr ? <Text variant="t12" tone={hrTone} numeric style={{ flex: COL.hr, textAlign: 'right' }}>{bpm(r.hr)}</Text> : null}
    </RowBox>
  );
}

/** The key under the table: "✓ in target · ! short of target", whenever the table has a mark. A run without reps
 * has a row or two and its status line above already says On target, so only a miss is named there. */
export function legendMarks(rows: Row[]): MarkName[] {
  if (!rows.some((r) => r.rep)) return rows.some((r) => rowMark(r) === 'bang') ? ['bang'] : [];
  return rows.some((r) => rowMark(r) != null) ? ['check', 'bang'] : [];
}

const LEGEND_WORDS: Record<MarkName, string> = { check: 'in target', up: MARK_WORDS.up, down: MARK_WORDS.down, bang: 'short of target' };

export function StepTable({ d, rows, onOpen }: { d: RunDetail; rows: Row[]; onOpen?: (id: string) => void }) {
  const hasHr = d.has_hr !== false;
  const legend = legendMarks(rows);
  const missed = rows.filter((r) => rowMark(r) === 'bang').map(missWord);
  const words = (m: MarkName) => (m === 'bang' && missed.length && missed.every((w) => w === 'over target') ? 'over target' : LEGEND_WORDS[m]);
  return (
    <View testID="steps" style={{ gap: 0 }}>
      <View style={{ flexDirection: 'row', gap: 8, paddingBottom: 8 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
        <Text variant="t12" tone="muted" style={{ flex: COL.step }}>Step</Text>
        <Text variant="t12" tone="muted" style={{ flex: COL.target }}>Target</Text>
        <Text variant="t12" tone="muted" style={{ flex: COL.pace, textAlign: 'right' }}>Pace</Text>
        {hasHr ? <Text variant="t12" tone="muted" style={{ flex: COL.hr, textAlign: 'right' }}>HR</Text> : null}
      </View>
      {rows.map((r, i) => {
        const key = `${i}:${r.label}`;
        return r.compact ? <CompactRow key={key} r={r} d={d} hasHr={hasHr} onOpen={onOpen} /> : <StepRow key={key} r={r} d={d} hasHr={hasHr} onOpen={onOpen} />;
      })}
      {legend.length ? (
        // Read too: a screen reader hears the key once, after the rows (each row also says its own miss).
        <View testID="steps-legend" accessible accessibilityLabel={`Key: ${legend.map(words).join(', ')}`}
          style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 16, rowGap: 6, paddingTop: 12 }}>
          {legend.map((m) => (
            <View key={m} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <Mark mark={m} tone={m === 'check' ? 'good' : 'warn'} />
              <Text variant="t12" tone="muted">{words(m)}</Text>
            </View>
          ))}
        </View>
      ) : null}
      {d.alignment?.note ? <Text testID="alignment-note" variant="t12" tone="muted" style={{ paddingTop: 8 }}>{d.alignment.note}</Text> : null}
    </View>
  );
}
