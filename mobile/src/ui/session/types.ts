// Session types are always colour + word (design brief); colour is never the only cue.
import type { ToneName } from '../../theme/calm';
import type { SessionType } from '../../features/today/model';

/** The colour of each session type: the owner's session-type colours (Quality covers tempo and intervals). */
export const TYPE_TOKEN: Record<SessionType, ToneName> = {
  easy: 'easy', recovery: 'easy', tempo: 'quality', intervals: 'quality', long: 'long',
  race: 'race', strength: 'strength', rest: 'muted', other: 'muted',
};

/** Each type's own word, when the server gives none more exact. */
export const TYPE_WORDS: Record<SessionType, string> = {
  easy: 'Easy', recovery: 'Recovery', tempo: 'Quality', intervals: 'Quality', long: 'Long run',
  race: 'Race', strength: 'Strength', rest: 'Rest', other: 'Other',
};
