// The strength logger's rules, for the web app: garmin_mcp/app/strength-core.js, made from the same files this app runs
// (src/features/strength/*.ts and the few date helpers they use), so a set is ticked, carried, saved and synced alike in
// both. The web app has no build step, so the result is committed; CI runs this with --check, which fails when it is behind.
//
//   node scripts/strength-web.js           write it
//   node scripts/strength-web.js --check   fail when it isn't what these files make
const fs = require('fs');
const path = require('path');
const ts = require('typescript');

const ROOT = path.join(__dirname, '..');
const OUT = path.join(ROOT, '..', 'garmin_mcp', 'app', 'strength-core.js');
const FROM = path.join(ROOT, 'src', 'features', 'strength');
/** What the web app imports. Everything they need comes along; a React or Expo import among them stops the build. */
const ENTRIES = [path.join(ROOT, 'src', 'domain', 'format.ts'), ...['weight', 'model', 'staples', 'catalogue', 'planned', 'history', 'logged', 'sync', 'entry', 'words', 'watch'].map((n) => path.join(FROM, `${n}.ts`))];

const name = (file) => path.relative(path.join(ROOT, 'src'), file).replace(/\\/g, '/').replace(/\.ts$/, '');
const files = new Map();

function add(file) {
  if (files.has(file)) return;
  files.set(file, null);
  const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    fileName: file, compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: false, removeComments: false },
  }).outputText;
  const out = js.replace(/^"use strict";\n/, '').replace(/^Object\.defineProperty\(exports, "__esModule".*\n/m, '')
    .replace(/require\("([^"]+)"\)/g, (_, spec) => {
      if (!spec.startsWith('.')) throw new Error(`${name(file)} imports ${spec}, which a browser doesn't have`);
      const to = path.resolve(path.dirname(file), `${spec}.ts`);
      if (!fs.existsSync(to)) throw new Error(`${name(file)}: no ${spec}.ts`);
      add(to);
      return `use(${JSON.stringify(name(to))})`;
    });
  files.set(file, out);
}

function build() {
  ENTRIES.forEach(add);
  const names = new Map();
  for (const entry of ENTRIES) {
    for (const m of files.get(entry).matchAll(/^exports\.(\w+) = (?!void 0)/gm)) names.set(m[1], entry);
    for (const m of files.get(entry).matchAll(/^exports\.(\w+) = \1;$/gm)) names.set(m[1], entry);
  }
  const parts = [...files].sort(([a], [b]) => name(a).localeCompare(name(b))).map(([file, js]) => `// -- mobile/src/${name(file)}.ts\n${JSON.stringify(name(file))}(exports) {\n${js.trimEnd()}\n},`);
  const out = [...names].sort(([a], [b]) => a.localeCompare(b)).map(([n, entry]) => `export const ${n} = use(${JSON.stringify(name(entry))}).${n};`);
  return `// Made by mobile/scripts/strength-web.js from the native app's own files: change those and run it again.\n`
    + `const made = {};\nfunction use(name) { if (!made[name]) { made[name] = {}; FILES[name](made[name]); } return made[name]; }\n\nconst FILES = {\n${parts.join('\n\n')}\n};\n\n${out.join('\n')}\n`;
}

const text = build();
if (process.argv.includes('--check')) {
  if (!fs.existsSync(OUT) || fs.readFileSync(OUT, 'utf8') !== text) {
    console.error('garmin_mcp/app/strength-core.js is behind the native app\'s strength files. Run: node scripts/strength-web.js');
    process.exit(1);
  }
  console.log('strength-core.js is in step with the native app');
} else {
  fs.writeFileSync(OUT, text);
  console.log(`${path.relative(path.join(ROOT, '..'), OUT)}: ${files.size} files, ${(text.length / 1024).toFixed(0)} KB`);
}
