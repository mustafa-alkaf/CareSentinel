import { useQuery } from '@tanstack/react-query';
import { Card } from 'primereact/card';
import { ProgressSpinner } from 'primereact/progressspinner';
import { Tag } from 'primereact/tag';
import { QueryError } from '../../components/feedback/QueryState';
import { errorMessage } from '../../services/api';
import { getMe } from '../../services/queries';

/** The signed-in user's identity as the API sees it (validated token + provisioned record). */
export default function AccountPage() {
  const me = useQuery({ queryKey: ['me'], queryFn: getMe });
  if (me.isLoading) return <ProgressSpinner aria-label="Loading account" />;
  if (me.isError) return <QueryError message={errorMessage(me.error)} retry={() => me.refetch()} />;
  const user = me.data!;
  const name = [user.given_name, user.family_name].filter(Boolean).join(' ') || user.username;
  return (
    <>
      <h1>My account</h1>
      <Card title={name ?? 'Account'}>
        <dl className="details">
          <dt>Username</dt>
          <dd>{user.username ?? '—'}</dd>
          <dt>Email</dt>
          <dd>{user.email ?? '—'}</dd>
          <dt>Roles</dt>
          <dd className="tags">
            {user.roles.length ? user.roles.map((r) => <Tag key={r} value={r} />) : 'None'}
          </dd>
          <dt>Platform user id</dt>
          <dd>
            <code>{user.user_id}</code>
          </dd>
        </dl>
        <p className="muted">
          Your password, multi-factor authentication and sessions are managed by the CareSentinel
          identity provider (Keycloak).
        </p>
      </Card>
    </>
  );
}
