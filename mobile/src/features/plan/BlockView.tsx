// Plan · Block (calm design, N06): the whole plan to race day. The header Week shares (PlanHeader: the title,
// this week's line, race day), then one card: the weekly km chart (a bar for every week, run against planned,
// this week shaded, race flags, the phase strip, the legend), the phases as an accordion (the one you are in
// open) and the tap-a-week panel. Under it the coach line (composed here from the plan model's peak) and the stats.
// A plan that names no phase (a Garmin-led plan) has one strip segment and one row, "Plan from
// Garmin Coach". Every week number, phase, peak and race week comes from planModel.ts, so Block
// agrees with the Week tab, Today and the Coach; what was run comes from the weeks the app holds or
// the server's typed optional per-week km (blockModel.ts). A server with no plan object gets the same
// screen from the block's own strings, with no dates or distances it was not given.
import { useEffect, useMemo, useRef, useState } from 'react';
import { useWindowDimensions, View } from 'react-native';

import { localToday } from '../../data/today';
import { useTheme } from '../../theme/ThemeProvider';
import { AccordionRow } from '../../ui/AccordionRow';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { SectionLabel } from '../../ui/SectionLabel';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { blockStats, blockTitle, blockWeeks, chartSpoken, coachNote, defaultWeek, raceFlags, weekPanel, type BlockWeek } from './blockModel';
import { phaseCopy, weekShapes } from './phaseCopy';
import type { BlockVM, PlanWeek } from './model';
import { nowValue, planFromBlock, planModel, singlePhase, weekLabel, type PlanModel } from './planModel';
import type { PlanSummary } from './summary';
import type { WeekSlots } from './useWeeks';
import { PlanHeader } from './PlanHeader';
import { WeeklyKmChart } from './WeeklyKmChart';
import { unitText, unitWord } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';

/** A number stays with its unit and the total with its "of", so a line never breaks between "77" and "km" or "12 of" and "25". Drawn only: the words that are spoken and tested keep their plain spaces. */
export const glue = (words: string): string => words.replace(/ (?=km\b)/g, ' ').replace(/\bof (?=\d)/g, 'of ');

/** From this text size the stat tiles stack: two across leave a tile about 120 pt for its words at 360. */
const STACK_FROM = 1.3;

function Rule() {
  const { colors } = useTheme();
  return <View style={{ height: 1, backgroundColor: colors.line }} />;
}

function Detail({ lines, testID }: { lines: (string | null)[]; testID?: string }) {
  return (
    <View testID={testID} style={{ gap: 4, paddingBottom: 12 }}>
      {lines.filter((l): l is string => !!l).map((l, i) => <Text key={i} variant="t12" tone="text2" numeric>{glue(l)}</Text>)}
    </View>
  );
}

function Phases({ model, plan, weeks, today }: { model: PlanModel; plan: PlanSummary | null; weeks: BlockWeek[]; today: string }) {
  const [open, setOpen] = useState<Record<string, boolean>>(() => Object.fromEntries(model.phases.map((p) => [p.name, p.current])));
  const one = singlePhase(model);
  const [oneOpen, setOneOpen] = useState(!!one?.current);
  const shapes = useMemo(() => weekShapes(weeks, plan), [weeks, plan]);
  return (
    <View testID="block-phases">
      <SectionLabel>Phases</SectionLabel>
      {model.phases.length ? model.phases.map((p, i) => {
        // Each phase explains itself (phaseCopy.ts): closed, its name, weeks and one-line goal; open, its whole goal, days,
        // typical week, signs it is working and, for the phase you are in, how far through it you are and what comes next.
        const c = phaseCopy(p, model, plan, weeks, today, shapes);
        const isOpen = !!open[p.name];
        return (
          <View key={p.name}>
            {i ? <Rule /> : null}
            <AccordionRow testID={`phase-${p.name}`} label={p.current ? `${p.name} · now` : p.name} value={c.weeks}
              sub={isOpen ? c.goal : c.goalLine}
              spoken={unitText(c.spoken)} expanded={isOpen} onToggle={() => setOpen((o) => ({ ...o, [p.name]: !o[p.name] }))}>
              <Detail testID={`phase-${p.name}-detail`} lines={[
                c.dates,
                c.typical ? `Typical week: ${c.typical}` : null,
                c.success ? `Signs it’s working: ${c.success}` : null,
                c.progress, c.next, c.raceNote,
              ]} />
            </AccordionRow>
          </View>
        );
      }) : one ? (
        <AccordionRow testID="phase-0" label={one.current ? `${one.title} · now` : one.title}
          spoken={unitText(one.spoken)} expanded={oneOpen} onToggle={() => setOneOpen((o) => !o)}>
          <Detail testID="phase-0-detail" lines={[one.dates, one.km, one.raceNote]} />
        </AccordionRow>
      ) : null}
    </View>
  );
}

function WeekPanel({ week, onOpen }: { week: BlockWeek; onOpen?: (monday: string) => void }) {
  const p = weekPanel(week);
  return (
    <View testID="block-week" accessible={false} style={{ gap: 4 }}>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'baseline', columnGap: 12, rowGap: 2 }}>
        <Text testID="block-week-title" variant="t15" weight="semibold" numeric accessibilityRole="header">{glue(p.title)}</Text>
        {p.km ? <Text testID="block-week-km" variant="t12" tone="text2" numeric>{glue(p.km)}</Text> : null}
      </View>
      {p.sessions ? <Text testID="block-week-sessions" variant="t12" tone="text2" numeric>{glue(p.sessions)}</Text> : null}
      {onOpen && week.start ? <TextLink testID="block-open-week" label={`Open week ${week.n}`} onPress={() => onOpen(week.start)} /> : null}
    </View>
  );
}

