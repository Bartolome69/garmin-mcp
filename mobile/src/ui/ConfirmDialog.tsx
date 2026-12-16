// A question that needs an answer before anything happens (a destructive confirm, an error with Try again).
// On iOS and Android it is the system's own alert (Alert.alert: the destructive button is the system's red); the web
// build has no system alert (react-native-web's Alert does nothing), so there the same words and buttons are drawn
// over the screen. One description, `DialogSpec`, for both, so the words can't differ.
import { useCallback, useState } from 'react';
import { Alert, Platform, View } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';
import { Button } from './Button';
import { Text } from './Text';

export type DialogButton = { text: string; style?: 'cancel' | 'destructive' | 'default'; onPress?: () => void };
export type DialogSpec = { title: string; message: string; buttons: DialogButton[] };

/** ask(spec): the system alert on a phone, the drawn dialog on the web. `dialog` is what to draw (web only). */
export function useDialog(os: string = Platform.OS): { ask: (spec: DialogSpec) => void; dialog: DialogSpec | null; close: () => void } {
  const [dialog, setDialog] = useState<DialogSpec | null>(null);
  const close = useCallback(() => setDialog(null), []);
  const ask = useCallback((spec: DialogSpec) => {
    if (os === 'web') { setDialog(spec); return; }
    Alert.alert(spec.title, spec.message, spec.buttons.map((b) => ({ text: b.text, style: b.style, onPress: b.onPress })), { cancelable: true });
  }, [os]);
  return { ask, dialog, close };
}

/** The web's stand-in for the system alert: a card in place of the screen (no see-through colour exists in the tokens), its
 * destructive button red (it destroys something: the lint allows the red fill here for the spec's destructive button only). */
export function ConfirmDialog({ spec, onClose }: { spec: DialogSpec; onClose: () => void }) {
  const { colors } = useTheme();
  const press = (b: DialogButton) => () => { onClose(); b.onPress?.(); };
  return (
    <View testID="confirm-dialog" accessibilityViewIsModal style={{ position: 'absolute', top: 0, right: 0, bottom: 0, left: 0,
      backgroundColor: colors.bg, justifyContent: 'center', paddingHorizontal: layout.screenMargin }}>
      <View accessibilityRole="alert" style={{ backgroundColor: colors.surface, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, padding: layout.cardPadding, gap: 12 }}>
        <Text variant="t20" accessibilityRole="header">{spec.title}</Text>
        <Text variant="t15" tone="text2">{spec.message}</Text>
        <View style={{ gap: 8 }}>
          {spec.buttons.map((b) => b.style === 'destructive'
            ? <Button key={b.text} label={b.text} kind="danger" onPress={press(b)} />
            : <Button key={b.text} label={b.text} onPress={press(b)} />)}
        </View>
      </View>
    </View>
  );
}
