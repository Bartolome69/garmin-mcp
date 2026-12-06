import { describe, expect, it } from '@jest/globals';

import { replyRuns, replyWords } from './words';

describe('a reply as drawn', () => {
  it('bold pairs read as bold, with no asterisks left', () => {
    expect(replyRuns('**Race:** 1:21:33 over 21.29 km')).toEqual([{ text: 'Race:', bold: true }, { text: ' 1:21:33 over 21.29 km', bold: false }]);
  });
  it('list lines start with a bullet, and a heading mark goes', () => {
    expect(replyWords('## Take from it\n- Your pacing worked.\n* Heart rate drifted little.')).toBe('Take from it\n• Your pacing worked.\n• Heart rate drifted little.');
  });
  it('a pair still arriving, or never closed, shows no asterisks', () => {
    expect(replyWords('**Recov')).toBe('Recov');
    expect(replyWords('Done. **')).toBe('Done. ');
  });
  it('plain words, a hyphen inside a line and a times sign are left as written', () => {
    const said = 'Run 4 × 5 km at 3:50-3:55/km, then rest.';
    expect(replyRuns(said)).toEqual([{ text: said, bold: false }]);
  });
  it('nothing said draws nothing', () => {
    expect(replyRuns('')).toEqual([]);
  });
});
