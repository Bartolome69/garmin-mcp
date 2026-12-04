// Who is asking, for the server's own counts (Dec 4): the platform and the app's version, sent on
// every request, so a coach message or a feedback note can be told apart by iPhone or Android and
// by build. Two small words and nothing about the person; the server adds the person's language.
import Constants from 'expo-constants';
import { Platform } from 'react-native';

/** "ios" or "android"; nothing on the web build (a browser preview isn't either). */
export function platformName(): 'ios' | 'android' | null {
  return Platform.OS === 'ios' || Platform.OS === 'android' ? Platform.OS : null;
}

/** The app's version from its config ("1.0.0"), at most 20 characters; empty when unknown. */
export function appVersion(): string {
  return String(Constants.expoConfig?.version ?? '').slice(0, 20);
}

/** The headers every native request carries. */
export function identityHeaders(): Record<string, string> {
  const platform = platformName();
  const version = appVersion();
  return { ...(platform ? { 'X-Daash-Platform': platform } : {}), ...(version ? { 'X-Daash-App-Version': version } : {}) };
}
