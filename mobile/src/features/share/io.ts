// Capturing the card and handing it to the system share sheet, behind one small interface
// so the sheet and its tests never touch a native module (milestone 15). The device
// implementation uses react-native-view-shot and expo-sharing; the fake records what it was
// asked and can be told to fail, cancel or be unavailable.
import { createContext, useContext, type RefObject } from 'react';
import { PixelRatio, Platform } from 'react-native';
import { loadNative, type CardView } from './native';

export interface ShareIO {
  /** Is there a share target on this device (false on web and on a simulator without one)? */
  available(): Promise<boolean>;
  /** The card as a PNG file: the file's URI. */
  capture(ref: RefObject<CardView | null>): Promise<string>;
  /** Opens the system share sheet with the file. Resolves when it closes, sent or cancelled. */
  share(uri: string): Promise<void>;
}

/** The image is 1080 x 1350 px (4:5), whatever the phone's own density. */
export const IMAGE_PX = { width: 1080, height: 1350 } as const;

/**
 * What to ask react-native-view-shot for. Android takes pixels and scales the bitmap to them.
 * iOS takes points and draws at the device's scale (3x on most iPhones, 2x on others), so
 * asking it for 1080 x 1350 would give 3240 x 4050 px with the card stretched; ask for the
 * points that come to exactly 1080 x 1350 px at that scale (360 x 450 pt at 3x).
 */
export function captureSize(os: string = Platform.OS, ratio: number = PixelRatio.get()): { width: number; height: number } {
  if (os !== 'ios') return { ...IMAGE_PX };
  const scale = ratio > 0 ? ratio : 1;
  return { width: IMAGE_PX.width / scale, height: IMAGE_PX.height / scale };
}

const fileUri = (uri: string): string => (uri.startsWith('/') ? `file://${uri}` : uri);

export class DeviceShareIO implements ShareIO {
  async available(): Promise<boolean> {
    const n = loadNative();
    if (!n) return false;
    try { return await n.isAvailableAsync(); } catch { return false; }
  }

  async capture(ref: RefObject<CardView | null>): Promise<string> {
    const n = loadNative();
    if (!n) throw new Error('Capturing a view isn’t available here');
    return fileUri(await n.captureRef(ref, { format: 'png', quality: 1, result: 'tmpfile', ...captureSize() }));
  }

  async share(uri: string): Promise<void> {
    const n = loadNative();
    if (!n) throw new Error('Sharing isn’t available here');
    await n.shareAsync(uri, { mimeType: 'image/png', UTI: 'public.png', dialogTitle: 'Share session' });
  }
}

/** For development without a device and for tests: records every call, and fails when told to. */
export class FakeShareIO implements ShareIO {
  captured: { hadView: boolean }[] = [];
  shared: string[] = [];
  constructor(private o: { available?: boolean; captureFails?: boolean; shareFails?: boolean; uri?: string } = {}) {}
  async available() { return this.o.available ?? true; }
  async capture(ref: RefObject<CardView | null>) {
    this.captured.push({ hadView: ref.current != null });
    if (this.o.captureFails) throw new Error('capture failed');
    return this.o.uri ?? 'file:///tmp/daash-session.png';
  }
  async share(uri: string) {
    this.shared.push(uri);
    if (this.o.shareFails) throw new Error('share failed');
  }
}

/** Provided at the root of a test app; the app itself uses the device's. */
export const ShareIOContext = createContext<ShareIO>(new DeviceShareIO());
export const useShareIO = (): ShareIO => useContext(ShareIOContext);
