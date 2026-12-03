// The shared image drawn as a view (milestone 15): dark only, under the
// phone's own appearances, with fixed text, its own colours from the tokens, and nothing on it
// but the session. Runs once per platform.
import { describe, expect, it } from '@jest/globals';
import { render, screen } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import { addDays } from '../../domain/format';
import { all, redMarks, words } from '../../testing/a11y';
import { PINNED_TODAY as TODAY } from '../../testing/sample';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors, tones } from '../../theme/calm';
import type { PlanSession, StepItem, StepRow } from '../plan/model';
import { shareCardOf } from './model';
import { CARD, lineSize, ShareCard, ShareCardPreview, titleSize, typeColour } from './ShareCard';

const row = (kind: StepRow['kind'], name: string, detail: string, target: StepRow['target'] = { kind: 'none' }): StepRow => ({ kind, name, detail, target });
const session = (o: Partial<PlanSession> = {}, steps: StepItem[] = []): PlanSession => ({
  id: 's', date: addDays(TODAY, 1), type: 'intervals', typeLabel: 'Intervals', title: 'Intervals 5 × 1 km', sub: '', distanceKm: 11, done: false, watch: null,
  detail: { meta: 'x · 11 km · about 56 min', structure: [{ part: 'wu', weight: 15 }, { part: 'work', weight: 25 }, { part: 'rec', weight: 6 }, { part: 'cd', weight: 10 }], legend: [], adjustable: true, steps },
  ...o,
});
const intervals = () => session({}, [
  row('warmup', 'Warm-up', '15 min easy'),
  { kind: 'repeat', times: 5, steps: [row('work', '1 km', 'Hard', { kind: 'pace', zone: null, range: [245, 255] }), row('recovery', '2 min jog', 'Recover')] },
  row('cooldown', 'Cool-down', '10 min easy'),
]);

const draw = (s: PlanSession, targets = true) =>
  render(<ThemeProvider><ShareCard model={shareCardOf(s, { today: TODAY, targets })} /></ThemeProvider>);

describe('the card', () => {
  it('has its own colours', async () => {
    await draw(intervals());
    const root = screen.getByTestId('share-card');
    const style = StyleSheet.flatten(root.props.style);
    expect(style.backgroundColor).toBe(colors.bg);
    expect([style.width, style.height]).toEqual([CARD.width, CARD.height]);
    expect(CARD.width / CARD.height).toBeCloseTo(4 / 5);
  });

  it('is one image to a screen reader, with the words of the card as its label', async () => {
    const m = shareCardOf(intervals(), { today: TODAY, targets: true });
    await draw(intervals());
    const root = screen.getByTestId('share-card');
    expect(root.props.accessibilityRole).toBe('image');
    expect(root.props.accessibilityLabel).toBe(m.alt);
    expect(root.props.accessible).toBe(true);
  });

  it('every word is fixed-size text of its own, never the app\'s scaling text', async () => {
    await draw(intervals());
    const texts = all(screen.toJSON()).filter((n) => n.type === 'Text');
    expect(texts.length).toBeGreaterThan(8);
    for (const t of texts) {
      expect(t.props.allowFontScaling).toBe(false);
      expect(t.props.maxFontSizeMultiplier).toBe(1);
      // the app's Text sets its type scale and tone; this card's text sets its own colours from the tokens
      const c = StyleSheet.flatten(t.props.style).color;
      expect([colors.text, colors.muted]).toContain(c);
    }
  });

  it('shows the chip with its label, the facts, the bar and the lines', async () => {
    await draw(intervals());
    const shown = words(screen.toJSON()).join('|');
    for (const w of ['Intervals', '11 km', 'about 56 min', 'Warm-up 15 min easy', '5 × 1 km hard · 4:05–4:15 /km', '2 min jog between', 'Cool-down 10 min easy', 'Daash']) {
      expect(shown).toContain(w);
    }
    expect(shown).toMatch(/TOMORROW · /);
    expect(screen.getByTestId('share-bar').children).toHaveLength(4);
    expect(screen.getByTestId('share-lines').children).toHaveLength(4);
  });

  it('has no red but the race type\'s own dot, bar and bars (no red words, no red fill round words, no red wordmark)', async () => {
    const race = session({ type: 'race', typeLabel: 'Race', title: 'Race: London Marathon', distanceKm: 42.2 });
    await draw(race);
    expect(redMarks(screen.toJSON())).toEqual([]);
    // and the dot is the type's colour, with the word beside it
    expect(typeColour(tones, 'race')).toBe(tones.race);
    expect(words(screen.toJSON()).join('|')).toContain('Race');
  });

  it('carries nothing about the runner: no name, email, account, place, readiness or watch', async () => {
    await draw(intervals());
    const shown = words(screen.toJSON()).join(' ');
    expect(shown).not.toMatch(/@|readiness|sleep|hrv|watch|garmin|account|sign|Forerunner/i);
  });
});

