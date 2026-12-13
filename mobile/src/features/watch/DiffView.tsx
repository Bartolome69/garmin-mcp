// The shared diff (build prompt, section 5.4): one screen for every proposed
// change. Day by day, before struck through and after with its type rail; the
// summary; kilometres for this week and the next two, before as a muted outline
// and after as a solid bar, value labels only on weeks that change, unchanged
// weeks identical; the rule used, and with the coach on one coach observation
// added (the prompt: "Coach ON adds an observation card"), so no number goes. "Review watch changes" opens the watch confirm; nothing is sent
// from here. The restyle: one card style, section labels, the chart drawn with the shared chart
// primitives (ui/chart), words that wrap (nothing cut), "Ask the coach" as a text link.
import { ScrollView, View } from 'react-native';
import { G } from 'react-native-svg';

import { distance, distanceText, unitName } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { AxisText, Bar, ChartFrame } from '../../ui/chart';
import { SectionLabel } from '../../ui/SectionLabel';
import { TextLink } from '../../ui/TextLink';
import { TYPE_TOKEN } from '../../ui/session/types';
import { Text } from '../../ui/Text';
import type { DiffDay, DiffSession, LoadPair, Proposal } from './model';
import { READABLE } from '../../ui/Screen';
import { coachText } from '../coach/lines';
import { layout, tones } from '../../theme/calm';

function Rail({ s }: { s: DiffSession | null }) {
  const { colors } = useTheme();
  const rest = !s || s.type === 'rest';
  return <View style={{ width: 4, height: 16, borderRadius: 2, backgroundColor: rest ? 'transparent' : tones[TYPE_TOKEN[s!.type]],
    borderWidth: rest ? 1.5 : 0, borderStyle: 'dashed', borderColor: colors.muted }} />;
}

const words = (s: DiffSession | null) => (s ? s.title : 'Rest');

function Row({ d, first }: { d: DiffDay; first: boolean }) {
  const { colors } = useTheme();
  const label = d.changed
    ? `${d.label}: ${words(d.before)}, becomes ${words(d.after)}${d.after ? `, ${d.after.sub}` : ''}`
    : `${d.label}: ${words(d.after)}, unchanged`;
  return (
    <View testID={`diff-${d.date}`} accessible accessibilityLabel={label}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 40, paddingVertical: 6, opacity: d.changed ? 1 : 0.55,
        borderTopWidth: first ? 0 : 1, borderTopColor: colors.line }}>
      <Text variant="label" tone="muted" style={{ width: 52 }} maxFontSizeMultiplier={1.5}>{d.label}</Text>
      <Text variant="t15" tone="muted"
        style={{ flex: 1, textDecorationLine: d.changed ? 'line-through' : 'none' }}>{words(d.before)}</Text>
      <View style={{ flex: 1, flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <Rail s={d.after} />
        <Text variant="t15" weight="semibold" style={{ flex: 1 }}>{words(d.after)}</Text>
      </View>
    </View>
  );
}

export function loadWords(load: LoadPair[]): string {
  // The numbers are kilometres. A miles runner hears the same miles the bars are labelled with.
  const miles = unitName() === 'mi';
  const n = (v: number) => (miles ? String(distance(v)) : String(v));
  return (miles ? 'Miles a week. ' : 'Kilometres a week. ') + load.map((l) => (l.changed
    ? `${l.label}: ${n(l.before)} before, ${n(l.after)} after.`
    : `${l.label}: unchanged at ${n(l.after)}.`)).join(' ');
}

const CHART_H = 130, BASE = 100, TOP = 18, BAR = 22;

/** Before as a planned outline, after as a done bar, per week; the target band shaded behind (shared chart primitives). */
function LoadChart({ load }: { load: LoadPair[] }) {
  const miles = useUnits() === 'mi';
  const max = Math.max(...load.flatMap((l) => [l.before, l.after, l.high ?? 0]), 1) * 1.05;
  const y = (v: number) => BASE - (v / max) * (BASE - TOP);
  const band = load.find((l) => l.low != null && l.high != null) ?? null;
  return (
    <ChartFrame testID="diff-load" label={loadWords(load)} height={CHART_H}>
      {(W) => {
        const slot = W / load.length;
        return (
          <>
            {band ? <Bar kind="band" x={0} y={y(band.high!)} width={W} height={y(band.low!) - y(band.high!)} /> : null}
            {load.map((l, i) => {
              const cx = i * slot + slot / 2;
              return (
                <G key={l.label}>
                  <Bar testID={`diff-before-${i}`} kind="planned" x={cx - BAR - 3} y={y(l.before)} width={BAR} height={BASE - y(l.before)} radius={3} />
                  <Bar testID={`diff-after-${i}`} kind="done" x={cx + 3} y={y(l.after)} width={BAR} height={BASE - y(l.after)} radius={3} />
                  {l.changed ? (
                    <>
                      <AxisText x={cx - BAR / 2 - 3} y={y(l.before) - 4}>{miles ? `${distance(l.before)}` : `${l.before}`}</AxisText>
                      <AxisText x={cx + BAR / 2 + 3} y={y(l.after) - 4} tone="text">{miles ? distanceText(l.after) : `${l.after} km`}</AxisText>
                    </>
                  ) : null}
                  <AxisText x={cx} y={BASE + 16}>
                    {l.changed ? l.label : `${i === 1 && l.label === 'Next week' ? 'Next' : l.label} · unchanged`}
                  </AxisText>
                </G>
              );
            })}
          </>
        );
      }}
    </ChartFrame>
  );
}

