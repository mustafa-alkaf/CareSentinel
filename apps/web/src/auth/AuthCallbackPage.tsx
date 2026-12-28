import { Navigate } from 'react-router-dom';
import { useAuth } from 'react-oidc-context';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import type { SignInState } from './config';

/** Landing page for the OIDC redirect: wait for the code exchange, then return the user. */
export default function AuthCallbackPage() {
  const auth = useAuth();
  if (auth.error) {
    return <Message severity="error" text={`Sign-in failed: ${auth.error.message}`} />;
  }
  if (auth.isLoading || !auth.isAuthenticated) {
    return <ProgressSpinner aria-label="Completing sign-in" />;
  }
  const returnTo = (auth.user?.state as SignInState | undefined)?.returnTo;
  const safe = returnTo?.startsWith('/') && !returnTo.startsWith('//') ? returnTo : '/dashboard';
  return <Navigate to={safe === '/auth/callback' ? '/dashboard' : safe} replace />;
}
