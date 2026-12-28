import { WebStorageStateStore, type User } from 'oidc-client-ts';
import type { AuthProviderProps } from 'react-oidc-context';

export const OIDC_AUTHORITY =
  import.meta.env.VITE_OIDC_AUTHORITY ?? 'http://localhost:8080/realms/caresentinel';
export const OIDC_CLIENT_ID = import.meta.env.VITE_OIDC_CLIENT_ID ?? 'caresentinel-web';
export const CALLBACK_PATH = '/auth/callback';

/** Where to go after sign-in, carried through the OIDC round trip in the `state` parameter. */
export type SignInState = { returnTo?: string };

export const oidcConfig: AuthProviderProps = {
  authority: OIDC_AUTHORITY,
  client_id: OIDC_CLIENT_ID,
  redirect_uri: `${window.location.origin}${CALLBACK_PATH}`,
  post_logout_redirect_uri: window.location.origin,
  scope: 'openid profile email',
  automaticSilentRenew: true,
  // Session storage: tokens disappear when the tab closes and are not shared across tabs.
  userStore: new WebStorageStateStore({ store: window.sessionStorage }),
  // Remove ?code=&state= from the address bar once the callback has been processed.
  onSigninCallback: () => {
    window.history.replaceState({}, document.title, CALLBACK_PATH);
  },
};

const storageKey = () => `oidc.user:${OIDC_AUTHORITY}:${OIDC_CLIENT_ID}`;

/** Current access token for non-React code (the API client). */
export function getAccessToken(): string | undefined {
  const stored = window.sessionStorage.getItem(storageKey());
  if (!stored) return undefined;
  try {
    const user = JSON.parse(stored) as Pick<User, 'access_token' | 'expires_at'>;
    if (user.expires_at && user.expires_at * 1000 <= Date.now()) return undefined;
    return user.access_token;
  } catch {
    return undefined;
  }
}
