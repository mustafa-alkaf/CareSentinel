import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { Tag } from 'primereact/tag';
import { QueryError } from '../../components/feedback/QueryState';
import { errorMessage } from '../../services/api';
import { getAuditEvents } from '../../services/queries';
import type { AuditEvent } from '../../types/api';

const PAGE_SIZE = 25;

function statusTag(event: AuditEvent) {
  const code = event.status_code;
  if (code === null) return <Tag value="—" severity="secondary" />;
  const severity = code < 400 ? 'success' : code < 500 ? 'warning' : 'danger';
  return <Tag value={String(code)} severity={severity} />;
}

/** Every authenticated API request, newest first. Clinic admins only. */
export default function AuditLogPage() {
  const [offset, setOffset] = useState(0);
  const events = useQuery({
    queryKey: ['audit-events', offset],
    queryFn: () => getAuditEvents(offset, PAGE_SIZE),
    placeholderData: keepPreviousData,
  });
  if (events.isError) {
    return <QueryError message={errorMessage(events.error)} retry={() => events.refetch()} />;
  }
  return (
    <>
      <h1>Audit log</h1>
      <p className="muted">
        Every request made by a signed-in user is recorded: who, what, when, from where and the
        outcome. Search text and other query parameters are never stored.
      </p>
      <DataTable
        value={events.data?.items ?? []}
        loading={events.isFetching}
        lazy
        paginator
        rows={PAGE_SIZE}
        first={offset}
        totalRecords={events.data?.total ?? 0}
        onPage={(e) => setOffset(e.first)}
        dataKey="id"
        size="small"
        emptyMessage="No audit events yet."
      >
        <Column header="Time" body={(e: AuditEvent) => new Date(e.created_at).toLocaleString()} />
        <Column header="User" body={(e: AuditEvent) => e.actor_email ?? e.actor_user_id ?? '—'} />
        <Column field="action" header="Action" />
        <Column header="Result" body={statusTag} />
        <Column field="ip_address" header="IP address" />
        <Column header="Request id" body={(e: AuditEvent) => <code>{e.request_id}</code>} />
      </DataTable>
    </>
  );
}
