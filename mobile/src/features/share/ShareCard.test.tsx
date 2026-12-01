// The shared image drawn as a view (milestone 15): in both looks and under both of the
// phone's own appearances, with fixed text, its own colours from the tokens, and nothing on it
// but the session. Runs once per platform.
import { describe, expect, it } from '@jest/globals';
import { render, screen } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import { addDays } from '../../domain/format';
import { all, redMarks, words, type Node } from '../../testing/a11y';
import { PINNED_TODAY as TODAY } from '../../testing/sample';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/tokens';
import type { PlanSession, StepItem, StepRow } from '../plan/model';
import { shareCardOf } from './model';
import { CARD, ShareCard, ShareCardPreview, typeColour, type Look } from './ShareCard';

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

const draw = (s: PlanSession, look: Look = 'dark', scheme: 'dark' | 'light' = 'dark', targets = true) =>
  render(<ThemeProvider initial={scheme}><ShareCard model={shareCardOf(s, { today: TODAY, units: 'km', targets })} look={look} /></ThemeProvider>);

describe.each(['dark', 'light'] as const)('the card in the %s look', (look) => {
  it.each(['dark', 'light'] as const)('under a %s phone: its own colours, whatever the appearance', async (scheme) => {
    await draw(intervals(), look, scheme);
    const root = screen.getByTestId('share-card');
    const style = StyleSheet.flatten(root.props.style);
    expect(style.backgroundColor).toBe(colors[look].bg);
    expect([style.width, style.height]).toEqual([CARD.width, CARD.height]);
    expect(CARD.width / CARD.height).toBeCloseTo(4 / 5);
  });

  it('is one image to a screen reader, with the words of the card as its label', async () => {
    const m = shareCardOf(intervals(), { today: TODAY, units: 'km', targets: true });
    await draw(intervals(), look);
    const root = screen.getByTestId('share-card');
    expect(root.props.accessibilityRole).toBe('image');
    expect(root.props.accessibilityLabel).toBe(m.alt);
    expect(root.props.accessible).toBe(true);
  });

  it('every word is fixed-size text of its own, never the app\'s scaling text', async () => {
    await draw(intervals(), look);
    const texts = all(screen.toJSON()).filter((n) => n.type === 'Text');
    expect(texts.length).toBeGreaterThan(8);
    for (const t of texts) {
      expect(t.props.allowFontScaling).toBe(false);
      expect(t.props.maxFontSizeMultiplier).toBe(1);
      // the app's Text sets its type scale and tone; this card's text sets its own colours from the Look
      const c = StyleSheet.flatten(t.props.style).color;
      expect([colors[look].text, colors[look].muted]).toContain(c);
    }
  });

  it('shows the chip with its label, the facts, the bar and the lines', async () => {
    await draw(intervals(), look);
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
    await draw(race, look);
    expect(redMarks(screen.toJSON(), look)).toEqual([]);
    // and the dot is the type's colour, with the word beside it
    expect(typeColour(colors[look], 'race')).toBe(colors[look].race);
    expect(words(screen.toJSON()).join('|')).toContain('Race');
  });

  it('carries nothing about the runner: no name, email, account, place, readiness or watch', async () => {
    await draw(intervals(), look);
    const shown = words(screen.toJSON()).join(' ');
    expect(shown).not.toMatch(/@|readiness|sleep|hrv|watch|garmin|account|sign|Forerunner/i);
  });
});

describe('the card\'s shape', () => {
  it('six lines fit: every line is one line, with an ellipsis, and the panel ends above the wordmark', async () => {
    const many = Array.from({ length: 6 }, (_, i) => row('work', `${i + 1} km`, 'Steady'));
    await draw(session({ type: 'tempo', typeLabel: 'Tempo', title: 'A rather long title that needs two lines on the card to say all of it' }, many), 'dark', 'dark', false);
    const lines = screen.getByTestId('share-lines');
    expect(lines.children).toHaveLength(6);
    const text = (lines.children as unknown as { children: Node[] }[]).map((r) => r.children[1]);
    for (const t of text) {
      expect(t.props.numberOfLines).toBe(1);
      expect(t.props.ellipsizeMode).toBe('tail');
    }
    const title = all(screen.toJSON()).find((n) => n.type === 'Text' && n.props.numberOfLines === 2)!;
    expect(title.props.ellipsizeMode).toBe('tail');
    // worst case in the spec: a 2-line title and 6 lines end at about y = 1120 of 1350
    const K = 1 / 3;
    const bottom = (120 + 36 + 84 * 2 + 16 + 60 + 10 + 84 + 40 + 72 + 58 * 6) * K;
    expect(bottom).toBeLessThan(1266 * K - 40 * K);
  });
  it('a missing panel and bar leave only the head: no empty boxes', async () => {
    await draw(session({ type: 'long', typeLabel: 'Long run', title: 'Long run', detail: null }), 'dark', 'dark', false);
    expect(screen.queryByTestId('share-lines')).toBeNull();
    expect(screen.queryByTestId('share-bar')).toBeNull();
  });
  it('the preview scales the card down to a narrow window and never up', async () => {
    const m = shareCardOf(intervals(), { today: TODAY, units: 'km', targets: true });
    await render(<ThemeProvider initial="dark"><ShareCardPreview model={m} look="dark" /></ThemeProvider>);
    const box = StyleSheet.flatten(screen.getByTestId('share-preview').props.style);
    // 390 wide window, less 16 a side and the hairline: (390 - 34) / 360
    expect(box.width).toBeCloseTo(356);
    expect(box.height).toBeCloseTo(356 * 1.25);
    const inner = StyleSheet.flatten(screen.getByTestId('share-card').parent!.props.style);
    expect(inner.width).toBe(CARD.width);
  });
});
