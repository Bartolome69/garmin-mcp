// Progress's stack: the one screen for now (the race estimate, fitness and volume come with their screens).
import { TabStack } from '../../../ui/TabStack';

export const unstable_settings = { anchor: 'index' };

export default function ProgressLayout() {
  return <TabStack title="Progress" />;
}
