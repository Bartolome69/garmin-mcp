// You › Training settings: units, week start, zones and threshold pace, as Garmin has them. On You itself
// from 3 Dec; a page of its own again since Dec 23, when You was made short.
import { localToday } from '../../../data/today';
import { useConnections } from '../../../features/connections/ConnectionsProvider';
import { TrainingRows } from '../../../features/connections/YouView';
import { StrengthSettingsRows } from '../../../features/strength/SettingsRows';
import { Page } from '../../../features/settings/SettingsViews';

export default function YouTraining() {
  const { vm } = useConnections();
  return <Page testID="training"><TrainingRows training={vm?.training} today={localToday()} /><StrengthSettingsRows /></Page>;
}