function Legend() {
  const { colors } = useTheme();
  const dot = (filled: boolean) => <View style={{ width: 10, height: 10, borderRadius: 2, borderWidth: 1.5,
    borderColor: filled ? colors.text : colors.muted, backgroundColor: filled ? colors.text : 'transparent' }} />;
  return (
    <View style={{ flexDirection: 'row', gap: 14, flexWrap: 'wrap', alignItems: 'center' }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
      <View style={{ flexDirection: 'row', gap: 6, alignItems: 'center' }}>{dot(false)}<Text variant="t12" tone="muted">Before</Text></View>
      <View style={{ flexDirection: 'row', gap: 6, alignItems: 'center' }}>{dot(true)}<Text variant="t12" tone="muted">After</Text></View>
      <Text variant="t12" tone="muted">Shaded: your target band</Text>
    </View>
  );
}

export function DiffView({ p, coach, brand = true, onReview, onBack, onAsk }: {
  p: Proposal;
  coach: boolean;
  /** false while the watch confirm is open over it: the button loses its accent fill. */
  brand?: boolean;
  onReview: () => void;
  onBack: () => void;
  onAsk: () => void;
}) {
  const { colors } = useTheme();
  const miles = useUnits() === 'mi';
  const nothing = !p.ops.length;
  const coachNote = coach ? coachText(p.coachNote) : null;
  return (
    <ScrollView testID="diff" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingVertical: 16, gap: layout.cardGap }}>
      <View style={{ gap: 4 }}>
        {p.kicker ? <Text variant="label" tone="muted" testID="diff-kicker">{p.kicker}</Text> : null}
        <Text variant="t28" accessibilityRole="header" testID="diff-title">{p.title}</Text>
        <Text variant="t15" tone="muted" numeric testID="diff-subtitle">{p.subtitle}</Text>
      </View>

      {p.days.length ? (
        <Card testID="diff-days" style={{ gap: 0, paddingVertical: 8 }}>
          <View style={{ flexDirection: 'row', gap: 10, paddingBottom: 4 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            <Text variant="label" tone="muted" style={{ width: 52 }}>Day</Text>
            <Text variant="label" tone="muted" style={{ flex: 1 }}>Before</Text>
            <Text variant="label" tone="muted" style={{ flex: 1, paddingLeft: 12 }}>After</Text>
          </View>
          {p.days.map((d, i) => <Row key={d.date} d={d} first={i === 0} />)}
        </Card>
      ) : null}

      {p.load ? (
        <Card>
          <SectionLabel>{miles ? 'Miles' : 'Kilometres'}</SectionLabel>
          <LoadChart load={p.load} />
          <Legend />
        </Card>
      ) : null}

      {p.rule ? (
        <View testID="diff-rule" style={{ gap: 4 }}>
          <SectionLabel>Rule used</SectionLabel>
          <Text variant="t12" tone="text2">{/[.!?]$/.test(p.rule) ? p.rule : `${p.rule}.`}</Text>
        </View>
      ) : null}

      {coachNote ? (
        <Card testID="diff-coach">
          <SectionLabel>Coach</SectionLabel>
          <Text variant="t15">{coachNote}</Text>
          <TextLink label="Ask the coach" onPress={onAsk} />
        </Card>
      ) : null}

      {p.disclaimer ? <Text variant="t12" tone="muted" testID="diff-disclaimer">{p.disclaimer}</Text> : null}

      {nothing
        ? <Button label="Back to the plan" onPress={onBack} />
        : <Button label="Review watch changes" kind="primary" brand={brand} onPress={onReview} />}
    </ScrollView>
  );
}
