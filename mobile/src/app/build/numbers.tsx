// The runner's own numbers, put right: only for this plan.
import { Redirect, useRouter } from 'expo-router';

import { useBuild } from '../../features/planBuilder/BuildProvider';
import { NumbersSheet } from '../../features/planBuilder/sheets';
import { LoadState } from '../../ui/StateViews';

export default function BuildNumbers() {
  const b = useBuild();
  const router = useRouter();
  if (b.closed || b.failure) return <Redirect href="/build" />;
  if (!b.answers || !b.inputs) return <LoadState what="your running" failure={null} error={null} onRetry={b.retry} testID="build-numbers-sheet" />;
  const { answers, inputs } = b;
  return (
    <NumbersSheet a={answers} i={inputs}
      onSave={(n) => { b.did('numbers', { typed: inputs.none ? 'yes' : 'no' }); b.change({ ...answers, ...n }); router.back(); }} />
  );
}
