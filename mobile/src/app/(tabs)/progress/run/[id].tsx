// A recorded run, from Progress's Longest run tile.
import { useLocalSearchParams } from 'expo-router';

import { RunScreen } from '../../../../features/run/RunScreen';

export default function ProgressRun() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <RunScreen id={id} />;
}
