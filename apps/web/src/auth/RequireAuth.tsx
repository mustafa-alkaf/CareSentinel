import type { ReactNode } from 'react';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { ProgressSpinner } from 'primereact/progressspinner';
import { ROLE_LABELS, hasAnyRole, type Role } from './roles';
import { useSession } from './useSession';

type Props = { roles?: readonly Role[]; children: ReactNode };

/** Show children only to signed-in users holding one of `roles` (any role if omitted). */
export function RequireAuth({ roles, children }: Props) {
  const session = useSession();
  if (session.isLoading) {
    return <ProgressSpinner aria-label="Checking your session" />;
  }
  if (!session.isAuthenticated) {
    return (
      <Card title="Sign in required">
        <p>You need to sign in to view this page.</p>
        <Button label="Sign in" icon="pi pi-sign-in" onClick={() => session.signIn()} />
      </Card>
    );
  }
  if (!hasAnyRole(session.roles, roles)) {
    return (
      <Card title="Access denied">
        <p>
          This page is available to:{' '}
          {roles?.map((role) => ROLE_LABELS[role]).join(', ') ?? 'authorized users'}.
        </p>
      </Card>
    );
  }
  return <>{children}</>;
}
