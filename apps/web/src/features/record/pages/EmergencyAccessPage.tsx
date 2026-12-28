import { useQuery } from '@tanstack/react-query';
import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { QueryError } from '../../../components/feedback/QueryState';
import { errorMessage } from '../../../services/api';
import { formatDateTime, useClinicTimezone } from '../../clinic/time';
import { getEmergencyAccessLog } from '../api';
import type { EmergencyAccessGrant } from '../types';

/** Every "break the glass" access, for the clinic administrator to review. */
export default function EmergencyAccessPage() {
  const timeZone = useClinicTimezone();
  const log = useQuery({ queryKey: ['emergency-access'], queryFn: getEmergencyAccessLog });
  return (
    <>
      <h1>Emergency access</h1>
      <p className="muted">
        Clinicians who opened a record outside their care relationship, and the reason they gave.
        Each grant lasts 4 hours; every record they opened is in the audit log.
      </p>
      {log.isError ? (
        <QueryError message={errorMessage(log.error)} retry={() => log.refetch()} />
      ) : (
        <DataTable
          value={log.data ?? []}
          loading={log.isLoading}
          size="small"
          dataKey="id"
          emptyMessage="No emergency access has been requested."
        >
          <Column
            header="When"
            body={(g: EmergencyAccessGrant) => formatDateTime(g.granted_at, timeZone)}
          />
          <Column field="user_name" header="Clinician" />
          <Column
            header="Patient"
            body={(g: EmergencyAccessGrant) => `${g.patient_name} (${g.medical_record_number})`}
          />
          <Column field="reason" header="Reason" />
          <Column
            header="Expires"
            body={(g: EmergencyAccessGrant) => formatDateTime(g.expires_at, timeZone)}
          />
        </DataTable>
      )}
    </>
  );
}
