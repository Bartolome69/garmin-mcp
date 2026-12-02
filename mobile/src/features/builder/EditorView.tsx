// The workout editor (milestone 14, section 4): pick a type, which loads a template, then every
// value is a chip that opens a stepper or a short list. Live totals at the top; one quiet line
// under the steps when something stands out; the day; Save and send. Nothing is typed and
// nothing is parsed: the steps are the state. Nothing reaches the watch from here: Save and
// send opens the watch confirm, which lists exactly the steps Garmin receives.
import { useState, type ReactNode } from 'react';
import { Pressable, ScrollView, View } from 'react-native';

import { received, stepLines } from '../../domain/workout';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { READABLE } from '../../ui/Screen';
import { SectionLabel } from '../../ui/SectionLabel';
import { TypeTag } from '../../ui/session/TypeTag';
import { layout } from '../../theme/calm';
import { Text } from '../../ui/Text';
import {
  lengthWords, paceOf, targetUnder, targetWords, TEMPLATE_LABEL, TEMPLATES, template, titleOf, TYPE_LABEL, typeOf,
  type EditorState, type EditorTarget, type FieldId, type Length, type Role,
} from './editor';
import { Choice, Chip, LengthPicker, RecoveryPicker, RepsPicker, TargetPicker } from './Pickers';
import type { Editor } from './useEditor';

export const COACH_FOOTNOTE = 'You can also make workouts in a chat assistant with the Daash connector.';

const NOUN: Record<Role, string> = { warmup: 'warm-up', main: 'run', rep: 'rep', recovery: 'recovery', finish: 'finish', cooldown: 'cool-down' };

function Row({ label, children, panel }: { label: string; children: ReactNode; panel?: ReactNode }) {
  const { colors } = useTheme();
  return (
    <View style={{ gap: 2, paddingVertical: 6, borderTopWidth: 1, borderTopColor: colors.line }}>
      <Text variant="label" tone="muted" accessibilityRole="header">{label}</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8, alignItems: 'center' }}>{children}</View>
      {panel}
    </View>
  );
}

/** The six types, each with its template's own words: pick one to start from it. */
function Types({ onPick }: { onPick: (k: (typeof TEMPLATES)[number]) => void }) {
  const { colors, derived } = useTheme();
  return (
    <View testID="types" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
      {TEMPLATES.map((k) => (
        <Pressable key={k} testID={`type-${k}`} accessibilityRole="button" accessibilityLabel={`${TEMPLATE_LABEL[k]}. ${titleOf(template(k))}`}
          onPress={() => onPick(k)} style={({ pressed }) => ({ flexGrow: 1, flexBasis: 150, minHeight: 72, paddingVertical: layout.cardPadding, paddingHorizontal: 12, gap: 2,
            borderRadius: layout.cardRadius, backgroundColor: pressed ? derived.pressed : colors.surface, justifyContent: 'center' })}>
          <Text variant="t15" weight="semibold">{TEMPLATE_LABEL[k]}</Text>
          <Text variant="t12" tone="muted" numeric>{titleOf(template(k))}</Text>
        </Pressable>
      ))}
    </View>
  );
}

