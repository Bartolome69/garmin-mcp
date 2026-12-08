// The editor's chips and what opens from them (milestone 14, section 4). A chip is a button
// that says what it holds ("5 ×", "1 km", "Threshold" with the pace under it); tapping it opens
// one inline panel under its row, with a stepper or a short list. No modal and no extra route,
// so it works the same in Try it, behind the confirm sheet, and on the web build. Every control
// is named, at least MIN_TOUCH, and wraps at 200% text. Never red: the screen's one accent fill is
// Save and send (or Create account).
import type { ReactNode } from 'react';
import { Pressable, View } from 'react-native';

import { mmss } from '../../domain/format';
import { EFFORT_WORDS, EFFORTS, type Effort, type Efforts } from '../../domain/paces';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import { layout } from '../../theme/calm';
import {
  convertLength, CUSTOM_PACE, HR, lengthWords, OPTIONS, REPS, stepLength, targetKind, type EditorTarget, type Length, type RecoveryHow, type Role,
} from './editor';

/** A value the runner can change: a pill that says it, and opens its picker. */
export function Chip({ id, name, label, sub, open, onPress, tone = 'text' }: {
  id: string;
  /** What it is, for a screen reader: "Rep length". The label is what it holds. */
  name: string;
  label: string;
  /** The line under the label: the pace under a target word. */
  sub?: string;
  open: boolean;
  onPress: () => void;
  tone?: 'text' | 'muted';
}) {
  const { colors, derived } = useTheme();
  return (
    <Pressable testID={`chip-${id}`} accessibilityRole="button" accessibilityLabel={`${name}: ${label}${sub ? `, ${sub.replace('–', ' to ').replace(' /km', ' per km')}` : ''}`}
      accessibilityState={{ expanded: open }} accessibilityHint={open ? 'Closes the picker' : 'Opens the picker'}
      onPress={onPress} style={{ minHeight: MIN_TOUCH, justifyContent: 'center' }}>
      <View style={{ minHeight: 36, paddingHorizontal: 14, paddingVertical: 4, borderRadius: 18, justifyContent: 'center',
        backgroundColor: open ? colors.line : derived.band, borderWidth: 1, borderColor: open ? colors.text : colors.muted }}>
        <Text variant="t15" tone={tone} style={{ fontWeight: '600' }} numeric>{label}</Text>
        {sub ? <Text variant="t12" tone="muted" numeric>{sub}</Text> : null}
      </View>
    </Pressable>
  );
}

/** A choice among a few, drawn as a pill; the chosen one is a text fill, never brand. */
export function Choice({ label, on, onPress, testID, hint, name }: { label: string; on: boolean; onPress: () => void; testID: string; hint?: string; name?: string }) {
  const { colors } = useTheme();
  return (
    <Pressable testID={testID} accessibilityRole="radio" accessibilityState={{ selected: on }} accessibilityLabel={name ?? label} accessibilityHint={hint}
      onPress={onPress} style={{ minHeight: MIN_TOUCH, justifyContent: 'center' }}>
      <View style={{ minHeight: 32, paddingHorizontal: 14, borderRadius: 999, justifyContent: 'center',
        backgroundColor: on ? colors.text : 'transparent', borderWidth: 1, borderColor: on ? colors.text : colors.muted }}>
        <Text variant="t15" tone={on ? 'bg' : 'text'} style={{ fontWeight: '600' }} numeric>{label}</Text>
      </View>
    </Pressable>
  );
}

export function Panel({ testID, children, label }: { testID: string; children: ReactNode; label: string }) {
  const { derived } = useTheme();
  return (
    <View testID={testID} accessibilityLabel={label} style={{ gap: 12, padding: 16, borderRadius: layout.cardRadius, backgroundColor: derived.band }}>
      {children}
    </View>
  );
}

function Round({ id, label, icon, onPress, disabled }: { id: string; label: string; icon: 'add' | 'remove'; onPress: () => void; disabled: boolean }) {
  const { colors } = useTheme();
  return (
    <Pressable testID={id} accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
      style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, borderRadius: MIN_TOUCH / 2, alignItems: 'center', justifyContent: 'center',
        backgroundColor: colors.line, opacity: disabled ? 0.4 : 1 }}>
      <Icon name={icon} />
    </Pressable>
  );
}

