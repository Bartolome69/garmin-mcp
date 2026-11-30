// The shared session image, drawn as a view (milestone 15) and captured to a PNG by
// react-native-view-shot (io.ts). Fixed size: 360 x 450 pt, the 1080 x 1350 spec at a third,
// so every number below is the spec's pixel value times K.
//
// Deliberately not the app's own text and theme:
//   - plain react-native Text with allowFontScaling off, so the image never reflows at 200%
//     text (the screen around it still does);
//   - colours read straight from the tokens by the Look the runner chose (dark or light), so
//     the picture is the same whatever the phone's own appearance is, and legible wherever
//     it is posted;
//   - its own small chip and bar (the app's StructureBar and TypeChip use the app's text and
//     fixed 10 pt bars), with the same colour story: work in the session's type colour,
//     easy, warm-up and cool-down in the easy colour, recoveries in the button grey.
// No name, email, account, place or health data is on it: the day, the session and the
// wordmark only.
import type { ComponentRef, Ref } from 'react';
import { Text as RNText, useWindowDimensions, View, type TextProps } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { colors } from '../../theme/tokens';
import { TABULAR } from '../../theme/typography';
import type { SessionType } from '../today/model';
import type { Role, ShareCardModel } from './model';

export type Look = 'dark' | 'light';
type Palette = (typeof colors)[Look];

/** The spec is 1080 x 1350 px; this card is a third of it. */
export const K = 1 / 3;
export const CARD = { width: 360, height: 450 } as const;
const px = (n: number): number => n * K;

/** The session's colour: its type, as the app draws it, with intervals in the same amber as tempo (all hard sessions). */
export function typeColour(c: Palette, type: SessionType): string {
  switch (type) {
    case 'easy': case 'recovery': return c.cEasy;
    case 'tempo': case 'intervals': return c.cTempo;
    case 'long': return c.cLong;
    case 'race': return c.race;
    case 'strength': return c.cStr;
    default: return c.button;
  }
}

/** A line's or a bar segment's colour by its role. A long run's easy body is the long colour, as the app's bar draws it. */
export function roleColour(c: Palette, type: SessionType, role: Role | 'more', bar = false): string {
  if (role === 'work') return typeColour(c, type);
  if (role === 'easy') return bar && type === 'long' ? c.cLong : c.cEasy;
  if (role === 'rec') return c.button;
  return 'transparent';
}

const BAR_HEIGHT = { work: px(100), easy: px(50), rec: px(25) } as const;

function T({ style, ...rest }: TextProps) {
  return <RNText allowFontScaling={false} maxFontSizeMultiplier={1} style={style} {...rest} />;
}

export function ShareCard({ model, look, cardRef }: { model: ShareCardModel; look: Look; cardRef?: Ref<ComponentRef<typeof View>> }) {
  const c = colors[look];
  const hasPanel = model.lines.length > 0;
  return (
    <View ref={cardRef} collapsable={false} testID="share-card" accessible accessibilityRole="image" accessibilityLabel={model.alt}
      style={{ width: CARD.width, height: CARD.height, backgroundColor: c.bg, overflow: 'hidden', paddingHorizontal: px(84), paddingTop: px(120) }}>
      <T style={{ color: c.muted, fontSize: px(30), lineHeight: px(36), fontWeight: '600', letterSpacing: px(3) }}>{model.dateLine}</T>
      <T numberOfLines={2} ellipsizeMode="tail"
        style={{ color: c.text, fontSize: px(80), lineHeight: px(84), fontWeight: '700', letterSpacing: -px(80) * 0.035, marginTop: px(26) }}>
        {model.title}
      </T>
      <View style={{ marginTop: px(16), alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center', height: px(60), gap: px(12),
        paddingLeft: px(22), paddingRight: px(26), borderRadius: px(20), backgroundColor: c.sunken }}>
        <View style={{ width: px(24), height: px(24), borderRadius: px(8), backgroundColor: typeColour(c, model.chip.type) }} />
        <T style={{ color: c.text, fontSize: px(30), lineHeight: px(36), fontWeight: '600' }}>{model.chip.label}</T>
      </View>
      {model.distance || model.time ? (
        <View style={{ marginTop: px(10), flexDirection: 'row', alignItems: 'baseline', gap: px(24) }}>
          {model.distance ? <T style={{ ...TABULAR, color: c.text, fontSize: px(72), lineHeight: px(84), fontWeight: '700' }}>{model.distance}</T> : null}
          {model.time ? <T style={{ ...TABULAR, color: c.muted, fontSize: px(36), lineHeight: px(44), fontWeight: '500' }}>{model.time}</T> : null}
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
        <View testID="share-lines" style={{ marginTop: px(40), padding: px(36), borderRadius: px(40), backgroundColor: c.surface, borderWidth: px(2), borderColor: c.hairline }}>
          {model.lines.map((l, i) => (
            <View key={i} style={{ flexDirection: 'row', alignItems: 'center', height: px(58) }}>
              <View style={{ width: px(8), height: px(36), borderRadius: px(4), backgroundColor: roleColour(c, model.chip.type, l.role) }} />
              <T numberOfLines={1} ellipsizeMode="tail"
                style={{ ...TABULAR, flex: 1, marginLeft: px(24), color: l.role === 'more' ? c.muted : c.text, fontSize: px(36), lineHeight: px(44), fontWeight: '500' }}>
                {l.text}
              </T>
            </View>
          ))}
        </View>
      ) : null}
      <T style={{ position: 'absolute', left: px(84), top: px(1266) - px(36), color: c.muted, fontSize: px(44), lineHeight: px(52), fontWeight: '800', fontStyle: 'italic' }}>Daash</T>
    </View>
  );
}

/**
 * The card as the sheet shows it: scaled down to the window's width (never up), by a
 * transform on a wrapper, so the card itself, which is what gets captured, stays 360 x 450.
 */
export function ShareCardPreview({ model, look, cardRef }: { model: ShareCardModel; look: Look; cardRef?: Ref<ComponentRef<typeof View>> }) {
  const { width } = useWindowDimensions();
  const theme = useTheme();
  const s = Math.min(1, Math.max(0.5, (Math.min(width, 680) - 34) / CARD.width));
  return (
    // A hairline round the preview, so a dark card still reads as a card on the dark screen (it is not part of the image).
    <View style={{ alignSelf: 'center', borderWidth: 1, borderColor: theme.colors.hairline, borderRadius: 13 * s }}>
      <View testID="share-preview" style={{ width: CARD.width * s, height: CARD.height * s, overflow: 'hidden', borderRadius: 12 * s }}>
        <View style={{ position: 'absolute', top: 0, left: 0, width: CARD.width, height: CARD.height, transform: [{ scale: s }], transformOrigin: 'top left' }}>
          <ShareCard cardRef={cardRef} model={model} look={look} />
        </View>
      </View>
    </View>
  );
}
