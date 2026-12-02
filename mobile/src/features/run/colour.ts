// A run's colours: the session's own type token for its reps and chip, easy and long for the
// rows that are those. Amber (`warning`) is for off target, red never (the one brand fill on
// the screen is Share).
import type { ToneName } from '../../theme/calm';
import { TYPE_TOKEN } from '../../ui/session/types';
import { chipType, type RunDetail, type RunColour } from './model';

/** The token of the session as a whole: Quality is the tempo orange, Intervals the pink, Long the blue. */
export const sessionToken = (d: Pick<RunDetail, 'type' | 'colour'>): ToneName => TYPE_TOKEN[chipType(d)];

/** The token of one row's marker: easy and long rows keep their own, a rep takes the session's. */
export function rowToken(colour: RunColour | undefined, d: Pick<RunDetail, 'type' | 'colour'>): ToneName {
  if (colour === 'easy') return 'easy';
  if (colour === 'long') return 'long';
  return sessionToken(d);
}
