// Links into the app. daash://oauth/callback is the sign-in coming back (api/auth.ts): when
// the sign-in that opened the browser is still waiting in this process, it takes the link
// itself and the router stays where it is (no screen flashes over onboarding). Otherwise
// (Android started the app again for the link) the router opens app/oauth/callback.tsx,
// which finishes the sign-in. An https link to the web app (Open in Daash on a chat card, an
// email's buttons: Android App Links, iOS Universal Links) becomes /link, which spends its
// sign-in code and opens the screen it was for (app/link.tsx). Every other link goes where it says.
import { signInPending } from '../api/auth';
import { linkPath, parseAppLink } from '../api/handoff';

export function isSignInLink(path: string): boolean {
  return /(^|[/:])oauth\/callback(\?|$|\/)/.test(path);
}

export function redirectSystemPath({ path, initial }: { path: string; initial: boolean }): string | null {
  try {
    if (isSignInLink(path) && !initial && signInPending()) return null;
    const web = /^https:/i.test(path) ? parseAppLink(path) : null;
    if (web) return linkPath(web);
    return path;
  } catch {
    return path;
  }
}
