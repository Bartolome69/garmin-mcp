#!/usr/bin/env node
// Draws the app icon and Android's adaptive icon layers from the Daash "D"
// (docs/favicon.svg), so they can be made again when the mark changes: node scripts/app-icons.js
// Needs Playwright's Chromium (npx playwright install chromium) or Chrome.
const path = require('path');
const { chromium } = require('playwright');

const RED = 'rgb(224, 49, 42)';
const WHITE = 'rgb(255, 255, 255)';
// The D from docs/favicon.svg, in its 32-unit box, centred on (16, 16).
const D = (fill) => `<path fill="${fill}" fill-rule="evenodd" transform="translate(16 16) skewX(-12) scale(1.25) translate(-16 -16) translate(-1.3 0)"
  d="M9.5 7 H16 A9 9 0 0 1 16 25 H9.5 Z M14 11.3 H16 A4.7 4.7 0 0 1 16 20.7 H14 Z"/>`;
const svg = (box, body) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${box}" width="1024" height="1024">${body}</svg>`;

// Android's adaptive icon is a 108-unit canvas showing at least its middle 66 through any mask:
// the D sits in a 66-unit box so its corners stay well inside that circle.
const ADAPTIVE = '-17 -17 66 66';

const FILES = {
  // iOS and the store: full bleed, no transparency (iOS rounds the corners itself).
  'icon.png': svg('-2 -2 36 36', `<rect x="-2" y="-2" width="36" height="36" fill="${RED}"/>${D(WHITE)}`),
  'android-icon-background.png': svg('0 0 32 32', `<rect width="32" height="32" fill="${RED}"/>`),
  'android-icon-foreground.png': svg(ADAPTIVE, D(WHITE)),
  // Themed icons (Android 13+): the system colours the shape, so only its alpha counts.
  'android-icon-monochrome.png': svg(ADAPTIVE, D(WHITE)),
};

(async () => {
  // Playwright's own Chromium, or Chrome where that isn't installed.
  const browser = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));
  const page = await browser.newPage({ viewport: { width: 1024, height: 1024 }, deviceScaleFactor: 1 });
  for (const [name, body] of Object.entries(FILES)) {
    await page.setContent(`<html><body style="margin:0;background:transparent">${body}</body></html>`);
    const opaque = name === 'icon.png';
    await page.locator('svg').screenshot({ path: path.join(__dirname, '..', 'assets', name), omitBackground: !opaque });
    console.log('wrote assets/' + name);
  }
  await browser.close();
})();