export function BlockView({ block = null, plan = null, today, weeks: given = [], slots, onOpenWeek, onAsk }: {
  block: BlockVM | null;
  /** The day the payload was made for (the server's own, from the phone): whether a plan with no current week is before it or after it. The device's date when absent. */
  today?: string;
  /** The plan in one object, when the payload has it. */
  plan?: PlanSummary | null;
  /** The weeks the app holds (the plan's window): their recorded sessions are the km run. */
  weeks?: PlanWeek[];
  /** The weeks fetched on demand: more held weeks, and a way to ask for the one tapped. */
  slots?: WeekSlots;
  /** "Open week N": show that week on the Week tab. */
  onOpenWeek?: (monday: string) => void;
  /** The coach line opens the Coach (absent with the coach off: the line is plain text). */
  onAsk?: () => void;
  /** No longer drawn: "Change this plan" moved to the Week tab. Accepted so older callers still type-check. */
  onChange?: () => void;
}) {
  useUnits();
  const { fontScale } = useWindowDimensions();
  const model = useMemo(() => (plan ? planModel(plan, today) : block ? planFromBlock(block) : null), [plan, block, today]);
  const held = useMemo(() => {
    const byStart = new Map<string, PlanWeek>();
    for (const w of [...(slots?.held ?? []), ...given]) byStart.set(w.start, w);
    return [...byStart.values()];
  }, [given, slots?.held]);
  const weeks = useMemo(() => (model ? blockWeeks(model, held) : []), [model, held]);
  const [selected, setSelected] = useState(() => (model ? defaultWeek(model) : 1));
  const week = weeks[selected - 1] ?? weeks[0];
  const want = slots?.want;
  // A week tapped whose sessions are not here is asked for (the provider fetches on demand, as the Week tab does).
  const asked = useRef<string | null>(null);
  useEffect(() => {
    if (!week?.start || week.held || !want || asked.current === week.start) return;
    asked.current = week.start;
    want(week.start);
  }, [week?.start, week?.held, want]);

  if (!model || !week) {
    return (
      <View testID="block" style={{ paddingHorizontal: 20, paddingVertical: 16 }}>
        <Card><Text variant="t15" tone="muted">No plan yet. A plan shows its weeks to race day here.</Text></Card>
      </View>
    );
  }
  const title = blockTitle(model, plan, block?.title);
  const nowLine = model.currentWeek > 0 ? weekLabel(model, model.currentWeek) : nowValue(model);
  const note = coachNote(model, plan);
  const stats = blockStats(model, plan, weeks, today ?? localToday());
  const panel = weekPanel(week);
  return (
    <View testID="block" style={{ paddingBottom: 8, gap: 16 }}>
      {/* The header Week has (PlanHeader): the title and the first block start where Week's do. */}
      <PlanHeader title={title} titleID="block-title" subtitle={nowLine} subtitleID="block-now" subtitleLabel={`This week, ${nowValue(model)}`}
        meta={model.raceDay ? <Text testID="block-race" variant="t12" tone="muted" numeric>{`Race day · ${model.raceDay}`}</Text> : null} />
      <View style={{ paddingHorizontal: 20, gap: 16 }}>
      <Card testID="block-card" style={{ gap: 16 }}>
        <SectionLabel right={<Text variant="t12" tone="muted">Tap a week</Text>}>{`Weekly ${unitWord()}`}</SectionLabel>
        <WeeklyKmChart model={model} weeks={weeks} flags={raceFlags(model, plan)} selected={week.n} onSelect={setSelected}
          label={unitText(chartSpoken(model, weeks))} value={unitText(panel.spoken)} />
        <Rule />
        <Phases model={model} plan={plan} weeks={weeks} today={today ?? localToday()} />
        <Rule />
        <WeekPanel week={week} onOpen={onOpenWeek} />
      </Card>
      {/* The coach line, under the card: the card is the first block, where Week's "This week" is. */}
      {note ? (onAsk
        ? <Card variant="row" testID="block-note" label={unitText(note)} hint="Opens the coach" onPress={onAsk} icon={<Icon name="coach" size={20} tone="text2" />}>
            <Text variant="t15" numeric>{glue(note)}</Text>
          </Card>
        : <Card testID="block-note">
            {/* The same words as the row the coach opens from, said once, so the screen says one thing with the Coach on or off. */}
            <View accessible accessibilityLabel={unitText(note)} style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <Icon name="coach" size={20} tone="text2" />
              <Text variant="t15" numeric style={{ flex: 1 }}>{glue(note)}</Text>
            </View>
          </Card>) : null}
      {stats.length ? (
        <View testID="block-stats" style={{ flexDirection: fontScale >= STACK_FROM ? 'column' : 'row', flexWrap: 'wrap', gap: 16 }}>
          {stats.map((s) => (
            <Card key={s.id} testID={s.id} style={{ flexGrow: 1, flexBasis: 140, minWidth: 0, gap: 4 }}>
              <View accessible accessibilityLabel={unitText(`${s.label}, ${s.value}`)} style={{ gap: 4 }}>
                <Text variant="t12" tone="muted">{s.label}</Text>
                <Text variant="t20" numeric>{glue(s.value)}</Text>
              </View>
            </Card>
          ))}
        </View>
      ) : null}
      </View>
    </View>
  );
}
