// Open in Daash links (Dec 18). A chat card, an app line in a chat and the welcome emails link to
// https://mcp.garmin.daash.run/app/#/<route>?login=<code>&source=…: with the app installed, Android
// App Links and iOS Universal Links open it here instead of the browser (app.json intentFilters and
// associatedDomains; the server's /.well-known files say this app may). The code is single use, made
// for the person the link was for; the server swaps it for the same tokens a sign-in gives
// (POST /app/api/sign-in/handoff, garmin_mcp/app.py sign_in_handoff), the web app's way in too.
import { API_BASE } from './base';
import { Offline, SERVER_TROUBLE, TimedOut } from './errors';

/** A link into the app, read from its address. `to` is always one of NATIVE_ROUTES' answers. */
export type AppLink = { to: string; code?: string; source?: string; link?: string };

const WORD = /^[a-z0-9_]{1,24}$/;
const CODE = /^[\w-]{8,128}$/;
const RUN_ID = /^[\w-]{1,40}$/;

/** The web app's route (the part after #/) as this app's screen. Anything unknown opens Today. */
export function nativeRoute(webRoute: string): string {
  const parts = webRoute.replace(/^\/+/, '').split('/').filter(Boolean);
  const [head, rest] = [parts[0] ?? '', parts[1] ?? ''];
  if (head === 'run' && RUN_ID.test(rest)) return `/today/run/${rest}`;
  // A session by date (session/2026-12-18) and Plan's week: Plan. The app's sessions go by id, not date.
  if (head === 'plan' || head === 'session' || head === 'week' || head === 'build') return '/plan';
  if (head === 'coach') return '/coach';
  if (head === 'progress') return '/progress';
  if (head === 'you') return '/you';
  return '/today';
}

/** Where a link may send the runner: the screens nativeRoute names, and no others. */
export function allowedTo(to: string | undefined): string {
  if (!to) return '/today';
  if (['/today', '/plan', '/coach', '/progress', '/you'].includes(to)) return to;
  return /^\/today\/run\/[\w-]{1,40}$/.test(to) ? to : '/today';
}

/**
 * An https link to the web app (…/app, …/app/, …/app/#/plan?login=…), or null for anything else.
 * Only the address's path decides: the phone opens this app for Daash's own host alone.
 */
export function parseAppLink(url: string): AppLink | null {
  const m = /^https:\/\/[^/?#]+(\/[^?#]*)?(\?[^#]*)?(#.*)?$/i.exec(url.trim());
  if (!m) return null;
  const path = (m[1] ?? '/').replace(/\/index\.html$/, '/');
  if (path !== '/app' && path !== '/app/') return null;
  const hash = (m[3] ?? '').replace(/^#/, '');
  const q = hash.indexOf('?');
  const route = q < 0 ? hash : hash.slice(0, q);
  const params: Record<string, string> = {};
  for (const query of [m[2]?.slice(1) ?? '', q < 0 ? '' : hash.slice(q + 1)]) {
    for (const part of query.split('&')) {
      const i = part.indexOf('=');
      if (i <= 0) continue;
      const key = part.slice(0, i);
      let value = part.slice(i + 1);
      try { value = decodeURIComponent(value.replace(/\+/g, ' ')); } catch { /* left as it came */ }
      if (!(key in params)) params[key] = value;
    }
  }
  const out: AppLink = { to: nativeRoute(route) };
  if (params.login && CODE.test(params.login)) out.code = params.login;
  const source = params.source ?? params.from;
  if (source && WORD.test(source) && !['today', 'plan'].includes(source)) out.source = source;
  if (params.link && WORD.test(params.link)) out.link = params.link;
  return out;
}

/** The app's own path for a link: /link carries the code to app/link.tsx, which spends it. */
export function linkPath(link: AppLink): string {
  const q: string[] = [`to=${encodeURIComponent(link.to)}`];
  if (link.code) q.push(`code=${encodeURIComponent(link.code)}`);
  if (link.source) q.push(`source=${link.source}`);
  if (link.link) q.push(`link=${link.link}`);
  return `/link?${q.join('&')}`;
}

export type HandoffAnswer =
  | { ok: true; tokens?: { access_token: string; refresh_token?: string } }
  | { ok: false; message: string; fresh: boolean };

const TIMEOUT_MS = 15_000;

async function post(path: string, body: Record<string, unknown>): Promise<{ status: number; ok: boolean; body: Record<string, unknown> }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    }).catch(() => { throw controller.signal.aborted ? new TimedOut() : new Offline(); });
    const answer = await res.json().catch(() => ({})) as Record<string, unknown>;
    return { status: res.status, ok: res.ok, body: answer };
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Spend a link's code. Signed in already: the code is only spent (and counted), nothing changes.
 * Otherwise the server's answer is this person's tokens, or why not (expired, used: `fresh` says
 * the server can email a new link in its place).
 */
export async function redeemHandoff(link: AppLink, signedIn: boolean): Promise<HandoffAnswer> {
  if (!link.code) return { ok: false, message: 'That link doesn’t sign you in.', fresh: false };
  const body: Record<string, unknown> = { code: link.code, app: 'native' };
  if (link.source) body.source = link.source;
  if (link.link) body.link = link.link;
  if (signedIn) body.signed_in = true;
  let r;
  try {
    r = await post('/app/api/sign-in/handoff', body);
  } catch (err) {
    return { ok: false, message: err instanceof Offline ? 'You’re offline. Connect, then open the link again.' : SERVER_TROUBLE, fresh: false };
  }
  if (r.ok) {
    if (signedIn) return { ok: true };
    const access = r.body.access_token;
    if (typeof access !== 'string' || !access) return { ok: false, message: SERVER_TROUBLE, fresh: false };
    const refresh = typeof r.body.refresh_token === 'string' ? r.body.refresh_token : undefined;
    return { ok: true, tokens: { access_token: access, ...(refresh ? { refresh_token: refresh } : {}) } };
  }
  const said = typeof r.body.error === 'string' && r.body.error ? r.body.error : SERVER_TROUBLE;
  return { ok: false, message: said, fresh: r.body.fresh === true };
}

/** Email a fresh link in place of a spent or expired one. Answers what to tell the runner. */
export async function askFreshLink(code: string): Promise<{ ok: boolean; message: string }> {
  try {
    const r = await post('/app/api/sign-in/fresh', { code });
    const said = typeof r.body.said === 'string' ? r.body.said : typeof r.body.error === 'string' ? r.body.error : SERVER_TROUBLE;
    return { ok: r.ok, message: said };
  } catch {
    return { ok: false, message: 'That didn’t send. Try again in a minute.' };
  }
}
