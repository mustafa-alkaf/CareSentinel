import { useQuery } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { Tag } from 'primereact/tag';
import { getHealth, getPlatform } from '../services/queries';
import { errorMessage } from '../services/api';
import { QueryError } from '../components/feedback/QueryState';
export function StatusPage() {
  const health = useQuery({ queryKey: ['health'], queryFn: getHealth });
  const platform = useQuery({ queryKey: ['platform'], queryFn: getPlatform });
  const refresh = () => {
    health.refetch();
    platform.refetch();
  };
  if (health.isError) return <QueryError message={errorMessage(health.error)} retry={refresh} />;
  return (
    <>
      <h1>System status</h1>
      <Button label="Refresh" icon="pi pi-refresh" onClick={refresh} />
      <div className="card-grid">
        <Card title="Frontend">
          <Tag value="Available" severity="success" />
        </Card>
        <Card title="FastAPI">
          <Tag
            value={health.data?.status ?? 'Checking'}
            severity={health.data?.status === 'ok' ? 'success' : 'warning'}
          />
        </Card>
        <Card title="Database">{health.data?.database ?? 'Checking'}</Card>
        <Card title="API version">{health.data?.version}</Card>
        <Card title="Environment">{platform.data?.environment}</Card>
        <Card title="Model">{platform.data?.model.version}</Card>
        <Card title="Dataset">{platform.data?.dataset.version}</Card>
      </div>
    </>
  );
}
export function NotFoundPage() {
  return (
    <>
      <h1>Page not found</h1>
      <p>The requested page does not exist.</p>
    </>
  );
}
