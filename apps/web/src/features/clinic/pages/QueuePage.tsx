import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { Dropdown } from 'primereact/dropdown';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { QueryError } from '../../../components/feedback/QueryState';
import { hasAnyRole } from '../../../auth/roles';
import { useSession } from '../../../auth/useSession';
import { errorMessage } from '../../../services/api';
import { getMyPractitioner, getPractitioners, getQueue, runAppointmentAction } from '../api';
import { AppointmentStatusTag, UrgencyTag } from '../components/AppointmentStatusTag';
import { dateInZone, formatTime, useClinicTimezone } from '../time';
import { useQueueEvents } from '../useQueueEvents';
import { News2Badge } from '../../record/components/News2Badge';
import { VitalsDialog } from '../../record/components/VitalsDialog';
import type { AppointmentAction, QueueEntry } from '../types';

const LIVE_LABEL = {
  live: 'Live',
  connecting: 'Connecting…',
  offline: 'Offline · refreshing every 30s',
};

export default function QueuePage() {
  const session = useSession();
  const timeZone = useClinicTimezone();
  const queryClient = useQueryClient();
  const isDoctor = hasAnyRole(session.roles, ['doctor']);
  const isFrontDesk = hasAnyRole(session.roles, ['receptionist', 'nurse', 'clinic_admin']);
  const isClinician = hasAnyRole(session.roles, ['doctor', 'nurse']);
  const navigate = useNavigate();
  const [vitalsFor, setVitalsFor] = useState<QueueEntry | null>(null);
  const today = dateInZone(new Date(), timeZone);

  const me = useQuery({
    queryKey: ['my-practitioner'],
    queryFn: getMyPractitioner,
    enabled: isDoctor,
    retry: false,
  });
  const doctors = useQuery({
    queryKey: ['practitioners', undefined],
    queryFn: () => getPractitioners(),
  });
  const [practitionerId, setPractitionerId] = useState<string | null>(null);
  // Doctors start on their own list; everyone can switch to another doctor or to all.
  useEffect(() => {
    if (me.data) setPractitionerId((current) => current ?? me.data.id);
  }, [me.data]);

  const queue = useQuery({
    queryKey: ['queue', today, practitionerId],
    queryFn: () => getQueue(today, practitionerId ?? undefined),
    refetchInterval: 30_000,
  });
  const refresh = useCallback(
    () => queryClient.invalidateQueries({ queryKey: ['queue'] }),
    [queryClient],
  );
  const live = useQueueEvents(refresh);

  const action = useMutation({
    mutationFn: ({ id, kind }: { id: string; kind: AppointmentAction }) =>
      runAppointmentAction(id, kind),
    onSuccess: (appointment, { kind }) => {
      refresh();
      // Calling a patient in opens their visit.
      if (kind === 'start' && appointment.encounter_id) {
        navigate(`/clinic/visits/${appointment.encounter_id}`);
      }
    },
  });

  const actions = (entry: QueueEntry) => {
    const mine = me.data?.id === entry.practitioner.id;
    const button = (
      kind: AppointmentAction,
      label: string,
      icon: string,
      severity?: 'success' | 'danger',
    ) => (
      <Button
        key={kind}
        label={label}
        icon={icon}
        size="small"
        severity={severity}
        outlined={kind === 'no-show'}
        loading={
          action.isPending && action.variables?.id === entry.id && action.variables.kind === kind
        }
        onClick={() => action.mutate({ id: entry.id, kind })}
      />
    );
    const buttons = [];
    if (isFrontDesk && entry.status === 'booked') {
      buttons.push(button('check-in', 'Check in', 'pi pi-sign-in'));
      if (new Date(entry.start_at) < new Date())
        buttons.push(button('no-show', 'No-show', 'pi pi-times', 'danger'));
    }
    if (isClinician && (entry.status === 'checked_in' || entry.status === 'in_consultation'))
      buttons.push(
        <Button
          key="vitals"
          label="Vitals"
          icon="pi pi-heart"
          size="small"
          outlined
          onClick={() => setVitalsFor(entry)}
        />,
      );
    if (isDoctor && mine && entry.status === 'checked_in')
      buttons.push(button('start', 'Call in', 'pi pi-megaphone'));
    if (isClinician && entry.encounter_id && entry.status === 'in_consultation')
      buttons.push(
        <Button
          key="open"
          label="Open visit"
          icon="pi pi-folder-open"
          size="small"
          onClick={() => navigate(`/clinic/visits/${entry.encounter_id}`)}
        />,
      );
    if (isDoctor && mine && entry.status === 'in_consultation')
      buttons.push(button('complete', 'Complete', 'pi pi-check', 'success'));
    return <div className="row-actions">{buttons}</div>;
  };

  const waiting = queue.data?.entries.filter((e) => e.status === 'checked_in').length ?? 0;
  return (
    <>
      <div className="page-heading">
        <h1>Today&apos;s queue</h1>
        <Tag
          value={LIVE_LABEL[live]}
          severity={live === 'live' ? 'success' : 'warning'}
          icon={live === 'live' ? 'pi pi-circle-fill' : 'pi pi-wifi'}
        />
      </div>
      <div className="toolbar">
        <div>
          <label htmlFor="queue-doctor">Doctor</label>
          <Dropdown
            inputId="queue-doctor"
            value={practitionerId}
            options={[{ display_name: 'All doctors', id: null }, ...(doctors.data ?? [])]}
            optionLabel="display_name"
            optionValue="id"
            onChange={(e) => setPractitionerId(e.value)}
          />
        </div>
        <p className="muted">
          {today} · times in {timeZone} · <strong>{waiting}</strong> waiting
        </p>
      </div>
      {action.isError && <Message severity="error" text={errorMessage(action.error)} />}
      {queue.isError ? (
        <QueryError message={errorMessage(queue.error)} retry={() => queue.refetch()} />
      ) : (
        <DataTable
          value={queue.data?.entries ?? []}
          loading={queue.isLoading}
          dataKey="id"
          size="small"
          emptyMessage="No appointments today."
          rowClassName={(e: QueueEntry) => ({
            'row-muted': e.status === 'completed' || e.status === 'no_show',
          })}
        >
          <Column header="#" body={(e: QueueEntry) => e.position ?? ''} style={{ width: '3rem' }} />
          <Column header="Time" body={(e: QueueEntry) => formatTime(e.start_at, timeZone)} />
          <Column
            header="Patient"
            body={(e: QueueEntry) => (
              <>
                <strong>{e.patient.name}</strong> <UrgencyTag urgency={e.urgency} />
                <div className="muted small">{e.medical_record_number}</div>
              </>
            )}
          />
          {!practitionerId && (
            <Column header="Doctor" body={(e: QueueEntry) => e.practitioner.name} />
          )}
          <Column field="reason" header="Reason" />
          <Column
            header="Status"
            body={(e: QueueEntry) => <AppointmentStatusTag status={e.status} />}
          />
          <Column
            header="NEWS2"
            body={(e: QueueEntry) => <News2Badge score={e.news2_score} risk={e.news2_risk} />}
          />
          <Column
            header="Waiting"
            body={(e: QueueEntry) => (e.waiting_minutes === null ? '' : `${e.waiting_minutes} min`)}
          />
          <Column header="" body={actions} />
        </DataTable>
      )}
      {vitalsFor && (
        <VitalsDialog
          visible
          patientId={vitalsFor.patient.id}
          patientName={vitalsFor.patient.name}
          appointmentId={vitalsFor.id}
          onHide={() => setVitalsFor(null)}
          onSaved={() => {
            setVitalsFor(null);
            refresh();
          }}
        />
      )}
    </>
  );
}