export function EditorView({ ed, coach, onAskCoach, onSave, brand = true, trying }: {
  ed: Editor;
  coach: boolean;
  /** Coach on: open the Coach with a workout request started. Not shown in Try it. */
  onAskCoach?: () => void;
  onSave: () => void;
  brand?: boolean;
  /** Trying it before sign-up (onboarding): this in place of the day and Save and send. */
  trying?: ReactNode;
}) {
  const { colors } = useTheme();
  const [picking, setPicking] = useState(false);
  const { state, readOnly, found, open } = ed;
  const chosen = ed.days.find((d) => d.date === ed.day);
  const shown = picking ? ed.days : ed.days.filter((d) => d.date === ed.day);

  // -- before a type is picked ---------------------------------------------------------------
  if (!state && !readOnly) {
    return (
      <ScrollView testID="builder" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
        contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingVertical: 16, gap: layout.cardGap }}>
        <Text variant="t12" tone="muted">Pick a type to start from a template, then change anything.</Text>
        <Types onPick={ed.pick} />
        {coach && onAskCoach ? (
          <View testID="ask-coach" style={{ gap: 6 }}>
            <Button label="Ask the coach" onPress={onAskCoach} />
            <Text variant="t12" tone="muted">Describe the session and the coach builds it. You see the steps before anything is sent.</Text>
          </View>
        ) : !coach && !trying ? <Text testID="connector-note" variant="t12" tone="muted">{COACH_FOOTNOTE}</Text> : null}
      </ScrollView>
    );
  }

  const type = ed.built?.type ?? (state ? typeOf(state) : 'easy');
  const title = state ? titleOf(state) : readOnly!.name;
  const fix = ed.problems[0] ?? null;

  const chip = (id: FieldId, name: string, label: string, sub?: string) => (
    <Chip id={id} name={name} label={label} sub={sub} open={open === id} onPress={() => ed.toggle(id)} />
  );
  const lengthChip = (role: Role, length: Length) => chip(`${role}.length` as FieldId, `${cap(NOUN[role])} length`, lengthWords(length));
  const targetChip = (role: Role, t: EditorTarget) => chip(`${role}.target` as FieldId, `${cap(NOUN[role])} target`, targetWords(t), targetUnder(t, found));
  const lengthPanel = (role: Role, length: Length, target: EditorTarget) => open === `${role}.length`
    ? <LengthPicker id={`${role}-length`} role={role} noun={NOUN[role]} length={length} paceSecondsPerKm={paceOf(target, found)} onChange={(l) => ed.setLength(role, l)} /> : null;
  const targetPanel = (role: Role, t: EditorTarget) => open === `${role}.target`
    ? <TargetPicker id={`${role}-target`} noun={NOUN[role]} target={t} found={found} onChange={(next) => ed.setTarget(role, next)} /> : null;

  const block = (role: 'warmup' | 'cooldown' | 'finish', label: string, b: { on: boolean; length: Length; target: EditorTarget } | null) => {
    if (!b) return null;
    if (!b.on) {
      return (
        <View key={role} style={{ paddingTop: 4 }}>
          <Button label={`Add ${label.toLowerCase()}`} small icon="add" testID={`add-${role}`} onPress={() => ed.setOn(role, true)} style={{ alignSelf: 'flex-start' }} />
        </View>
      );
    }
    return (
      <Row key={role} label={label} panel={<>{lengthPanel(role, b.length, b.target)}{targetPanel(role, b.target)}</>}>
        {lengthChip(role, b.length)}
        {targetChip(role, b.target)}
        <Button label="Remove" small accessibilityLabel={`Remove ${label.toLowerCase()}`} testID={`remove-${role}`} onPress={() => ed.setOn(role, false)} />
      </Row>
    );
  };

  const steps = state ? (
    <Card testID="editor-steps" style={{ paddingVertical: 8, gap: 0 }}>
      {block('warmup', 'Warm-up', state.warmup)}
      {state.main ? (
        <Row label={state.template === 'long' ? 'Long run' : 'Run'} panel={<>{lengthPanel('main', state.main.length, state.main.target)}{targetPanel('main', state.main.target)}</>}>
          {lengthChip('main', state.main.length)}
          {targetChip('main', state.main.target)}
        </Row>
      ) : null}
      {state.set ? <SetRows ed={ed} state={state} chip={chip} lengthChip={lengthChip} targetChip={targetChip} lengthPanel={lengthPanel} targetPanel={targetPanel} /> : null}
      {block('finish', 'Faster finish', state.finish)}
      {block('cooldown', 'Cool-down', state.cooldown)}
    </Card>
  ) : (
    <Card testID="review-steps" style={{ paddingVertical: 10, gap: 6 }}>
      <SectionLabel>Steps</SectionLabel>
      <Text variant="t12" tone="muted">The editor can’t change this one. It goes to the watch as it is.</Text>
      {stepLines(received(readOnly!)).map((l, i) => (
        <Text key={i} testID={`step-line-${i}`} variant="t15" numeric weight={l.repeat ? 'semibold' : undefined} style={{ paddingLeft: l.depth * 16 }}>{l.text}</Text>
      ))}
    </Card>
  );

  return (
    <ScrollView testID="builder" contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled"
      style={{ flex: 1, backgroundColor: colors.bg }} contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingVertical: 16, gap: layout.cardGap }}>
      <View testID="totals" accessible accessibilityLiveRegion="polite" accessibilityLabel={`${title}. ${ed.estimate}`} style={{ gap: 4 }}>
        <TypeTag testID="totals-type" type={type} label={ed.built?.typeLabel ?? TYPE_LABEL[type]} />
        <Text variant="t28" numeric>{title}</Text>
        <Text testID="estimate" variant="t15" tone="text2" numeric>{ed.estimate}</Text>
      </View>

      {state ? (
        <View accessibilityRole="radiogroup" accessibilityLabel="Type" testID="type-chips" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8 }}>
          {TEMPLATES.map((k) => <Choice key={k} testID={`type-${k}`} label={TEMPLATE_LABEL[k]} on={state.template === k} onPress={() => ed.pick(k)} />)}
        </View>
      ) : null}

      {steps}

      <Text testID="paces" variant="t12" tone="muted" numeric>{ed.pacesLine}</Text>

      {ed.guardrail ? (
        <View testID="guardrail" accessible accessibilityLabel={ed.guardrail} accessibilityLiveRegion="polite" style={{ flexDirection: 'row', gap: 6, alignItems: 'flex-start' }}>
          <Icon name="info" tone="muted" />
          <Text variant="t12" tone="muted" style={{ flex: 1 }}>{ed.guardrail}</Text>
        </View>
      ) : null}

      {fix ? (
        <Pressable testID="fix" accessibilityRole="button" accessibilityLabel={fix.message} accessibilityHint={fix.fieldId ? 'Opens what to fix' : undefined}
          accessibilityLiveRegion="polite" onPress={() => { if (fix.fieldId && open !== fix.fieldId) ed.toggle(fix.fieldId); }}
          style={{ flexDirection: 'row', gap: 6, alignItems: 'flex-start', minHeight: MIN_TOUCH, paddingVertical: 4 }}>
          <Icon name="warning" tone="warn" />
          <Text variant="t12" weight="semibold" style={{ flex: 1 }}>{fix.message}</Text>
        </Pressable>
      ) : null}

      {trying ? trying : (
        <>
          <View style={{ gap: 4 }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <Text variant="t15" weight="semibold">Day</Text>
              <View accessibilityRole="radiogroup" accessibilityLabel="Day" style={{ flex: 1, flexDirection: 'row', flexWrap: 'wrap', columnGap: 8 }}>
                {shown.map((d) => (
                  <Choice key={d.date} testID={`day-${d.date}`} label={picking ? d.label : d.long} on={d.date === ed.day}
                    hint={d.planned ? `${d.planned} is planned that day` : undefined}
                    onPress={() => { ed.setDay(d.date); setPicking(false); }} />
                ))}
                {!picking ? <Choice testID="day-pick" label="Pick" on={false} onPress={() => setPicking(true)} /> : null}
              </View>
            </View>
            {chosen?.planned && !(ed.editing && chosen.date === ed.day && chosen.planned === title) ? (
              <Text testID="day-planned" variant="t12" tone="muted">{`${chosen.planned} is already planned that day. This adds a second session.`}</Text>
            ) : null}
          </View>
          <Button label="Save and send" kind="primary" brand={brand} full onPress={onSave} />
        </>
      )}
    </ScrollView>
  );
}

