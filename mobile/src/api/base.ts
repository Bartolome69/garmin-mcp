// Where the app talks to: the live Daash server unless a build says otherwise, and the
// app's own OAuth client there (the same first-party client as the web app, so sign-in
// skips the consent page; garmin_mcp/oauth.py APP_CLIENT_ID).
export const API_BASE = process.env.EXPO_PUBLIC_DAASH_API ?? 'https://mcp.garmin.daash.run';
export const CLIENT_ID = 'daash-app';
/** Where Daash's sign-in comes back to: the app's own scheme (app.json "scheme": "daash"). */
export const REDIRECT_URI = 'daash://oauth/callback';

/** application/x-www-form-urlencoded, by hand: React Native's URLSearchParams is partial. */
export function form(fields: Record<string, string>): string {
  return Object.entries(fields).map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join('&');
}

/** A URL's query as a plain object (the first value of each key). */
export function queryOf(url: string): Record<string, string> {
  const q = url.includes('?') ? url.slice(url.indexOf('?') + 1).split('#')[0] : '';
  const out: Record<string, string> = {};
  for (const part of q.split('&')) {
    if (!part) continue;
    const i = part.indexOf('=');
    const decode = (s: string) => { try { return decodeURIComponent(s.replace(/\+/g, ' ')); } catch { return s; } };
    const key = decode(i < 0 ? part : part.slice(0, i));
    if (key in out) continue;
    out[key] = i < 0 ? '' : decode(part.slice(i + 1));
  }
  return out;
}
