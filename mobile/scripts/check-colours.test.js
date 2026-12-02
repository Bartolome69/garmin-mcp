const path = require('path');

const { check, scanText, scanRed, scanAccent, scanButtons, SRC } = require('./check-colours');

describe('token lint', () => {
  it('finds no colour literal in the app', () => {
    expect(check()).toEqual([]);
  });
  // Red is for destructive actions only. The red tokens are named only in ui/Button (its danger kind) and ui/Fab.
  it('catches a red token named outside the buttons, but not in them, in comments or as a session type', () => {
    const text = [
      '<Text tone="brandText">Clear memory</Text>',
      'const ring = { borderColor: colors.brand };',
      "const tone = failed ? 'brand' : 'muted';",
      '<Text tone="race">Race</Text>',
      'const bar = colors.race;',
      "// brandText was today's ring before milestone 14",
      "const TYPE = { race: 'race' }; const brand = focused; <Button brand={brand} />",
    ].join('\n');
    expect(scanRed(text, path.join(SRC, 'features', 'x.tsx')).map((f) => [f.line, f.match])).toEqual([
      [1, 'brandText'], [2, 'colors.brand'], [3, "'brand'"], [4, 'tone="race"'], [5, 'colors.race'],
    ]);
    for (const allowed of [['ui', 'Button.tsx'], ['ui', 'Fab.tsx'], ['theme', 'tokens.ts'], ['testing', 'a11y.ts']]) {
      expect(scanRed(text, path.join(SRC, ...allowed))).toEqual([]);
    }
  });

  it('catches the accent named outside the button and the timeline, but not a button kind or a comment', () => {
    const text = [
      '<Text tone="onAccent">New workout</Text>',
      'const fill = { backgroundColor: colors.accent };',
      '<Button kind="accent" label="New workout" />',
      "// colors.accent is the timeline's current week",
    ].join('\n');
    expect(scanAccent(text, path.join(SRC, 'features', 'x.tsx')).map((f) => [f.line, f.match])).toEqual([[1, 'tone="onAccent"'], [2, 'colors.accent']]);
    for (const allowed of [['ui', 'Button.tsx'], ['ui', 'Fab.tsx'], ['features', 'plan', 'PlanTimeline.tsx'], ['theme', 'tokens.ts'], ['testing', 'a11y.ts']]) {
      expect(scanAccent(text, path.join(SRC, ...allowed))).toEqual([]);
    }
  });

  it('catches the retired primary kind and a danger button that is not a destructive confirm', () => {
    const text = [
      '<Button label="Continue" kind="primary" onPress={go} />',
      "<Button label=\"Go\" kind={x ? 'primary' : 'secondary'} />",
      '<Button label="Clear memory" kind="danger" onPress={clear} />',
      '<Button label="Remove from watch" kind="danger" />',
      '<Button label="Save and send" kind="danger" />',
      '<Button label="Save and send" kind="accent" />',
      '// kind="primary" was the red pill',
      "<Button label=\"Bad C\" kind={x ? 'danger' : 'secondary'} />",
      "<Button label=\"Remove from watch\" kind={gone ? 'danger' : 'secondary'} />",
    ].join('\n');
    expect(scanButtons(text, path.join(SRC, 'features', 'x.tsx')).map((f) => [f.line, f.match])).toEqual([
      [1, 'kind="primary"'], [2, "kind={x ? 'primary'"], [5, 'kind="danger"'], [8, "kind={x ? 'danger'"],
    ]);
  });

  it('catches hex, rgb, named and platform colours, but not comments', () => {
    const found = scanText([
      "const a = { color: '#fff' };",
      'const b = `rgba(0, 0, 0, 0.5)`;',
      "const c = { backgroundColor: 'white' };",
      "const d = PlatformColor('label');",
      '// PR #22 and #fff in a comment are fine',
      'const e = `rgba(${r}, ${g}, ${b}, 1)`; // built from a token',
    ].join('\n'), 'x.ts');
    expect(found.map((f) => [f.line, f.rule])).toEqual([
      [1, 'hex colour'], [2, 'rgb/hsl colour'], [3, 'named colour'], [4, 'platform colour API'],
    ]);
  });
});
