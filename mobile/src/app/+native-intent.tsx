// Links into the app. daash://oauth/callback is the sign-in coming back (api/auth.ts): when
// the sign-in that opened the browser is still waiting in this process, it takes the link
// itself and the router stays where it is (no screen flashes over onboarding). Otherwise
// (Android started the app again for the link) the router opens app/oauth/callback.tsx,
// which finishes the sign-in. Every other link goes where it says.
import { signInPending } from '../api/auth';

export function isSignInLink(path: string): boolean {
  return /(^|[/:])oauth\/callback(\?|$|\/)/.test(path);
}

export function redirectSystemPath({ path, initial }: { path: string; initial: boolean }): string | null {
  try {
    if (isSignInLink(path) && !initial && signInPending()) return null;
    return path;
  } catch {
    return path;
  }
}
