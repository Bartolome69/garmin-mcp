import { useConnections } from '../../../features/connections/ConnectionsProvider';
import { PriorityView } from '../../../features/connections/ConnectionsView';
import { Screen } from '../../../ui/Screen';

export default function PriorityScreen() {
  const c = useConnections();
  if (!c.vm) return <Screen testID="priority-missing" />;
  return (
    <PriorityView vm={c.vm} actions={{
      reorder: c.setPriority, keepApart: c.keepApart, mergeAgain: c.mergeAgain,
    }} />
  );
}
