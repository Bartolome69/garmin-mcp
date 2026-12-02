// The share sheet (milestone 15): the card as it will be sent, "Include paces" (only when the
// session has paces, heart-rate or power targets), the Look (dark or light), Share, Close.
// Share is the sheet's one accent primary (the small Share on a card is tonal, a shortcut to this sheet). The picture is
// captured from the card on screen, here on the phone; nothing about the session goes to a
// server. A cancelled share is silent; a failure is said once, quietly.
import { useEffect, useMemo, useRef, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { track } from '../../analytics/analytics';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { ListGroup, SwitchRow } from '../../ui/List';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import type { PlanSession } from '../plan/model';
import { useShareIO } from './io';
import type { CardView } from './native';
import { hasTargetsIn, noun, shareCardOf } from './model';
import { ShareCardPreview, type Look } from './ShareCard';
import { shareUnits, type Units } from './units';

export type ShareWhere = 'session' | 'today' | 'tomorrow';

const LOOKS: { look: Look; label: string }[] = [{ look: 'dark', label: 'Dark' }, { look: 'light', label: 'Light' }];

export function ShareSheet({ session, today, where, onClose, units = shareUnits() }: {
  session: PlanSession; today: string; where: ShareWhere; onClose: () => void; units?: Units;
}) {
  const { colors } = useTheme();
  const io = useShareIO();
  const cardRef = useRef<CardView>(null);
  // Neither choice is remembered: each time, paces on (when there are any) and the dark card.
  const [paces, setPaces] = useState(true);
  const [look, setLook] = useState<Look>('dark');
  const [avail, setAvail] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const hasTargets = hasTargetsIn(session);
  const targets = paces && hasTargets;
  const model = useMemo(() => shareCardOf(session, { today, units, targets }), [session, today, units, targets]);

  useEffect(() => {
    let live = true;
    io.available().then((a) => { if (live) setAvail(a); }, () => { if (live) setAvail(false); });
    return () => { live = false; };
  }, [io]);

  const share = async () => {
    if (busy) return;
    setBusy(true);
    setStatus(null);
    let uri: string;
    try {
      uri = await io.capture(cardRef);
    } catch {
      setStatus('Couldn’t make the image.');
      setBusy(false);
      return;
    }
    try {
      await io.share(uri);
      // The system sheet was opened and closed without an error. The platforms resolve a cancel and a send the
      // same way, so this counts shares started, cancels included. Where and whether targets were on: no words,
      // ids or dates.
      track('share_session', { where, include_targets: targets });
    } catch {
      setStatus('Sharing didn’t work. Try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScrollView testID="share-sheet" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, padding: 16, gap: 12 }}>
      <ShareCardPreview model={model} look={look} cardRef={cardRef} />
      {hasTargets ? (
        <ListGroup>
          <SwitchRow testID="share-paces" title="Include paces" sub="Off hides every pace and heart-rate number." value={paces} onChange={setPaces} />
        </ListGroup>
      ) : null}
      <View accessibilityRole="radiogroup" accessibilityLabel="Look" testID="share-look"
        style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <Text variant="subhead" tone="muted">Look</Text>
        {LOOKS.map((l) => (
          <Button key={l.look} label={l.label} small kind={look === l.look ? 'tonal' : 'secondary'} testID={`share-look-${l.look}`}
            accessibilityRole="radio" accessibilityState={{ selected: look === l.look }} onPress={() => setLook(l.look)} />
        ))}
      </View>
      {avail === false ? (
        <Text variant="footnote" tone="muted" testID="share-unavailable" style={{ minHeight: MIN_TOUCH, textAlignVertical: 'center' }}>
          Sharing isn’t available on this device.
        </Text>
      ) : (
        <Button kind="accent" icon="share" label="Share" full testID="share-send" disabled={avail === null || busy} onPress={share}
          accessibilityLabel={`Share this ${noun(session.type)} as an image`} />
      )}
      {status ? (
        <Text variant="footnote" tone="muted" testID="share-status" accessibilityLiveRegion="polite">{status}</Text>
      ) : null}
      <Button label="Close" testID="share-close" onPress={onClose} />
    </ScrollView>
  );
}
