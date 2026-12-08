// The share sheet (milestone 15): the card as it will be sent, "Include paces" (only when the
// session has paces, heart-rate or power targets), Share, Close.
// Share is the sheet's one accent primary (the small Share on a card is tonal, a shortcut to this sheet). The picture is
// captured from the card on screen, here on the phone; nothing about the session goes to a
// server. A cancelled share is silent; a failure is said once, quietly.
import { useEffect, useMemo, useRef, useState } from 'react';
import { ScrollView } from 'react-native';

import { track } from '../../analytics/analytics';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { ListGroup, SwitchRow } from '../../ui/List';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { layout } from '../../theme/calm';
import type { PlanSession } from '../plan/model';
import { useShareIO } from './io';
import type { CardView } from './native';
import { hasTargetsIn, noun, shareCardOf } from './model';
import { ShareCardPreview } from './ShareCard';

/** Where a share was started: the icon on Today's Next card, the icon on a Plan row, or a session's own screen. */
export type ShareSource = 'today_card' | 'plan_row' | 'session';
export const SHARE_SOURCES: ShareSource[] = ['today_card', 'plan_row', 'session'];

export function ShareSheet({ session, today, source, onClose }: {
  session: PlanSession; today: string; source: ShareSource; onClose: () => void;
}) {
  const { colors } = useTheme();
  const io = useShareIO();
  const cardRef = useRef<CardView>(null);
  // Neither choice is remembered: each time, paces on (when there are any) and the dark card.
  const [paces, setPaces] = useState(true);
  const [avail, setAvail] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const hasTargets = hasTargetsIn(session);
  const targets = paces && hasTargets;
  const model = useMemo(() => shareCardOf(session, { today, targets }), [session, today, targets]);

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
      track('share_session', { source, include_targets: targets });
    } catch {
      setStatus('Sharing didn’t work. Try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScrollView testID="share-sheet" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingVertical: 16, gap: layout.cardGap }}>
      <ShareCardPreview model={model} cardRef={cardRef} />
      {hasTargets ? (
        <ListGroup>
          <SwitchRow testID="share-paces" title="Include paces" sub="Off hides every pace and heart-rate number." value={paces} onChange={setPaces} />
        </ListGroup>
      ) : null}
      {avail === false ? (
        <Text variant="t12" tone="muted" testID="share-unavailable" style={{ minHeight: MIN_TOUCH, textAlignVertical: 'center' }}>
          Sharing isn’t available on this device.
        </Text>
      ) : (
        <Button kind="primary" icon="share" label="Share" full testID="share-send" disabled={avail === null || busy} onPress={share}
          accessibilityLabel={`Share this ${noun(session.type)} as an image`} />
      )}
      {status ? (
        <Text variant="t12" tone="muted" testID="share-status" accessibilityLiveRegion="polite">{status}</Text>
      ) : null}
      <Button label="Close" testID="share-close" onPress={onClose} />
    </ScrollView>
  );
}
