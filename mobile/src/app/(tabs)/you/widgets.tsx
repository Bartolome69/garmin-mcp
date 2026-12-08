import { inExpoGo } from '../../../data/sample';
import { WidgetsView } from '../../../features/widgets/WidgetsView';
import { usePreviewSnapshot } from '../../../features/widgets/WidgetSync';

// Widgets setup: the previews and how to add one. In Expo Go it says
// widgets need the store build (the widget bridge falls back to writing nowhere there).
export default function WidgetsScreen() {
  const snapshot = usePreviewSnapshot();
  return <WidgetsView snapshot={snapshot} expoGo={inExpoGo()} />;
}
