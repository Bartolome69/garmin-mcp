// An app update waiting on the server is fetched and applied while the launch splash is still up,
// so the first thing seen is the current app. expo-updates alone downloads it in the background
// and shows it on the launch after (EAS Update's default), which looks like an old app that
// changes under you. Never rejects; resolves when there is nothing (more) to do. When an update
// is applied the app restarts and this check runs again, finding nothing.
type UpdatesModule = {
  isEnabled: boolean;
  checkForUpdateAsync: () => Promise<{ isAvailable: boolean }>;
  fetchUpdateAsync: () => Promise<{ isNew: boolean }>;
  reloadAsync: () => Promise<void>;
};

export async function applyLaunchUpdate(load: () => UpdatesModule = () => require('expo-updates') as UpdatesModule): Promise<void> {
  try {
    const updates = load();
    // Off in Expo Go, development builds and tests.
    if (!updates.isEnabled) return;
    if (!(await updates.checkForUpdateAsync()).isAvailable) return;
    if ((await updates.fetchUpdateAsync()).isNew) await updates.reloadAsync();
  } catch {
    // Offline or the update server didn't answer: the app that is here is what runs.
  }
}
