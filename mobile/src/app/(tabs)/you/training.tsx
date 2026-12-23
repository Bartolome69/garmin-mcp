// You › Training settings: units, week start, zones, threshold pace and goal race, as Garmin has them. On You itself
// from 3 Dec; a page of its own again since Dec 23, when You was made short.
import { localToday } from '../../../data/today';
import { useConnections } from '../../../features/connections/ConnectionsProvider';
import { TrainingRows } from '../../../features/connections/YouView';
import { Page } from '../../../features/settings/SettingsViews';

export default function YouTraining() {
  const { vm } = useConnections();
  return <Page testID="training"><TrainingRows training={vm?.training} today={localToday()} /></Page>;
}