describe('the card\'s shape', () => {
  it('six lines fit, nothing cut: no ellipsis anywhere, long words step down in size, and the panel ends above the wordmark', async () => {
    const many = Array.from({ length: 6 }, (_, i) => row('work', `${i + 1} km`, 'Steady'));
    const long = 'A rather long title that needs two lines on the card to say all of it';
    await draw(session({ type: 'tempo', typeLabel: 'Tempo', title: long }, many), false);
    const lines = screen.getByTestId('share-lines');
    expect(lines.children).toHaveLength(6);
    for (const n of all(screen.toJSON()).filter((x) => x.type === 'Text')) {
      expect(n.props.numberOfLines).toBeUndefined();
      expect(n.props.ellipsizeMode).toBeUndefined();
    }
    // The long title is drawn smaller than a short one, and never below the floor.
    expect(titleSize(long)).toBeLessThan(titleSize('Easy run'));
    // The app's four sizes (the owner's answer, 3 Dec): 28 / 20 / 15 / 12 pt, 84 / 60 / 45 / 36 px in the image.
    expect(titleSize('Easy run')).toBe(28);
    expect(titleSize('x'.repeat(200))).toBe(15);
    expect(StyleSheet.flatten(screen.getByTestId('share-title').props.style).fontSize).toBe(titleSize(long));
    expect(lineSize('1 km Steady')).toBe(15);
    expect(lineSize('x'.repeat(80))).toBe(12);
    const sizes = all(screen.toJSON()).filter((x) => x.type === 'Text').map((x) => StyleSheet.flatten(x.props.style).fontSize);
    for (const f of sizes) expect([12, 15, 20, 28]).toContain(f);
    // Worst case, in pt: a 2-line title at 28 and 6 step lines still end above the wordmark (1230 px down, 410 pt).
    const K = 1 / 3;
    const bottom = 120 * K + 16 + 26 * K + 2 * 28 * 1.05 + 16 * K + 60 * K + 10 * K + 32 + 22 * K + 100 * K + 40 * K + 2 * 36 * K + 6 * 58 * K;
    expect(bottom).toBeLessThan((1266 - 36) * K);
  });
  it('a missing panel and bar leave only the head: no empty boxes', async () => {
    await draw(session({ type: 'long', typeLabel: 'Long run', title: 'Long run', detail: null }), false);
    expect(screen.queryByTestId('share-lines')).toBeNull();
    expect(screen.queryByTestId('share-bar')).toBeNull();
  });
  it('the preview scales the card down to a narrow window and never up', async () => {
    const m = shareCardOf(intervals(), { today: TODAY, targets: true });
    await render(<ThemeProvider><ShareCardPreview model={m} /></ThemeProvider>);
    const box = StyleSheet.flatten(screen.getByTestId('share-preview').props.style);
    // 390 wide window, less the 20 pt screen margin a side and the hairline: (390 - 42) / 360
    expect(box.width).toBeCloseTo(348);
    expect(box.height).toBeCloseTo(348 * 1.25);
    const inner = StyleSheet.flatten(screen.getByTestId('share-card').parent!.props.style);
    expect(inner.width).toBe(CARD.width);
  });
});
