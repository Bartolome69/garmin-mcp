// Status (design brief): a dot or a round mark, then a word. Never colour alone: green comes with a
// check ("On target", "Done"), amber with an arrow or "!" ("Slightly off"). The mark is drawn with
// the platform's symbols in the background colour on a 16 pt disc (a 22 or 28 pt disc for a done
// day or a done run); the word says what the colour means, and is what a screen reader hears.
import { View } from 'react-native';

import { tones, type ToneName } from '../theme/calm';
import { Icon, type IconName } from './Icon';
import { Text } from './Text';

export type StatusTone = 'good' | 'warn' | 'over';
export type MarkName = 'check' | 'up' | 'down' | 'bang';

const GLYPH: Record<MarkName, IconName> = { check: 'check', up: 'arrowUp', down: 'arrowDown', bang: 'bang' };
/** What each mark means when it stands without a word (a rep table's mark column). */
export const MARK_WORDS: Record<MarkName, string> = { check: 'in target', up: 'slower than target', down: 'quicker than target', bang: 'heart rate high' };

/**
 * A round mark: a disc in a status or session-type colour with its glyph in the background colour.
 * Decoration when a word beside it says the same; give it a label when it stands alone.
 */
export function Mark({ mark, tone, size = 16, label, testID }: {
  mark: MarkName; tone: StatusTone | ToneName; size?: 16 | 22 | 28; label?: string; testID?: string;
}) {
  return (
    <View testID={testID} accessible={!!label} accessibilityRole={label ? 'image' : undefined} accessibilityLabel={label}
      importantForAccessibility={label ? 'yes' : 'no-hide-descendants'} accessibilityElementsHidden={!label}
      style={{ width: size, height: size, borderRadius: size / 2, alignItems: 'center', justifyContent: 'center', backgroundColor: toneColour(tone) }}>
      <Icon name={GLYPH[mark]} size={Math.round(size * 0.66)} tone="bg" />
    </View>
  );
}

const toneColour = (t: StatusTone | ToneName) => tones[t];

/** A piece of a status line; one with a tone of its own is drawn in it. */
export type StatusPart = { text: string; tone?: StatusTone };
export const wordsOf = (parts: StatusPart[]) => parts.map((p) => p.text).join(' · ');

/** A dot (no mark) or a round mark, then the word in the same colour, 12 semibold (15 when size is 15).
 * parts: the same words in pieces, for a line where one of them takes another tone. */
export function Status({ tone, word, parts, mark, size = 12, testID }: {
  tone: StatusTone; word: string; parts?: StatusPart[]; mark?: MarkName; size?: 12 | 15; testID?: string;
}) {
  return (
    <View testID={testID} accessible accessibilityRole="text" accessibilityLabel={word}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start', maxWidth: '100%' }}>
      {mark ? <Mark mark={mark} tone={tone} />
        : <View testID={testID ? `${testID}-dot` : undefined} style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: toneColour(tone) }} />}
      <Text variant={size === 15 ? 't15' : 't12'} weight="semibold" tone={tone} numeric style={{ flexShrink: 1, fontWeight: '600' }}>
        {parts?.some((p) => p.tone)
          ? parts.map((p, i) => [i ? ' · ' : '', p.tone ? <Text key={p.text} variant={size === 15 ? 't15' : 't12'} weight="semibold" tone={p.tone} numeric style={{ fontWeight: '600' }}>{p.text}</Text> : p.text])
          : word}
      </Text>
    </View>
  );
}
