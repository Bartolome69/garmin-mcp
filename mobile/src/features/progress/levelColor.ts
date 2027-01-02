// Readiness's own colours, the web app's too (design/shared-colors.json). Always beside the word, never on their own, and
// never Pro's gold.
import { useTheme } from '../../theme/ThemeProvider';

export function useLevelColor() {
  const { colors } = useTheme();
  return (level?: string | null): string => (level === 'on_track' ? colors.statusOnTrack : level === 'building' ? colors.statusBuilding : level === 'behind' ? colors.statusBehind : colors.text);
}
