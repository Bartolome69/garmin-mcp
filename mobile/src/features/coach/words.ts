// A reply's words as drawn (Dec 6): the model sometimes writes Markdown ("**Race:**", "- a point", "## a heading")
// and the thread drew it letter for letter. Bold reads as the 600 weight, a list line starts with a bullet, a heading
// mark goes, and a stray "**" (a reply still arriving, or never closed) is never shown. Nothing else is read as
// formatting: the words stay the coach's own. The web app does the same in chatText (garmin_mcp/app/app.js).

export type Run = { text: string; bold: boolean };

/** The reply with list and heading marks tidied, still holding its "**" pairs. */
function tidy(text: string): string {
  return text
    .replace(/^[ \t]*#{1,6}[ \t]+/gm, '')
    .replace(/^[ \t]*[-*][ \t]+/gm, '• ');
}

/** The reply as runs of plain and bold words, in order. */
export function replyRuns(text: string): Run[] {
  const runs: Run[] = [];
  const said = tidy(text);
  const pair = /\*\*([^*\n]+?)\*\*/g;
  let at = 0;
  for (let m = pair.exec(said); m; m = pair.exec(said)) {
    if (m.index > at) runs.push({ text: said.slice(at, m.index), bold: false });
    runs.push({ text: m[1], bold: true });
    at = m.index + m[0].length;
  }
  if (at < said.length) runs.push({ text: said.slice(at), bold: false });
  return runs.map((r) => ({ ...r, text: r.text.replace(/\*\*/g, '') })).filter((r) => r.text);
}

/** The reply as plain words (what a screen reader is told). */
export function replyWords(text: string): string {
  return replyRuns(text).map((r) => r.text).join('');
}
