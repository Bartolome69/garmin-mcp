import { Linking } from 'react-native';

import { signIn } from '../../api/auth';
import { API_BASE } from '../../api/client';
import type { Provider } from './model';

/** Another provider's own sign-in on the server, which the server names per provider. */
export function reconnectUrl(p: Provider): string {
  const path = p.reconnectUrl ?? (p.key === 'garmin' ? '/connect' : `/app/connect/${encodeURIComponent(p.key)}`);
  return /^https?:/.test(path) ? path : `${API_BASE}${path}`;
}

/**
 * Reconnect. Garmin is the account, so its reconnect is Daash's own sign-in (the server sends
 * no reconnectUrl for it): the same identity comes back with a fresh Garmin login, and
 * `after` runs (a reload). Any other provider opens its page on the server.
 */
export function reconnect(p: Provider, after?: () => void): void {
  if (p.key === 'garmin' && !p.reconnectUrl) {
    void signIn({ back: '/you/connections' }).then((r) => { if (r === 'ok') after?.(); });
    return;
  }
  Linking.openURL(reconnectUrl(p)).catch(() => {});
}
