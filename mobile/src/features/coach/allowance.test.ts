// Today's Coach messages: when the count shows, what it says, and that nothing in it speaks of anything for sale.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from '@jest/globals';

import { allowanceOf, isOut, leftWords, OUT_STAYS, outWords, spent } from './allowance';

const free = (left: number, cap = 3) => ({ cap, used: cap - left, left, free: true });
const day = (used: number) => ({ cap: 30, used, left: 30 - used, free: false });

describe('today’s messages', () => {
  it('the free ones are always counted; a full day only near its end', () => {
    expect(leftWords(free(3))).toBe('3 of 3 free Coach messages left today');
    expect(leftWords(free(1, 1))).toBe('1 of 1 free Coach message left today');
    expect([24, 25, 28, 30].map((n) => leftWords(day(n)))).toEqual([null, '25 of 30 messages used today', '28 of 30 messages used today', null]);
    expect(leftWords(null)).toBeNull();
  });
  it('none left: only the free ones have the card', () => {
    expect([isOut(free(0)), isOut(free(1)), isOut(day(30)), isOut(null)]).toEqual([true, false, false, false]);
    expect(leftWords(free(0))).toBeNull();
    expect(outWords(free(0))).toBe('You’ve used today’s 3 free Coach messages. They reset tomorrow.');
    expect(outWords(allowanceOf({ ...free(0), resets: 'at midnight UK time' })!)).toBe('You’ve used today’s 3 free Coach messages. They reset at midnight UK time.');
    expect(outWords(free(0, 1))).toBe('You’ve used today’s 1 free Coach message. It resets tomorrow.');
    expect(`${outWords(free(0))} ${OUT_STAYS}`).not.toMatch(/\bpro\b|upgrade|subscri|£|\$|daash\.run/i);
  });
  it('a message sent is one fewer, never past none', () => {
    expect(spent(free(1))).toEqual(free(0));
    expect(spent(free(0))).toEqual(free(0));
    expect(spent(null)).toBeNull();
  });
  it('reads the server’s, and anything else as no count', () => {
    expect(allowanceOf({ cap: 3, used: 1, left: 2, free: true })).toEqual(free(2));
    expect([allowanceOf(undefined), allowanceOf(null), allowanceOf({}), allowanceOf({ cap: '3' })]).toEqual([null, null, null, null]);
  });
  it('no file of the app has a Pro price or a link to pay', () => {
    const files = (dir: string): string[] => readdirSync(dir).flatMap((f) => {
      const at = join(dir, f);
      return statSync(at).isDirectory() ? files(at) : /(?<!\.test)\.tsx?$/.test(f) ? [at] : [];
    });
    const all = files(join(__dirname, '../..'));
    expect(all.length).toBeGreaterThan(50);
    expect(all.filter((f) => /£\s?4\.99|£\s?49\b|(buy|billing)\.stripe\.com/.test(readFileSync(f, 'utf8')))).toEqual([]);
  });
});
