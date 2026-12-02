// "Planned and run" as a table: a coloured marker, the step's name and amount, its target, the pace
// and the heart rate it was run at. A rep that missed its target is amber, with the miss in words
// and a warning icon beside it (colour is never the only signal), never red. Recoveries and laps the
// plan never asked for are small rows (duration, pace, heart rate). A value the run doesn't have is
// "—"; the heart-rate column is left out when the run has none.
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import { rowToken } from './colour';
import { bpm, perUnit, shown } from './format';
import type { Row, RunDetail } from './model';

const COL = { step: 1.7, target: 1.05, pace: 0.8, hr: 0.6 } as const;
const NOT_RUN = 'Not run';

/** What a screen reader says for a row: every cell, and an off-target rep says how far off. */
export function rowWords(r: Row, paceUnit: string | undefined, hasHr: boolean): string {
  const unit = perUnit(paceUnit);
  if (r.compact) {
    return [r.label, r.kind === 'extra' ? r.note : r.amount, r.duration, r.pace ? `${r.pace} ${unit}` : null, hasHr && r.hr ? `${r.hr} bpm` : null].filter(Boolean).join(', ');
  }
  const notRun = r.note === NOT_RUN && !r.pace;
  return [r.label, notRun ? NOT_RUN : r.amount ?? r.note, r.target ? `target ${r.target}` : null,
    r.pace ? `pace ${r.pace} ${unit}` : null, hasHr && r.hr ? `${r.hr} bpm` : null,
    r.soft ? `off target${r.miss_text ? `: ${r.miss_text}` : ''}` : null].filter(Boolean).join(', ');
}

function CompactRow({ r, d, hasHr, token }: { r: Row; d: RunDetail; hasHr: boolean; token: ReturnType<typeof rowToken> }) {
  const { colors } = useTheme();
  const what = r.kind === 'extra' ? r.note : r.amount;
  const figures = [r.duration, r.pace ? `${r.pace} ${d.pace_unit ?? '/km'}` : null, hasHr && r.hr ? bpm(r.hr) : null].filter(Boolean).join(' · ');
  return (
    <View testID={`step-${r.kind}`} accessible accessibilityLabel={rowWords(r, d.pace_unit, hasHr)}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 6, borderTopWidth: 1, borderTopColor: colors.hairline }}>
      <View style={{ width: 3, alignSelf: 'stretch', minHeight: 14, borderRadius: 2, backgroundColor: colors[token as Exclude<typeof token, 'band'>], opacity: 0.6 }} />
      <Text variant="caption" tone="muted" style={{ flex: 1 }}>{what ? `${r.label} · ${what}` : r.label}</Text>
      {figures ? <Text variant="caption" tone="muted" numeric style={{ flexShrink: 1, textAlign: 'right' }}>{figures}</Text> : null}
    </View>
  );
}

function StepRow({ r, d, hasHr, token }: { r: Row; d: RunDetail; hasHr: boolean; token: ReturnType<typeof rowToken> }) {
  const { colors } = useTheme();
  const notRun = r.note === NOT_RUN && !r.pace;
  // Pace is amber when the pace missed, the heart-rate cell when the heart rate ran over.
  const paceTone = r.soft && r.miss !== 'high' ? 'warning' : notRun ? 'muted' : 'text';
  const hrTone = r.miss === 'high' ? 'warning' : notRun ? 'muted' : 'text';
  const sub = notRun ? NOT_RUN : r.amount ?? r.note;
  return (
    <View testID={`step-${r.label}`} accessible accessibilityLabel={rowWords(r, d.pace_unit, hasHr)}
      style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 8, paddingVertical: 9, borderTopWidth: 1, borderTopColor: colors.hairline }}>
      <View style={{ flex: COL.step, flexDirection: 'row', gap: 8 }}>
        <View style={{ width: 4, alignSelf: 'stretch', minHeight: 30, borderRadius: 2, backgroundColor: colors[token as Exclude<typeof token, 'band'>] }} />
        <View style={{ flex: 1, gap: 1 }}>
          <Text variant="subhead" style={{ fontWeight: '600' }} tone={notRun ? 'muted' : 'text'}>{r.label}</Text>
          {sub ? <Text variant="caption" tone="muted" numeric>{sub}</Text> : null}
          {r.soft && r.miss_text ? (
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
              <Icon name="warning" tone="warning" />
              <Text variant="caption" tone="warning" numeric style={{ flexShrink: 1 }}>{r.miss_text}</Text>
            </View>
          ) : null}
        </View>
      </View>
      <Text variant="subhead" tone={notRun ? 'muted' : 'text2'} numeric style={{ flex: COL.target }}>{shown(r.target)}</Text>
      <Text variant="subhead" tone={paceTone} numeric style={{ flex: COL.pace, textAlign: 'right', fontWeight: '600' }}>{shown(r.pace)}</Text>
      {hasHr ? <Text variant="subhead" tone={hrTone} numeric style={{ flex: COL.hr, textAlign: 'right' }}>{bpm(r.hr)}</Text> : null}
    </View>
  );
}

export function StepTable({ d, rows }: { d: RunDetail; rows: Row[] }) {
  const hasHr = d.has_hr !== false;
  const head = { paddingVertical: 4 } as const;
  return (
    <View style={{ gap: 6 }}>
      <Card testID="steps" style={{ paddingVertical: 4, paddingHorizontal: 14, gap: 0 }}>
        <View style={{ flexDirection: 'row', gap: 8 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
          <Text variant="kicker" tone="muted" style={{ ...head, flex: COL.step }}>Step</Text>
          <Text variant="kicker" tone="muted" style={{ ...head, flex: COL.target }}>Target</Text>
          <Text variant="kicker" tone="muted" style={{ ...head, flex: COL.pace, textAlign: 'right' }}>Pace</Text>
          {hasHr ? <Text variant="kicker" tone="muted" style={{ ...head, flex: COL.hr, textAlign: 'right' }}>HR</Text> : null}
        </View>
        {rows.map((r, i) => {
          const token = rowToken(r.colour, d);
          const key = `${i}:${r.label}`;
          return r.compact ? <CompactRow key={key} r={r} d={d} hasHr={hasHr} token={token} /> : <StepRow key={key} r={r} d={d} hasHr={hasHr} token={token} />;
        })}
      </Card>
      {d.alignment?.note ? <Text testID="alignment-note" variant="footnote" tone="muted">{d.alignment.note}</Text> : null}
    </View>
  );
}
