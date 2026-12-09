/**
 * How tall the Coach composer is: it grows with what's typed, like the web app's chat box,
 * up to 140pt or 30% of the visible screen (whichever is less, so a long message never
 * pushes the thread off a short screen with the keyboard up), then scrolls inside.
 */
export const COMPOSER_MAX = 140;

export function composerMaxHeight(visibleHeight: number, min: number): number {
  return Math.max(min, Math.min(COMPOSER_MAX, Math.round(visibleHeight * 0.3)));
}

/** contentHeight is the input's own content size (text plus its padding), 0 before the first measure. */
export function composerHeight(contentHeight: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, Math.ceil(contentHeight)));
}