/** − value +, with the value in a polite live region so a change is heard. */
export function Stepper({ id, value, less, more, onLess, onMore, canLess = true, canMore = true, caption }: {
  id: string; value: string; less: string; more: string; onLess: () => void; onMore: () => void; canLess?: boolean; canMore?: boolean; caption?: string;
}) {
  return (
    <View style={{ gap: 2 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
        <Round id={`${id}-less`} label={less} icon="remove" onPress={onLess} disabled={!canLess} />
        <View style={{ flex: 1, minHeight: MIN_TOUCH, justifyContent: 'center', alignItems: 'center' }}>
          <Text testID={`${id}-value`} variant="t15" weight="semibold" numeric accessibilityLiveRegion="polite">{value}</Text>
        </View>
        <Round id={`${id}-more`} label={more} icon="add" onPress={onMore} disabled={!canMore} />
      </View>
      {caption ? <Text variant="t12" tone="muted">{caption}</Text> : null}
    </View>
  );
}

// -- reps -------------------------------------------------------------------------------------

export function RepsPicker({ reps, onChange }: { reps: number; onChange: (n: number) => void }) {
  return (
    <Panel testID="picker-reps" label="Reps">
      <Stepper id="reps" value={`${reps} ${reps === 1 ? 'rep' : 'reps'}`} less="Fewer reps" more="More reps"
        canLess={reps > REPS.min} canMore={reps < REPS.max} onLess={() => onChange(reps - 1)} onMore={() => onChange(reps + 1)} />
    </Panel>
  );
}

// -- a length: distance or time ----------------------------------------------------------------

export function LengthPicker({ id, role, noun, length, onChange, paceSecondsPerKm, byTimeOnly = false }: {
  id: string; role: Role; noun: string; length: Length; onChange: (l: Length) => void; paceSecondsPerKm: number; byTimeOnly?: boolean;
}) {
  const options = OPTIONS[role][length.by];
  const v = length.by === 'distance' ? length.metres : length.seconds;
  return (
    <Panel testID={`picker-${id}`} label={`${noun} length`}>
      {byTimeOnly ? null : (
        <View accessibilityRole="radiogroup" accessibilityLabel={`${noun} measured by`} style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8 }}>
          <Choice testID={`${id}-by-distance`} label="Distance" name={`${noun} by distance`} on={length.by === 'distance'}
            onPress={() => onChange(convertLength(role, length, 'distance', paceSecondsPerKm))} />
          <Choice testID={`${id}-by-time`} label="Time" name={`${noun} by time`} on={length.by === 'time'}
            onPress={() => onChange(convertLength(role, length, 'time', paceSecondsPerKm))} />
        </View>
      )}
      <Stepper id={id} value={lengthWords(length)} less={`Shorter ${noun}`} more={`Longer ${noun}`}
        canLess={v > options[0]} canMore={v < options[options.length - 1]}
        onLess={() => onChange(stepLength(role, length, -1))} onMore={() => onChange(stepLength(role, length, 1))} />
    </Panel>
  );
}

// -- recovery ---------------------------------------------------------------------------------

const HOW: { how: RecoveryHow; label: string }[] = [{ how: 'jog', label: 'Jog' }, { how: 'walk', label: 'Walk' }, { how: 'stand', label: 'Stand' }];

export function RecoveryPicker({ length, how, reps, paceSecondsPerKm, onLength, onHow, onOff, onOn }: {
  length: Length | null; how: RecoveryHow; reps: number; paceSecondsPerKm: number;
  onLength: (l: Length) => void; onHow: (h: RecoveryHow) => void; onOff: () => void; onOn: () => void;
}) {
  if (!length) {
    return (
      <Panel testID="picker-recovery" label="Recovery">
        <Text variant="t12" tone="muted">No recovery after the rep.</Text>
        <Button label="Add recovery" small onPress={onOn} style={{ alignSelf: 'flex-start' }} />
      </Panel>
    );
  }
  return (
    <View style={{ gap: 8 }}>
      <LengthPicker id="recovery" role="recovery" noun="recovery" length={length} onChange={onLength} paceSecondsPerKm={paceSecondsPerKm} byTimeOnly={how === 'stand'} />
      <View accessibilityRole="radiogroup" accessibilityLabel="Recover by" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8, alignItems: 'center' }}>
        {HOW.map((h) => <Choice key={h.how} testID={`recovery-how-${h.how}`} label={h.label} name={`Recover by ${h.label.toLowerCase()}`} on={h.how === how} onPress={() => onHow(h.how)} />)}
        {reps < 2 ? <Button label="No recovery" small onPress={onOff} /> : null}
      </View>
    </View>
  );
}

// -- target -----------------------------------------------------------------------------------

const BANDS: Effort[] = [...EFFORTS];
/** The lowest the top of a heart-rate range goes: a cap goes down to the floor, a range stays at least 1 bpm wide. */
const floorOf = (low: number | null) => (low == null ? HR.min : low + 1);

