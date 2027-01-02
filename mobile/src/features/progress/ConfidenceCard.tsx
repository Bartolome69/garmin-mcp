// The goal confidence score on Today, Plan and You, the web app's card (app.js confFill): the score, its band and the race,
// opening the whole screen. With Pro or the trial it has the badge and a gold top. Shown where the web shows it: to
// someone who has Pro, or is offered it, once there is a score. Progress has its own, fuller card (ConfidenceView.tsx).
import { useEffect, useMemo, useRef } from 'react';
import { View } from 'react-native';

import { getJson } from '../../api/client';
import { useResource, type Cached, type ResourceStore } from '../../data/resource';
import { sampleData } from '../../data/sample';
import { useDb } from '../../db/DbContext';
import { kv } from '../../db/kv';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import { hasPro, shownSample } from '../pro/pro';
import { ProBadge, useProEdge, WithMark } from '../pro/ProParts';
import { usePro } from '../pro/ProProvider';
import { useLevelColor } from './levelColor';
import type { ConfidenceAnswer } from './confidence';

const KEY = 'confidence-summary';
// The answer alone, with nothing worked out for it: the past weeks wait for the whole screen.
const source = async (): Promise<ConfidenceAnswer> => (sampleData() ? shownSample() : getJson<ConfidenceAnswer>('/app/api/v1/confidence?summary=1'));

/** The answer to draw, or null while there is none, no score, or nothing of Pro for them. Asked for again each time the screen is opened. */
export function useConfidenceCard(focused: boolean): ConfidenceAnswer | null {
  const pro = usePro();
  const db = useDb();
  const shown = hasPro(pro) || !!pro?.gates.includes('confidence');
  const store = useMemo<ResourceStore<ConfidenceAnswer> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<ConfidenceAnswer>>(KEY),
    save: (value) => kv(db).set(KEY, value),
  } : undefined, [db]);
  const { data, refresh } = useResource(source, store, undefined, { enabled: shown && focused, key: KEY });
  const opened = useRef(false);
  useEffect(() => {
    if (shown && focused && opened.current) void refresh();
    if (focused) opened.current = true;
  }, [shown, focused, refresh]);
  return shown && data?.state === 'ok' && data.score_said ? data : null;
}

export function ConfidenceCard({ answer, onOpen }: { answer: ConfidenceAnswer; onOpen: () => void }) {
  const pro = hasPro(usePro());
  const edge = useProEdge(pro);
  const color = useLevelColor();
  const race = answer.race ? `${answer.race.name} · ${answer.race.date_said}` : null;
  return (
    <Card variant="row" testID="confidence-card" onPress={onOpen} style={edge}
      label={[`Goal confidence${pro ? ', in Daash Pro' : ''}. ${answer.score_said} of 100, ${answer.band_said}`, race].filter(Boolean).join('. ')}>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 14, rowGap: 6 }}>
        <Text variant="t28" numeric>{answer.score_said}<Text variant="t12" tone="text2">{' of 100'}</Text></Text>
        <View style={{ flexGrow: 1, flexShrink: 1, flexBasis: 150, minWidth: 0, gap: 2 }}>
          <WithMark mark={pro ? <ProBadge /> : null}><Text variant="t15" weight="semibold">Goal confidence</Text></WithMark>
          <Text variant="t15" weight="semibold" style={{ color: color(answer.band) }}>{answer.band_said}</Text>
          {race ? <Text variant="t12" tone="text2" numeric>{race}</Text> : null}
        </View>
      </View>
    </Card>
  );
}
