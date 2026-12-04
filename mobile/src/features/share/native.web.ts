// The web build (the screenshots and `expo export --platform web`) has no system share
// sheet to hand a captured view to: the sheet says so. Metro picks this file over native.ts
// on web, so the capture library, which needs html2canvas on web, is never bundled there.
import type { NativeShare } from './native';

export type { NativeShare };

export function loadNative(): NativeShare | null {
  return null;
}
