// A race the calendar doesn't have, typed in. From the Coach it opens with the name and distance its message had.
import { Redirect, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';

import { useBuild } from '../../features/planBuilder/BuildProvider';
import { addRace, distWord } from '../../features/planBuilder/model';
import { RaceSheet } from '../../features/planBuilder/sheets';
import { LoadState } from '../../ui/StateViews';

export default function BuildRace() {
  const b = useBuild();
  const router = useRouter();
  const [known] = useState(b.coachRace);
  const { coachRaceAsked } = b;
  // Offered once: closing the sheet doesn't bring it back.
  useEffect(() => { coachRaceAsked(); }, [coachRaceAsked]);
  if (b.closed || b.failure) return <Redirect href="/build" />;
  if (!b.answers || !b.inputs) return <LoadState what="your races" failure={null} error={null} onRetry={b.retry} testID="build-race-sheet" />;
  const { answers, inputs } = b;
  return (
    <RaceSheet i={inputs} races={answers.races} known={known}
      onAdd={(r) => { b.did('add race', { dist: distWord(r.km) }); b.change(addRace(answers, inputs, { ...r, id: `u${Date.now()}` }), true); router.back(); }} />
  );
}
