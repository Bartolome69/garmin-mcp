// The two native modules the share sheet needs, loaded when first asked for, never at
// start-up: both are in Expo Go (Expo's bundled list), but if either is missing from a
// build the app must still start and the sheet say so quietly (io.ts: available() is false).
// The web build has no share target for a captured view, so native.web.ts answers null.
import type { ComponentRef, RefObject } from 'react';
import type { View } from 'react-native';

/** What a ref to a View holds in this React Native. */
export type CardView = ComponentRef<typeof View>;

export type NativeShare = {
  isAvailableAsync: () => Promise<boolean>;
  shareAsync: (uri: string, options: { mimeType: string; UTI: string; dialogTitle: string }) => Promise<void>;
  captureRef: (view: RefObject<CardView | null>, options: { format: 'png'; quality: number; result: 'tmpfile'; width: number; height: number }) => Promise<string>;
};

export function loadNative(): NativeShare | null {
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const sharing = require('expo-sharing') as Pick<NativeShare, 'isAvailableAsync' | 'shareAsync'>;
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const shot = require('react-native-view-shot') as Pick<NativeShare, 'captureRef'>;
    if (typeof sharing.shareAsync !== 'function' || typeof shot.captureRef !== 'function') return null;
    return { isAvailableAsync: sharing.isAvailableAsync, shareAsync: sharing.shareAsync, captureRef: shot.captureRef };
  } catch {
    return null;
  }
}
