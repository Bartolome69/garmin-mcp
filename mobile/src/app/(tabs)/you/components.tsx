// The component catalogue (features/catalogue): development builds and sample bundles only
// (EXPO_PUBLIC_DAASH_FIXTURE=1, the web build the layout checks draw); anyone else goes back to You.
import { Redirect } from 'expo-router';

import { devBuild, fixtureEnv } from '../../../data/sample';
import { CatalogueView } from '../../../features/catalogue/CatalogueView';

export default function YouComponents() {
  if (!devBuild() && !fixtureEnv()) return <Redirect href="/you" />;
  return <CatalogueView actions={{ press: () => {} }} />;
}
