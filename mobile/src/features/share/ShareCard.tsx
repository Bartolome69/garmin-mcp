// The shared session image, drawn as a view (milestone 15) and captured to a PNG by
// react-native-view-shot (io.ts). Fixed size: 360 x 450 pt, the 1080 x 1350 spec at a third,
// so every number below is the spec's pixel value times K; the type is the app's own four sizes (84 / 60 /
// 45 / 36 px in the image).
//
// Deliberately not the app's own text and theme:
//   - plain react-native Text with allowFontScaling off, so the image never reflows at 200%
//     text (the screen around it still does);
//   - colours read straight from the tokens (dark only), so
//     the picture is the same whatever the phone's own settings are, and legible wherever
//     it is posted;
//   - its own small chip and bar (the app's StructureBar and TypeChip use the app's text and
//     fixed 10 pt bars), with the same colour story: work in the session's type colour,
//     easy, warm-up and cool-down in the easy colour, recoveries in the button grey.
// No name, email, account, place or health data is on it: the day, the session and the
// wordmark only.
import type { ComponentRef, Ref } from 'react';
import { Text as RNText, useWindowDimensions, View, type TextProps } from 'react-native';

import { faced } from '../../theme/typography';
import { unitText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { useTheme } from '../../theme/ThemeProvider';
import { layout, tones, type as scale } from '../../theme/calm';
import { TABULAR } from '../../theme/typography';
import type { SessionType } from '../today/model';
import type { Role, ShareCardModel } from './model';

type Palette = typeof tones;

/** The spec is 1080 x 1350 px; this card is a third of it. */
export const K = 1 / 3;
export const CARD = { width: 360, height: 450 } as const;
const px = (n: number): number => n * K;

/** The session's colour: its type, as the app draws it, with intervals in the same amber as tempo (all hard sessions). */
export function typeColour(c: Palette, type: SessionType): string {
  switch (type) {
    case 'easy': case 'recovery': return c.easy;
    case 'tempo': case 'intervals': return c.quality;
    case 'long': return c.long;
    case 'race': return c.race;
    case 'strength': return c.strength;
    default: return c.line;
  }
}

/** A line's or a bar segment's colour by its role. A long run's easy body is the long colour, as the app's bar draws it. */
export function roleColour(c: Palette, type: SessionType, role: Role | 'more', bar = false): string {
  if (role === 'work') return typeColour(c, type);
  if (role === 'easy') return bar && type === 'long' ? c.long : c.easy;
  if (role === 'rec') return c.line;
  return 'transparent';
}

const BAR_HEIGHT = { work: px(100), easy: px(50), rec: px(25) } as const;

/** The card's text column: the card less its side padding. */
const COLUMN = CARD.width - 2 * px(84);
/** Characters a line holds at a font size (an average glyph is a little over half the size). */
const perLine = (size: number, width = COLUMN) => Math.floor(width / (size * 0.56));

/**
 * The card's type is the app's four sizes, 28 / 20 / 15 / 12 pt at the card's size: 84 / 60 / 45 / 36 px in the
 * 1080 x 1350 image (the owner's answer, 3 Dec), so the shared image is consistent with the screens.
 */
const T28 = scale.t28.fontSize, T20 = scale.t20.fontSize, T15 = scale.t15.fontSize, T12 = scale.t12.fontSize;

/**
 * Nothing on the card is cut with an ellipsis (the restyle: nothing truncated). The image has a fixed
 * size, so a long title steps down the scale (28, 20, 15) until it fits in two lines, and a long step
 * line (15, 12) in one; the longest still wrap rather than lose words.
 */
export function titleSize(title: string): number {
  return [T28, T20, T15].find((f) => Math.ceil(title.length / perLine(f)) <= 2) ?? T15;
}
export function lineSize(text: string): number {
  return [T15, T12].find((f) => text.length <= perLine(f, COLUMN - 2 * px(36) - px(32))) ?? T12;
}

function T({ style, ...rest }: TextProps) {
  return <RNText allowFontScaling={false} maxFontSizeMultiplier={1} style={faced(style)} {...rest} />;
}

/** The card is plain text, so it does not go through the unit-aware Text. Convert Daash's own lines here. The title stays as written. */
function say(text: string): string {
  return unitText(text);
}

function spoken(model: ShareCardModel): string {
  let alt = model.alt;
  if (model.distance) alt = alt.split(model.distance).join(say(model.distance));
  for (const line of model.lines) alt = alt.split(line.text).join(say(line.text));
  return alt;
}

export function ShareCard({ model, cardRef }: { model: ShareCardModel; cardRef?: Ref<ComponentRef<typeof View>> }) {
  useUnits();
  const c = tones;
  const distance = model.distance ? say(model.distance) : null;
  const lines = model.lines.map((l) => ({ ...l, text: say(l.text) }));
  const hasPanel = lines.length > 0;
  return (
    <View ref={cardRef} collapsable={false} testID="share-card" accessible accessibilityRole="image" accessibilityLabel={spoken(model)}
      style={{ width: CARD.width, height: CARD.height, backgroundColor: c.bg, overflow: 'hidden', paddingHorizontal: px(84), paddingTop: px(120) }}>
      <T style={{ color: c.muted, fontSize: T12, lineHeight: scale.t12.lineHeight, fontWeight: '600', letterSpacing: px(3) }}>{model.dateLine}</T>
      <T testID="share-title"
        style={{ color: c.text, fontSize: titleSize(model.title), lineHeight: titleSize(model.title) * 1.05, fontWeight: '700', letterSpacing: -titleSize(model.title) * 0.035, marginTop: px(26) }}>
        {model.title}
      </T>
      <View style={{ marginTop: px(16), alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center', height: px(60), gap: px(12),
        paddingLeft: px(22), paddingRight: px(26), borderRadius: px(20), backgroundColor: c.line }}>
        <View style={{ width: px(24), height: px(24), borderRadius: px(8), backgroundColor: typeColour(c, model.chip.type) }} />
        <T style={{ color: c.text, fontSize: T12, lineHeight: scale.t12.lineHeight, fontWeight: '600' }}>{model.chip.label}</T>
      </View>
      {model.distance || model.time ? (
        <View style={{ marginTop: px(10), flexDirection: 'row', alignItems: 'baseline', gap: px(24) }}>
          {distance ? <T style={{ ...TABULAR, color: c.text, fontSize: T28, lineHeight: scale.t28.lineHeight, fontWeight: '700' }}>{distance}</T> : null}
          {model.time ? <T style={{ ...TABULAR, color: c.muted, fontSize: T12, lineHeight: scale.t12.lineHeight, fontWeight: '500' }}>{model.time}</T> : null}
        </View>
      ) : null}
      {model.bar.length ? (
        <View testID="share-bar" style={{ marginTop: px(22), height: px(100), flexDirection: 'row', alignItems: 'flex-end', gap: px(6) }}>
          {model.bar.map((s, i) => (
            <View key={i} style={{ flex: s.weight, minWidth: px(8), height: BAR_HEIGHT[s.role], borderRadius: px(10),
              backgroundColor: roleColour(c, model.chip.type, s.role, true) }} />
          ))}
        </View>
      ) : null}
      {hasPanel ? (
        <View testID="share-lines" style={{ marginTop: px(40), padding: px(36), borderRadius: px(48), backgroundColor: c.surface }}>
          {lines.map((l, i) => (
            <View key={i} style={{ flexDirection: 'row', alignItems: 'center', minHeight: px(58) }}>
              <View style={{ width: px(8), height: px(36), borderRadius: px(4), backgroundColor: roleColour(c, model.chip.type, l.role) }} />
              <T
                style={{ ...TABULAR, flex: 1, marginLeft: px(24), color: l.role === 'more' ? c.muted : c.text, fontSize: lineSize(l.text), lineHeight: lineSize(l.text) * 1.22, fontWeight: '500' }}>
                {l.text}
              </T>
            </View>
          ))}
        </View>
      ) : null}
      <T style={{ position: 'absolute', left: px(84), top: px(1266) - px(36), color: c.muted, fontSize: T15, lineHeight: scale.t15.lineHeight, fontWeight: '800', fontStyle: 'italic' }}>Daash</T>
    </View>
  );
}

/**
 * The card as the sheet shows it: scaled down to the window's width (never up), by a
 * transform on a wrapper, so the card itself, which is what gets captured, stays 360 x 450.
 */
export function ShareCardPreview({ model, cardRef }: { model: ShareCardModel; cardRef?: Ref<ComponentRef<typeof View>> }) {
  const { width } = useWindowDimensions();
  const theme = useTheme();
  // The sheet's 20 pt margin a side and the hairline: the preview never runs past the screen at 360.
  const s = Math.min(1, Math.max(0.5, (Math.min(width, 680) - 2 * layout.screenMargin - 2) / CARD.width));
  return (
    // A hairline round the preview, so a dark card still reads as a card on the dark screen (it is not part of the image).
    <View style={{ alignSelf: 'center', borderWidth: 1, borderColor: theme.colors.line, borderRadius: 13 * s }}>
      <View testID="share-preview" style={{ width: CARD.width * s, height: CARD.height * s, overflow: 'hidden', borderRadius: 12 * s }}>
        <View style={{ position: 'absolute', top: 0, left: 0, width: CARD.width, height: CARD.height, transform: [{ scale: s }], transformOrigin: 'top left' }}>
          <ShareCard cardRef={cardRef} model={model} />
        </View>
      </View>
    </View>
  );
}