const cap = (t: string) => t.slice(0, 1).toUpperCase() + t.slice(1);

type SetProps = {
  ed: Editor;
  state: EditorState;
  chip: (id: FieldId, name: string, label: string, sub?: string) => ReactNode;
  lengthChip: (role: Role, l: Length) => ReactNode;
  targetChip: (role: Role, t: EditorTarget) => ReactNode;
  lengthPanel: (role: Role, l: Length, t: EditorTarget) => ReactNode;
  targetPanel: (role: Role, t: EditorTarget) => ReactNode;
};

/** The reps, the rep, and its recovery: three rows, one set. */
function SetRows({ ed, state, chip, lengthChip, targetChip, lengthPanel, targetPanel }: SetProps) {
  const set = state.set!;
  const rec = set.recovery;
  const hill = state.template === 'hills' || state.template === 'strides';
  return (
    <>
      <Row label={state.template === 'tempo' ? 'Repeats' : 'Reps'} panel={ed.open === 'reps' ? <RepsPicker reps={set.reps} onChange={ed.setReps} /> : null}>
        {chip('reps', 'Reps', `${set.reps} ×`)}
      </Row>
      <Row label={hill ? (state.template === 'hills' ? 'Each hill' : 'Each stride') : 'Each rep'} panel={<>{lengthPanel('rep', set.rep, set.target)}{targetPanel('rep', set.target)}</>}>
        {lengthChip('rep', set.rep)}
        {targetChip('rep', set.target)}
      </Row>
      <Row label="Recovery" panel={ed.open === 'recovery.length' ? (
        <RecoveryPicker length={rec?.length ?? null} how={rec?.how ?? 'jog'} reps={set.reps} paceSecondsPerKm={420}
          onLength={(l) => ed.setLength('recovery', l)} onHow={ed.setHow} onOff={ed.recoveryOff} onOn={ed.recoveryOn} />
      ) : null}>
        {chip('recovery.length', 'Recovery', rec ? `${lengthWords(rec.length)} ${rec.how}` : 'None')}
      </Row>
    </>
  );
}
