/// <reference types="node" />
/**
 * @jest-environment node
 */
// Milestone 14, section 4: no free-text parsing in the app. A workout comes from the editor's
// chips or from the Coach as daash.workout.v1; the app never reads a runner's or the Coach's
// words as steps. This keeps the parser, its input and its words out of the bundle.
import { describe, expect, it } from '@jest/globals';
import { existsSync, readdirSync, readFileSync, statSync } from 'fs';
import { join } from 'path';

const SRC = __dirname;
const files = (dir: string): string[] => readdirSync(dir).flatMap((f) => {
  const p = join(dir, f);
  return statSync(p).isDirectory() ? files(p) : /\.(ts|tsx)$/.test(f) ? [p] : [];
});
const all = files(SRC).filter((f) => !f.endsWith('noParser.test.ts'));
const read = (f: string) => readFileSync(f, 'utf8');
const rel = (f: string) => f.slice(SRC.length + 1);

describe('no free-text parser in the app', () => {
  it('the parser, its corpus and the step-text editor are gone', () => {
    for (const f of ['domain/parser.ts', 'domain/parser.test.ts', 'domain/parser.corpus.test.ts', 'features/builder/EditSteps.tsx', 'features/builder/BuilderView.tsx']) {
      expect(existsSync(join(SRC, f))).toBe(false);
    }
  });

  it('nothing imports a parser', () => {
    const importing = all.filter((f) => /from '[^']*domain\/parser'|from '\.\/parser'|parseWorkout/.test(read(f)));
    expect(importing.map(rel)).toEqual([]);
  });

  it('the words that promised typing are gone from the app’s own source and tests', () => {
    const left = all.filter((f) => /builder-input|Type a session|parsed on your phone|Type it how you|Try building a session/.test(read(f)));
    expect(left.map(rel)).toEqual([]);
  });

  it('no text input in the editor, Try it or the builder route', () => {
    for (const f of ['features/builder/EditorView.tsx', 'features/builder/Pickers.tsx', 'app/(tabs)/plan/builder.tsx', 'app/onboarding/try.tsx']) {
      expect(read(join(SRC, f))).not.toMatch(/TextInput/);
    }
  });

  it('nothing under features/coach turns the Coach’s words into steps', () => {
    const coach = all.filter((f) => rel(f).startsWith('features/coach/') && !/\.test\.|fake\.ts/.test(f));
    for (const f of coach) {
      expect(read(f)).not.toMatch(/from '\.\.\/builder|parseWorkout|JSON\.parse\(\s*m\.text/);
    }
  });

  it('there is no Easier or Harder in the builder, the editor or Try it', () => {
    for (const f of all.filter((x) => /features\/builder\/(?!.*\.test)|app\/onboarding\/try|app\/\(tabs\)\/plan\/builder/.test(x) && !/\.test\./.test(x))) {
      expect(read(f)).not.toMatch(/label="(Easier|Harder)"/);
    }
  });
});
