// The component catalogue: every shared component of the calm design (ui/), in each of its variants,
// on one screen. Development and sample builds only (the route sends anyone else to You). It is a
// screen like any other for the tests: the snapshot matrix reads it at 100% and 200% text (names,
// 44 pt targets, one primary, no red), the layout check draws it at 360 and 390 pt. Every value on
// it is invented for the catalogue.
import { useState } from 'react';
import { View } from 'react-native';
import { G, Polyline } from 'react-native-svg';

import { useTheme } from '../../theme/ThemeProvider';
import { AccordionRow } from '../../ui/AccordionRow';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { AxisText, Bar, ChartFrame, Dot, Gridlines, gridSteps } from '../../ui/chart';
import { IconButton } from '../../ui/IconButton';
import { Screen } from '../../ui/Screen';
import { SectionLabel } from '../../ui/SectionLabel';
import { Segmented } from '../../ui/Segmented';
import { TypeTag } from '../../ui/session/TypeTag';
import { WorkoutBar } from '../../ui/session/WorkoutBar';
import { Mark, Status } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { WeekDays } from '../today/WeekStrip';
import type { WeekDay } from '../today/model';
import { catalogueToday, catalogueVolume, catalogueWeek, volumeSpoken } from './sample';

export type CatalogueActions = { press: (what: string) => void };

function Heading({ children }: { children: string }) {
  return <Text variant="t20" accessibilityRole="header">{children}</Text>;
}

/** A small weekly-volume chart drawn only from the chart primitives. */
export function VolumeSample() {
  const { colors } = useTheme();
  const VOLUME = catalogueVolume();
  const H = 120, TOP = 8, AXIS = 20;
  const max = Math.max(...VOLUME.map((w) => Math.max(w.done ?? 0, w.planned)));
  const steps = gridSteps(max);
  const top = steps[steps.length - 1] ?? max;
  return (
    <ChartFrame testID="catalogue-chart" label={volumeSpoken(VOLUME)} height={H}>
      {(w) => {
        const left = 24, plot = w - left, slot = plot / VOLUME.length, bw = Math.min(18, slot * 0.6);
        const y = (v: number) => TOP + (H - TOP - AXIS) * (1 - v / top);
        const pts = VOLUME.map((v, i) => `${left + slot * i + slot / 2},${y(v.done ?? v.planned)}`).join(' ');
        const last = VOLUME.length - 1;
        return (
          <>
            <Gridlines ys={steps.map(y)} x0={left} x1={w} />
            {steps.map((s) => <AxisText key={s} x={0} y={y(s) + 4} anchor="start">{String(s)}</AxisText>)}
            {VOLUME.map((v, i) => {
              const x = left + slot * i + (slot - bw) / 2;
              return (
                <G key={v.label}>
                  <Bar kind="planned" x={x} y={y(v.planned)} width={bw} height={y(0) - y(v.planned)} />
                  {v.done != null ? <Bar kind={i === last ? 'now' : 'done'} x={x} y={y(v.done)} width={bw} height={y(0) - y(v.done)} /> : null}
                </G>
              );
            })}
            <Polyline points={pts} fill="none" stroke={colors.text2} strokeWidth={1} strokeDasharray="2 3" />
            <Dot kind="now" x={left + slot * last + slot / 2} y={y(VOLUME[last].done ?? 0)} />
            <AxisText x={left + slot / 2} y={H - 4}>{VOLUME[0].label}</AxisText>
            <AxisText x={left + slot * last + slot / 2} y={H - 4} anchor="end">{VOLUME[last].label}</AxisText>
          </>
        );
      }}
    </ChartFrame>
  );
}