export function TargetPicker({ id, noun, target, found, onChange }: { id: string; noun: string; target: EditorTarget; found: Efforts; onChange: (t: EditorTarget) => void }) {
  const { colors } = useTheme();
  const row = (rowId: string, title: string, under: string, on: boolean, onPress: () => void, name: string) => (
    <Pressable key={rowId} testID={`${id}-${rowId}`} accessibilityRole="radio" accessibilityState={{ selected: on }} accessibilityLabel={name} onPress={onPress}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: MIN_TOUCH, paddingVertical: 6 }}>
      <View style={{ flex: 1 }}>
        <Text variant="t15" style={{ fontWeight: '600' }}>{title}</Text>
        {under ? <Text variant="t12" tone="muted" numeric>{under}</Text> : null}
      </View>
      <View style={{ width: 22, height: 22, borderRadius: 11, borderWidth: 2, borderColor: on ? colors.text : colors.muted, backgroundColor: on ? colors.text : 'transparent',
        alignItems: 'center', justifyContent: 'center' }}>
        {on ? <Icon name="check" tone="bg" /> : null}
      </View>
    </Pressable>
  );
  const hr = target.kind === 'hr' ? target : null;
  const pace = target.kind === 'pace' ? target : null;
  return (
    <Panel testID={`picker-${id}`} label={`${noun} target`}>
      <View accessibilityRole="radiogroup" accessibilityLabel={`${noun} target`}>
        {BANDS.map((e) => {
          const under = `${mmss(found[e][0])}–${mmss(found[e][1])} /km`;
          return row(e, EFFORT_WORDS[e], under, target.kind === 'effort' && target.effort === e,
            () => onChange({ kind: 'effort', effort: e }), `${EFFORT_WORDS[e]}, ${under.replace('–', ' to ').replace(' /km', ' per km')}`);
        })}
        {row('hr', 'Heart rate', hr ? '' : 'beats a minute', !!hr, () => onChange(targetKind(target, 'hr', found)), 'Heart rate')}
        {hr ? (
          <View style={{ gap: 8, paddingBottom: 6 }}>
            <Stepper id={`${id}-hr-high`} value={hr.high == null ? 'Not set' : `${hr.high} bpm`} less="Lower top heart rate" more="Higher top heart rate"
              canLess={hr.high != null && hr.high > floorOf(hr.low)} canMore={hr.high == null || hr.high < HR.max}
              onLess={() => onChange({ ...hr, high: Math.max(floorOf(hr.low), (hr.high ?? 150) - 1) })}
              onMore={() => onChange({ ...hr, high: hr.high == null ? 150 : Math.min(HR.max, hr.high + 1) })}
              caption={hr.low == null ? 'Top of the range: a cap, no lower limit.' : 'Top of the range'} />
            {hr.low == null ? (
              <Button label="Add a lower limit" small onPress={() => { const high = Math.max(hr.high ?? 150, HR.min + 1); onChange({ ...hr, high, low: Math.max(HR.min, high - 10) }); }} style={{ alignSelf: 'flex-start' }} />
            ) : (
              <>
                <Stepper id={`${id}-hr-low`} value={`${hr.low} bpm`} less="Lower bottom heart rate" more="Higher bottom heart rate"
                  canLess={hr.low > HR.min} canMore={hr.high != null && hr.low < hr.high - 1}
                  onLess={() => onChange({ ...hr, low: Math.max(HR.min, (hr.low ?? 0) - 1) })}
                  onMore={() => onChange({ ...hr, low: Math.min((hr.high ?? HR.max) - 1, (hr.low ?? 0) + 1) })} caption="Bottom of the range" />
                <Button label="Cap only" small onPress={() => onChange({ ...hr, low: null })} style={{ alignSelf: 'flex-start' }} />
              </>
            )}
          </View>
        ) : null}
        {row('pace', 'Custom pace', pace ? '' : 'min:sec per km', !!pace, () => onChange(targetKind(target, 'pace', found)), 'Custom pace')}
        {pace ? (
          <View style={{ paddingBottom: 6 }}>
            <Stepper id={`${id}-pace`} value={`${mmss(pace.secondsPerKm)} /km`} less="Faster pace" more="Slower pace"
              canLess={pace.secondsPerKm > CUSTOM_PACE.min} canMore={pace.secondsPerKm < CUSTOM_PACE.max}
              onLess={() => onChange({ ...pace, secondsPerKm: Math.max(CUSTOM_PACE.min, pace.secondsPerKm - CUSTOM_PACE.step) })}
              onMore={() => onChange({ ...pace, secondsPerKm: Math.min(CUSTOM_PACE.max, pace.secondsPerKm + CUSTOM_PACE.step) })}
              caption="Goes to the watch as 5 seconds either side." />
          </View>
        ) : null}
        {row('feel', 'By feel', 'no alert on the watch', target.kind === 'feel', () => onChange(targetKind(target, 'feel', found)), 'By feel, no alert on the watch')}
      </View>
      {target.kind === 'effort' ? <Text variant="t12" tone="muted">A range under 10 seconds goes to the watch as its middle, 5 seconds either side.</Text> : null}
    </Panel>
  );
}
