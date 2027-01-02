// The native app in each Daash Pro state says what the web app says, in the same order, from the same server answers.
// tests/fixtures/pro_parity.json is what the server sends (tests/pro_parity_test.py keeps it so), and pro_parity_words.json
// is what the web app draws from it (tests/app_pro_parity_test.js). What differs on purpose is listed here, and nothing else may.
import { describe, expect, it } from '@jest/globals';
import { cleanup, fireEvent, render, screen } from '@testing-library/react-native';
import type { ReactNode } from 'react';

import server from '../../../../tests/fixtures/pro_parity.json';
import web from '../../../../tests/fixtures/pro_parity_words.json';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { ConfidenceCard } from '../progress/ConfidenceCard';
import { ConfidenceSummary, ConfidenceView } from '../progress/ConfidenceView';
import type { ConfidenceAnswer } from '../progress/confidence';
import { Membership } from './Membership';
import { parsePro } from './pro';
import { BrokenConnection, ProTeaser, TrialCardOnToday } from './ProNotice';
import { ProMark } from './ProParts';
import { ProProvider } from './ProProvider';

type Words = { today: string[]; place: Record<string, string>; you: string[]; card: string[]; plan_card: string[]; confidence: string[]; progress: string[]; coach: string[] };
const SERVER = server as unknown as Record<string, { pro: unknown; confidence: ConfidenceAnswer; summary: ConfidenceAnswer }>;
const WEB = web as unknown as Record<string, Words>;
const APP_ONLY = ['links', 'portal', 'plan'];

/** The web sells Pro; the apps never say a price, and have no button or link for it. */
const SELLS = [/^(Annual|Monthly|2 months free)$/, /^£[\d.]+ a (month|year)$/, /^Get Daash Pro · /, /^Cancel any time\. Renews /, /^Manage subscription$/, /^Change your card or cancel\.$/];
const sells = (line: string) => SELLS.some((r) => r.test(line));
/** The same thing said in the same place, without the price in it. */
const unpriced = (line: string) => line.replace(/ · £4\.99 a month or £49 a year$/, '').replace(/^£4\.99 a month · renews /, 'Renews ');

/** One spelling: capitals, spaces and the shape of an apostrophe aren't words. */
const plain = (s: string) => s.replace(/[’‘]/g, "'").replace(/\s+/g, '').toLowerCase();
type Node = { type?: string; props?: Record<string, unknown>; children?: (Node | string)[] | null } | string | null;
/** Each block of text on the screen, top to bottom; nothing drawn inside a chart. */
function blocks(node: Node | Node[]): string[] {
  if (!node || typeof node === 'string') return [];
  if (Array.isArray(node)) return node.flatMap(blocks);
  if (node.type === 'Text') return [flat(node)];
  return (node.children ?? []).flatMap((c) => blocks(c as Node));
}
// Android draws its icons as letters of a font of their own (the private-use characters): not words.
const flat = (node: Node): string => (typeof node === 'string' ? node.replace(/[\uE000-\uF8FF]|[\u{F0000}-\u{10FFFF}]/gu, '') : (node?.children ?? []).map((c) => flat(c as Node)).join(''));

/** Draws it, and says what the web has that this hasn't (or has elsewhere), and what this has that the web hasn't. */
async function differs(ui: ReactNode, pro: unknown, want: string[], open?: string) {
  await render(<ThemeProvider><ProProvider initial={parsePro({ pro })}>{ui}</ProProvider></ThemeProvider>);
  if (open && screen.queryByTestId(open)) await fireEvent.press(screen.getByTestId(open));
  const said = blocks(screen.toJSON() as Node).filter((s) => s.trim());
  await cleanup();
  const all = said.map(plain).join(''), theirs = want.map(plain).join('');
  let at = 0;
  const missing = want.filter((line) => {
    const found = all.indexOf(plain(line), at);
    if (found >= 0) at = found + plain(line).length;
    return found < 0;
  });
  return { missing, extra: said.filter((s) => !theirs.includes(plain(s))) };
}
const SAME = { missing: [], extra: [] };

describe.each(Object.keys(SERVER))('%s', (state) => {
  const { pro: told, confidence, summary } = SERVER[state];
  const pro = Object.fromEntries(Object.entries(told as object).filter(([k]) => !APP_ONLY.includes(k)));
  const shown = (lines: string[]) => lines.filter((l) => !sells(l)).map(unpriced);

  it('Today', async () => {
    const at = (place: string) => Object.values(WEB[state].place).includes(place);
    const above = <><BrokenConnection /><TrialCardOnToday place="above" visible onConfidence={() => {}} onPro={() => {}} /></>;
    const below = <><TrialCardOnToday place="below" visible onConfidence={() => {}} onPro={() => {}} /><ProTeaser onPro={() => {}} /></>;
    expect(await differs(above, pro, at('above') ? shown(WEB[state].today) : [])).toEqual(SAME);
    expect(await differs(below, pro, at('below') ? shown(WEB[state].today) : [])).toEqual(SAME);
  });
  it('You', async () => {
    expect(await differs(<><BrokenConnection /><Membership pro={parsePro({ pro })} /></>, pro, shown(WEB[state].you))).toEqual(SAME);
  });
  it('the goal confidence card on You and Plan', async () => {
    expect(WEB[state].plan_card).toEqual(WEB[state].card);
    const ui = summary.state === 'ok' ? <ConfidenceCard answer={summary} onOpen={() => {}} /> : null;
    expect(await differs(ui, pro, WEB[state].card)).toEqual(SAME);
  });
  it('Goal confidence', async () => {
    const ui = <ConfidenceView answer={confidence} onTarget={async () => {}} onFeel={async () => confidence.feel!} onBuild={() => {}} />;
    expect(await differs(ui, pro, shown(WEB[state].confidence), 'confidence-how-toggle')).toEqual(SAME);
  });
  it('goal confidence on Progress', async () => {
    expect(await differs(<ConfidenceSummary answer={confidence} onOpen={() => {}} />, pro, WEB[state].progress)).toEqual(SAME);
  });
  it('the mark beside Coach', async () => {
    expect(await differs(<ProMark pro={parsePro({ pro })} />, pro, WEB[state].coach.filter((l) => /^(PRO|Pro trial)/.test(l)))).toEqual(SAME);
  });
});