export function CatalogueView({ actions }: { actions: CatalogueActions }) {
  const [tab, setTab] = useState<'easy' | 'quality' | 'long'>('easy');
  const [view, setView] = useState<'week' | 'block'>('week');
  const [open, setOpen] = useState(true);
  const [phase, setPhase] = useState(false);
  const week: WeekDay[] = catalogueWeek();
  const today = catalogueToday();
  return (
    <Screen testID="catalogue">
      <Text variant="t12" tone="muted">Every shared component, with invented values. Development and sample builds only.</Text>

      <Heading>Cards</Heading>
      <Card testID="catalogue-plain">
        <SectionLabel>Plain card</SectionLabel>
        <Text variant="t20">A headline sentence that wraps onto a second line at 360 points.</Text>
        <Text variant="t15" tone="text2">Body text under it, in the secondary colour.</Text>
      </Card>
      <Card variant="row" testID="catalogue-row" label="Done today, 07:10. 6 km easy, 6.1 km at 5:40 per km, on target. Opens the run"
        icon={<Mark mark="check" tone="good" size={28} />} onPress={() => actions.press('row card')}>
        <Text variant="label">Done today · 07:10</Text>
        <Text variant="t15" weight="semibold" numeric>6 km easy · 6.1 km at 5:40 /km</Text>
      </Card>
      <Card variant="collapsible" testID="catalogue-collapsible" label="Collapsible card" expanded={open} onToggle={setOpen}
        detail={<Text variant="t12" tone="muted">The detail and footnote, shown only while the card is open.</Text>}>
        <Text variant="t20">The headline stays when the card is closed.</Text>
        <VolumeSample />
      </Card>

      <Heading>Section label</Heading>
      <SectionLabel right={<TextLink label="See all 4" size={12} onPress={() => actions.press('see all')} />}>Records and firsts</SectionLabel>

      <Heading>Status</Heading>
      <Card>
        <Status tone="good" word="On target" testID="status-dot" />
        <Status tone="good" word="Done" mark="check" />
        <Status tone="warn" word="Slightly off · quicker than easy" mark="up" />
        <Status tone="warn" word="Slower than target" mark="down" />
        <Status tone="warn" word="Heart rate high" mark="bang" size={15} />
      </Card>

      <Heading>Type tags</Heading>
      <Card>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 16 }}>
          <TypeTag type="easy" />
          <TypeTag type="tempo" label="Threshold" />
          <TypeTag type="intervals" label="Intervals" />
          <TypeTag type="long" />
          <TypeTag type="strength" />
          <TypeTag type="race" />
          <TypeTag type="rest" />
        </View>
        <TypeTag type="race" size={12} testID="type-race-small" />
      </Card>

      <Heading>Workout bars</Heading>
      <Card>
        <WorkoutBar testID="bar-easy" segments={[{ type: 'easy', km: 7 }]} caption="7 km" label="Easy, 7 km" />
        <WorkoutBar testID="bar-quality" segments={[{ type: 'easy', km: 2 }, { type: 'tempo', km: 1.5 }, { type: 'easy', km: 0.4 }, { type: 'tempo', km: 1.5 }, { type: 'easy', km: 0.4 }, { type: 'tempo', km: 1.5 }, { type: 'easy', km: 2 }]}
          label="Warm-up 2 km, 3 × 1.5 km at threshold with 400 m easy, cool-down 2 km" />
        <WorkoutBar testID="bar-race" segments={[{ type: 'easy', km: 1.5 }, { type: 'race', km: 10 }, { type: 'easy', km: 1 }]}
          label="Warm-up 1.5 km, race 10 km, cool-down 1 km" />
      </Card>

      <Heading>Week strip</Heading>
      <Card testID="catalogue-week">
        <WeekDays days={week} today={today} onRun={(id) => actions.press(`run ${id}`)} onPlanned={(d) => actions.press(`session ${d}`)} />
      </Card>

      <Heading>Buttons</Heading>
      <Button kind="primary" label="Primary action" onPress={() => actions.press('primary')} />
      <View style={{ flexDirection: 'row', gap: 8 }}>
        <Button full label="Secondary" onPress={() => actions.press('secondary')} />
        <Button full label="Another" onPress={() => actions.press('another')} />
      </View>
      <TextLink label="Text link" onPress={() => actions.press('link')} />
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <IconButton variant="round" icon="chevronLeft" label="Previous week" onPress={() => actions.press('previous')} disabled />
        <IconButton variant="round" icon="chevronRight" label="Next week" onPress={() => actions.press('next')} />
        <IconButton variant="small" icon="share" label="Share" onPress={() => actions.press('share')} testID="catalogue-share" />
        <IconButton icon="more" label="More" onPress={() => actions.press('more')} />
      </View>

      <Heading>Segmented control</Heading>
      <Segmented testID="catalogue-segmented" value={view} onChange={setView}
        options={[{ key: 'week', label: 'Week' }, { key: 'block', label: 'Block' }]} />
      <Card>
        <Segmented testID="catalogue-segmented-card" tone="bg" value={tab} onChange={setTab}
          options={[{ key: 'easy', label: 'Easy' }, { key: 'quality', label: 'Quality' }, { key: 'long', label: 'Long runs' }]} />
      </Card>

      <Heading>Accordion rows</Heading>
      <Card style={{ gap: 0, paddingVertical: 4 }}>
        <AccordionRow caps label="Splits · 9.4 km" value="Show 10 rows" expanded={false} onToggle={() => actions.press('splits')} testID="acc-splits" />
        <AccordionRow label="Build · now" value="Weeks 9 to 14" expanded={phase} onToggle={() => setPhase((p) => !p)} testID="acc-phase">
          <Text variant="t12" tone="muted" style={{ paddingBottom: 8 }}>What the phase is for, when the server sends it.</Text>
        </AccordionRow>
      </Card>
    </Screen>
  );
}
