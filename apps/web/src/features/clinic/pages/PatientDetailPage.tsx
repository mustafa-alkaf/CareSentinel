import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Card } from 'primereact/card';
import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { ProgressSpinner } from 'primereact/progressspinner';
import { Tag } from 'primereact/tag';
import { QueryError } from '../../../components/feedback/QueryState';
import { hasAnyRole } from '../../../auth/roles';
import { useSession } from '../../../auth/useSession';
import { errorMessage } from '../../../services/api';
import { getPatient, getPatientAppointments } from '../api';
import { AppointmentStatusTag } from '../components/AppointmentStatusTag';
import { BookingPanel } from '../components/BookingPanel';
import { CopilotPanel } from '../../assistant/components/CopilotPanel';
import { PreVisitPanel } from '../../assistant/components/PreVisitPanel';
import { AccessGate } from '../../record/components/AccessGate';
import { ClinicalRecord } from '../../record/components/ClinicalRecord';
import { age, formatDateTime, useClinicTimezone } from '../time';
import type { Appointment } from '../types';

export default function PatientDetailPage() {
  const { patientId = '' } = useParams();
  const session = useSession();
  const timeZone = useClinicTimezone();
  const queryClient = useQueryClient();
  const patient = useQuery({
    queryKey: ['patient', patientId],
    queryFn: () => getPatient(patientId),
  });
  const appointments = useQuery({
    queryKey: ['patient-appointments', patientId],
    queryFn: () => getPatientAppointments(patientId),
  });
  const canBook = hasAnyRole(session.roles, ['receptionist', 'nurse', 'clinic_admin']);
  const isClinician = hasAnyRole(session.roles, ['doctor', 'nurse']);

  if (patient.isLoading) return <ProgressSpinner aria-label="Loading patient" />;
  if (patient.isError) {
    return <QueryError message={errorMessage(patient.error)} retry={() => patient.refetch()} />;
  }
  const p = patient.data!;
  const years = age(p.date_of_birth);
  return (
    <>
      <div className="page-heading">
        <h1>
          {p.given_name} {p.family_name}
        </h1>
        <Tag value={p.medical_record_number} severity="secondary" />
        {p.has_account && <Tag value="Has patient account" severity="success" icon="pi pi-user" />}
      </div>
      <div className="two-column">
        <Card title="Details">
          <dl className="details">
            <dt>Date of birth</dt>
            <dd>{p.date_of_birth ? `${p.date_of_birth} (${years} years)` : '—'}</dd>
            <dt>Sex at birth</dt>
            <dd>{p.sex_at_birth ?? '—'}</dd>
            <dt>Phone</dt>
            <dd>{p.phone ?? '—'}</dd>
            <dt>Email</dt>
            <dd>{p.email ?? '—'}</dd>
            <dt>City</dt>
            <dd>{[p.city, p.postal_code].filter(Boolean).join(' ') || '—'}</dd>
            <dt>Emergency contact</dt>
            <dd>
              {[p.emergency_contact_name, p.emergency_contact_phone].filter(Boolean).join(' · ') ||
                '—'}
            </dd>
          </dl>
        </Card>
        {canBook && (
          <Card title="Book an appointment">
            <BookingPanel
              patientId={p.id}
              allowUrgency
              onBooked={() =>
                queryClient.invalidateQueries({ queryKey: ['patient-appointments', patientId] })
              }
            />
          </Card>
        )}
      </div>
      {isClinician && (
        <section aria-labelledby="clinical-record">
          <h2 id="clinical-record">Clinical record</h2>
          <AccessGate patientId={p.id} timeZone={timeZone}>
            <div className="two-column">
              <Card title="Before the next visit">
                <PreVisitPanel patientId={p.id} />
              </Card>
              <Card title="Ask about this patient">
                <CopilotPanel patientId={p.id} />
              </Card>
            </div>
            <ClinicalRecord
              patientId={p.id}
              timeZone={timeZone}
              isDoctor={hasAnyRole(session.roles, ['doctor'])}
            />
          </AccessGate>
        </section>
      )}
      <h2>Appointments</h2>
      <DataTable
        value={appointments.data ?? []}
        loading={appointments.isLoading}
        size="small"
        emptyMessage="No appointments yet."
        dataKey="id"
      >
        <Column header="When" body={(a: Appointment) => formatDateTime(a.start_at, timeZone)} />
        <Column header="Doctor" body={(a: Appointment) => a.practitioner.name} />
        <Column field="department" header="Department" />
        <Column field="reason" header="Reason" />
        <Column
          header="Status"
          body={(a: Appointment) => <AppointmentStatusTag status={a.status} />}
        />
      </DataTable>
    </>
  );
}
