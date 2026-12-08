// Who is asking (Dec 4): the platform and app version, on every request, and nothing else about the person.
import { describe, expect, it } from '@jest/globals';
import Constants from 'expo-constants';
import { Platform } from 'react-native';

import { appVersion, identityHeaders, platformName } from './identity';

describe('identity headers', () => {
  it('says ios or android, the way the server reads it', () => {
    expect(platformName()).toBe(Platform.OS);
    expect(['ios', 'android']).toContain(identityHeaders()['X-Daash-Platform']);
  });
  it('carries the app version from the config, short enough for the server to keep', () => {
    expect(appVersion()).toBe(String(Constants.expoConfig?.version ?? '').slice(0, 20));
    if (appVersion()) expect(identityHeaders()['X-Daash-App-Version']).toBe(appVersion());
    expect(appVersion().length).toBeLessThanOrEqual(20);
  });
  it('is only those two headers', () => {
    expect(Object.keys(identityHeaders()).every((k) => ['X-Daash-Platform', 'X-Daash-App-Version'].includes(k))).toBe(true);
  });
});
