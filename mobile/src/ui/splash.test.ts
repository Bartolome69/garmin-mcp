// The launch splash's minimum time on screen (ui/splash.ts), and its native look (app.json).
import { describe, expect, it } from '@jest/globals';
import fs from 'fs';
import path from 'path';

import { colors } from '../theme/calm';
import { SPLASH_FADE_MS, SPLASH_MAX_MS, SPLASH_MIN_MS, splashWait } from './splash';

const ROOT = path.join(__dirname, '..', '..');

describe('splashWait', () => {
  it('waits out the rest of the minimum when the app is ready early', () => {
    expect(splashWait(1000, 1200)).toBe(SPLASH_MIN_MS - 200);
  });
  it('hides at once when the minimum has already passed', () => {
    expect(splashWait(1000, 1000 + SPLASH_MIN_MS)).toBe(0);
    expect(splashWait(1000, 5000)).toBe(0);
  });
  it('never waits longer than the minimum, even if the clock went backwards', () => {
    expect(splashWait(2000, 1000)).toBe(SPLASH_MIN_MS);
  });
});

describe('launch timing', () => {
  it('lifts within 2 s with a 200 ms fade', () => {
    expect(SPLASH_MAX_MS).toBe(2000);
    expect(SPLASH_FADE_MS).toBe(200);
    expect(SPLASH_MIN_MS).toBeLessThan(SPLASH_MAX_MS);
  });
});

// The native splash: the red "Daash" wordmark on the app's ground, the same in light and dark mode,
// so nothing changes colour between the splash, the root view and Today.
describe('native splash config', () => {
  type SplashProps = { backgroundColor: string; image: string; imageWidth: number; resizeMode: string;
    dark?: unknown; android: { dark: { backgroundColor: string; image: string } } };
  const app = JSON.parse(fs.readFileSync(path.join(ROOT, 'app.json'), 'utf8')) as {
    expo: { backgroundColor: string; splash?: unknown; ios: { splash?: unknown }; android: { splash?: unknown };
      plugins: (string | [string, unknown])[] } };
  const entry = app.expo.plugins.find((p) => Array.isArray(p) && p[0] === 'expo-splash-screen') as [string, SplashProps];
  const props = entry[1];
  const IMAGE = './assets/splash/splash-wordmark.png';

  // iOS gets no dark block: one there makes expo-splash-screen set UIUserInterfaceStyle to Automatic,
  // and the app's system UI (keyboard, alerts) would then follow a light-mode phone. One splash is the same in both modes.
  it('is the wordmark on ground, light and dark alike', () => {
    expect(props).toEqual({
      backgroundColor: colors.bg, image: IMAGE, imageWidth: 200, resizeMode: 'contain',
      android: { dark: { backgroundColor: colors.bg, image: IMAGE } },
    });
    expect(props.dark).toBeUndefined();
    expect(colors.bg).toBe('#161614');
  });
  it('sits on a root view of the same colour, with no legacy splash config', () => {
    expect(app.expo.backgroundColor).toBe(colors.bg);
    expect(app.expo.splash).toBeUndefined();
    expect(app.expo.ios.splash).toBeUndefined();
    expect(app.expo.android.splash).toBeUndefined();
  });
  it('ships the 1024 px square wordmark and no old splash image', () => {
    const png = fs.readFileSync(path.join(ROOT, IMAGE));
    expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([1024, 1024]);
    // Tagged sRGB: untagged, the iOS launch screen drew the red as a brighter #F1000D, then it jumped to #DD2C25.
    expect(png.includes(Buffer.from('iCCP'))).toBe(true);
    expect(fs.existsSync(path.join(ROOT, 'assets', 'splash-icon.png'))).toBe(false);
    expect(fs.existsSync(path.join(ROOT, 'assets', 'splash-wordmark.png'))).toBe(false);
  });
});
