// Plan · Block: the whole plan to race day. A header card (the title, the race day with its own
// weekday and date, one timeline with a segment for every week, and three facts: this week, the
// week's distance, the peak week) and a card of the phases, one row each: its name, its weeks and
// days, its weekly kilometres and the one line of what it is for, the one you are in marked
// "Now". A plan that names no phase has one row, "Plan from Garmin Coach", in place of them.
// Everything it says about a week, a phase, the peak or the race comes from the plan model
// (planModel.ts), the one place those are worked out, so it agrees with the Week tab, Today and
// the Coach. A server with no plan object gets the same screen from the block's own strings, with
// no dates or distances it was not given.
import { Fragment, useMemo } from 'react';
import { useWindowDimensions, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { PlusRow } from '../../ui/Locked';
import { COMING_NOTE } from '../plus/coming';
import { Text } from '../../ui/Text';
import type { BlockVM } from './model';
import { PlanTimeline, toneOf } from './PlanTimeline';
import { nowValue, peakValue, phaseLine, planFromBlock, planModel, planTitle, singlePhase, type PlanModel } from './planModel';
import type { PlanSummary } from './summary';

/** The reference's card: radius 16, padding 16, gap 12, no border. */
const CARD = { borderRadius: 16, padding: 16, gap: 12, borderWidth: 0 } as const;
/** From this text size the three facts stack: a column is about 90 pt wide at 360. */
const STACK_FROM = 1.3;

/** A number stays with its unit and the total with its "of", so a line never breaks between "77" and "km" or "12 of" and "25". Drawn only: the words that are spoken and tested keep their plain spaces. */
export const glue = (words: string): string => words.replace(/ (?=km\b)/g, '\u00A0').replace(/\bof (?=\d)/g, 'of\u00A0');

/** A fact's room: two across at 360 pt, the third on a line of its own, so none of them breaks mid-phrase. */
const FACT_BASIS = 120;

function Stat({ label, value, testID, stacked }: { label: string; value: string; testID: string; stacked: boolean }) {
  return (
    <View testID={testID} accessible accessibilityLabel={`${label}, ${value}`}
      style={stacked ? { minWidth: 0, gap: 2 } : { flexGrow: 1, flexBasis: FACT_BASIS, minWidth: 0, gap: 2 }}>
      <Text variant="kicker" tone="muted">{label}</Text>
      <Text variant="subhead" numeric style={{ fontWeight: '600' }}>{glue(value)}</Text>
    </View>
  );
}

function Header({ model, title, km }: { model: PlanModel; title: string; km: string | null }) {
  const { fontScale } = useWindowDimensions();
  const peak = peakValue(model);
  const stats = [
    { id: 'block-now', label: 'This week', value: nowValue(model) },
    ...(km ? [{ id: 'block-km', label: 'Planned', value: km }] : []),
    ...(peak ? [{ id: 'block-peak', label: 'Peak week', value: peak }] : []),
  ];
  return (
    <Card style={CARD}>
      <Text variant="title" numeric accessibilityRole="header" testID="block-title">{title}</Text>
      {model.raceDay ? <Text variant="footnote" tone="muted" numeric testID="block-race">{`Race day · ${model.raceDay}`}</Text> : null}
      <PlanTimeline model={model} />
      <View testID="block-stats" style={fontScale >= STACK_FROM ? { gap: 12 } : { flexDirection: 'row', flexWrap: 'wrap', columnGap: 12, rowGap: 12 }}>
        {stats.map((s) => <Stat key={s.id} testID={s.id} label={s.label} value={s.value} stacked={fontScale >= STACK_FROM} />)}
      </View>
    </Card>
  );
}

/**
 * A plan that names no phase (a Garmin-led plan whose workouts carry none) has one row, in the timeline's own tone, instead of
 * nothing: what the plan is (its source), its weeks and days, its weekly kilometres when every one is known, the race week.
 * No purpose line and no peak: nothing here is made up.
 */
function WholePlan({ model }: { model: PlanModel }) {
  const { colors } = useTheme();
  const row = singlePhase(model);
  if (!row) return null;
  return (
    <Card style={{ ...CARD, gap: 4 }}>
      <Text variant="kicker" tone="muted" accessibilityRole="header">Phases</Text>
      <View testID="phase-0" accessible accessibilityLabel={row.spoken}
        style={{ gap: 4, padding: 12, borderRadius: 8, backgroundColor: row.current ? colors.sunken : 'transparent' }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexShrink: 1 }}>
            {/* The timeline's own tone for a week with no phase: the key from every segment to this row. */}
            <View testID="phase-0-swatch" importantForAccessibility="no-hide-descendants" accessibilityElementsHidden
              style={{ width: 12, height: 12, borderRadius: 3, backgroundColor: colors.muted }} />
            <Text variant="subhead" style={{ fontWeight: '600', flexShrink: 1 }}>{row.title}</Text>
          </View>
          {row.current ? (
            <View testID="phase-0-now" style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: colors.text }} />
              <Text variant="footnote" style={{ fontWeight: '600' }}>Now</Text>
            </View>
          ) : null}
        </View>
        <Text variant="footnote" tone="text2" numeric>{row.dates}</Text>
        {row.km ? <Text variant="footnote" tone="text2" numeric>{glue(row.km)}</Text> : null}
        {row.raceNote ? <Text variant="footnote" tone="muted" numeric>{row.raceNote}</Text> : null}
      </View>
    </Card>
  );
}

