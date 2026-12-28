import { useAuth } from 'react-oidc-context';
import { rolesFromClaims, type Role } from './roles';
import type { SignInState } from './config';

/** The signed-in user as the UI needs it: identity, roles and sign-in/out actions. */
export function useSession() {
  const auth = useAuth();
  const roles: Role[] = rolesFromClaims(auth.user?.profile);
  const profile = auth.user?.profile;
  const displayName =
    profile?.name ?? profile?.preferred_username ?? profile?.email ?? 'Signed-in user';
  return {
    isLoading: auth.isLoading,
    isAuthenticated: auth.isAuthenticated,
    error: auth.error,
    roles,
    displayName,
    signIn: (returnTo = window.location.pathname) =>
      auth.signinRedirect({ state: { returnTo } satisfies SignInState }),
    signOut: () => auth.signoutRedirect(),
  };
}
