// Screenshot harness only (scripts/pixel-shots.js): a web export showing sample data, opened with `?insets=pixel`,
// draws with a Pixel 10's safe area (a 48 px status bar, a 24 px gesture bar), because a browser's own insets are 0.
// Inert everywhere else: a native build (iOS or Android) never reads it, and nor does a web page without the switch
// or without sample data. Read once, at launch: the router drops the query on the first navigation.
import { Platform } from 'react-native';
import type { EdgeInsets } from 'react-native-safe-area-context';

/** A Pixel 10 with gesture navigation, in dp. */
export const PIXEL_INSETS: EdgeInsets = { top: 48, bottom: 24, left: 0, right: 0 };

/** The insets the switch asks for, or null: only on the web, only with sample data, only with `?insets=pixel`. */
export function insetsFor(os: string, sample: boolean, search: string): EdgeInsets | null {
  if (os !== 'web' || !sample) return null;
  return new URLSearchParams(search).get('insets') === 'pixel' ? PIXEL_INSETS : null;
}

let launchSearch: string | undefined;
export function webSearch(): string {
  if (launchSearch === undefined) {
    const loc = (globalThis as { location?: { search?: string } }).location;
    launchSearch = typeof loc?.search === 'string' ? loc.search : '';
  }
  return launchSearch;
}

/** This launch's simulated insets (see insetsFor), or null. */
export function simulatedInsets(sample: boolean, os: string = Platform.OS): EdgeInsets | null {
  if (os !== 'web') return null;
  return insetsFor(os, sample, webSearch());
}

/** An answer the screenshot harness put on the page (scripts/progress-deeper-shots.js), to draw in place of the sample's. Web and sample data only. */
export function harnessAnswer<T>(name: string, sample: boolean, os: string = Platform.OS): T | null {
  if (os !== 'web' || !sample) return null;
  return (globalThis as { daashHarness?: Record<string, T> }).daashHarness?.[name] ?? null;
}