function Phases({ model }: { model: PlanModel }) {
  const { colors } = useTheme();
  return (
    <Card style={{ ...CARD, gap: 4 }}>
      <Text variant="kicker" tone="muted" accessibilityRole="header">Phases</Text>
      {model.phases.map((p, i) => {
        const line = phaseLine(p, model);
        return (
          <Fragment key={p.name}>
            {/* A hairline of its own between two rows (a border on a rounded row draws as an arc); none beside the current row's tint. */}
            {i && !p.current && !model.phases[i - 1].current ? <View testID={`phase-rule-${i}`} style={{ height: 1, marginHorizontal: 12, backgroundColor: colors.hairline }} /> : null}
            <View testID={`phase-${p.name}`} accessible accessibilityLabel={line.spoken}
              style={{ gap: 4, padding: 12, borderRadius: 8, backgroundColor: p.current ? colors.sunken : 'transparent' }}>
              <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexShrink: 1 }}>
                  {/* The phase's own tone on the timeline: the key from a segment to its row. Not spoken: the row says it in words. */}
                  <View testID={`phase-${p.name}-swatch`} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden
                    style={{ width: 12, height: 12, borderRadius: 3, backgroundColor: colors.text, opacity: toneOf(p.index) }} />
                  <Text variant="subhead" style={{ fontWeight: '600', flexShrink: 1 }}>{line.title}</Text>
                </View>
                {p.current ? (
                  <View testID={`phase-${p.name}-now`} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                    <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: colors.text }} />
                    <Text variant="footnote" style={{ fontWeight: '600' }}>Now</Text>
                  </View>
                ) : null}
              </View>
              <Text variant="footnote" tone="text2" numeric>{line.dates}</Text>
              {line.km ? <Text variant="footnote" tone="text2" numeric>{glue(line.km)}</Text> : null}
              {line.purpose ? <Text variant="subhead">{line.purpose}</Text> : null}
              {line.raceNote ? <Text variant="footnote" tone="muted" numeric>{line.raceNote}</Text> : null}
            </View>
          </Fragment>
        );
      })}
    </Card>
  );
}

export function BlockView({ block = null, plan = null, today, onChange, plus = false, onPlanStyles }: {
  block: BlockVM | null; onChange: () => void;
  /** The day the payload was made for (the server's own, from the phone): whether a plan with no current week is before it or after it. The device's date when absent. */
  today?: string;
  /** The plan in one object, when the payload has it. */
  plan?: PlanSummary | null;
  /** Advanced plan styles are Plus: shown, locked for Free, never hidden. */
  plus?: boolean; onPlanStyles?: () => void;
}) {
  const model = useMemo(() => (plan ? planModel(plan, today) : block ? planFromBlock(block) : null), [plan, block, today]);
  if (!model) {
    return (
      <View testID="block" style={{ padding: 16 }}>
        <Card><Text variant="body" tone="muted">No plan yet. A plan shows its weeks to race day here.</Text></Card>
      </View>
    );
  }
  const title = plan ? planTitle(plan) : block?.title ?? `${model.weeks} weeks`;
  // This week's distance includes what the runner moved, so it is the server's own (block.now: "Week 7 of 20 · 54 km"), not the plan as made.
  const km = block?.now.split(' · ').find((p) => /\bkm$/.test(p)) ?? null;
  return (
    <View testID="block" style={{ padding: 16, gap: 16 }}>
      <Header model={model} title={title} km={model.currentWeek > 0 ? km : null} />
      {model.phases.length ? <Phases model={model} /> : <WholePlan model={model} />}
      {onPlanStyles ? (
        <PlusRow testID="plan-styles" title="Advanced plan styles" plus={plus} onPress={onPlanStyles}
          sub={plus ? `More shapes for your block. ${COMING_NOTE}.` : `More shapes for your block, beyond the standard one. ${COMING_NOTE}.`} />
      ) : null}
      <Button label="Change the plan" onPress={onChange} />
    </View>
  );
}
