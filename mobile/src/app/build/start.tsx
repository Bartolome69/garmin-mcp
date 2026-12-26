// When the plan starts: every Monday it could, soonest first. Picking one closes the sheet.
import { Redirect, useRouter } from 'expo-router';
import { useEffect } from 'react';

import { useBuild } from '../../features/planBuilder/BuildProvider';
import { goalRace } from '../../features/planBuilder/model';
import { StartSheet } from '../../features/planBuilder/sheets';
import { LoadState } from '../../ui/StateViews';

export default function BuildStartDay() {
  const b = useBuild();
  const router = useRouter();
  // Opened straight from its link: the dates are asked for here.
  const { enter } = b;
  const missing = !!b.answers && !b.plan.start;
  useEffect(() => { if (missing) enter('3'); }, [missing, enter]);
  if (b.closed || b.failure) return <Redirect href="/build" />;
  if (!b.answers || !b.inputs || !b.plan.start) return <LoadState what="the start dates" failure={null} error={b.problem} onRetry={() => b.enter('3')} testID="build-start-sheet" />;
  const { start } = b.plan;
  return (
    <StartSheet start={start} goal={goalRace(b.answers, b.inputs)?.name ?? null}
      onPick={(date, k) => { if (date !== start.date) b.pickStart(k ? date : null, k); router.back(); }} />
  );
}
