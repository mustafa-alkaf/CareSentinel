import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { isAxiosError } from 'axios';
import { Link } from 'react-router-dom';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { confirmDialog } from 'primereact/confirmdialog';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import { errorMessage } from '../../../services/api';
import { cancelAppointment, getMyAppointments, getMyProfile } from '../api';
import { AppointmentStatusTag } from '../components/AppointmentStatusTag';
import { BookingPanel } from '../components/BookingPanel';
import { formatDateTime, useClinicTimezone } from '../time';
import type { Appointment } from '../types';

export default function MyAppointmentsPage() {
  const timeZone = useClinicTimezone();
  const queryClient = useQueryClient();
  const [booked, setBooked] = useState<Appointment | null>(null);
  const profile = useQuery({ queryKey: ['my-profile'], queryFn: getMyProfile, retry: false });
  const appointments = useQuery({
    queryKey: ['my-appointments'],
    queryFn: getMyAppointments,
    enabled: profile.isSuccess,
  });
  const cancel = useMutation({
    mutationFn: (id: string) => cancelAppointment(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['my-appointments'] }),
  });

  if (profile.isLoading) return <ProgressSpinner aria-label="Loading" />;
  if (profile.isError) {
    const missing = isAxiosError(profile.error) && profile.error.response?.status === 404;
    return missing ? (
      <Card title="Complete your profile">
        <p>Before booking, please tell us a few details about yourself.</p>
        <Link to="/my/profile">
          <Button label="Complete profile" icon="pi pi-user-edit" />
        </Link>
      </Card>
    ) : (
      <Message severity="error" text={errorMessage(profile.error)} />
    );
  }

  const now = new Date();
  const all = appointments.data ?? [];
  const upcoming = all
    .filter((a) => new Date(a.start_at) >= now && a.status === 'booked')
    .reverse();
  const past = all.filter((a) => !upcoming.includes(a));
  const confirmCancel = (a: Appointment) =>
    confirmDialog({
      header: 'Cancel appointment?',
      message: `Cancel your appointment with ${a.practitioner.name} on ${formatDateTime(a.start_at, timeZone)}?`,
      icon: 'pi pi-exclamation-triangle',
      acceptLabel: 'Cancel appointment',
      rejectLabel: 'Keep it',
      acceptClassName: 'p-button-danger',
      accept: () => cancel.mutate(a.id),
    });

  const item = (a: Appointment, cancellable: boolean) => (
    <li key={a.id} className="appointment-item">
      <div>
        <strong>{formatDateTime(a.start_at, timeZone)}</strong>
        <div>
          {a.practitioner.name} · {a.department}
        </div>
        {a.reason && <div className="muted">{a.reason}</div>}
      </div>
      <div className="row-actions">
        <AppointmentStatusTag status={a.status} />
        {cancellable && (
          <Button
            label="Cancel"
            size="small"
            text
            severity="danger"
            onClick={() => confirmCancel(a)}
          />
        )}
      </div>
    </li>
  );

  return (
    <>
      <h1>My appointments</h1>
      {booked && (
        <Message
          severity="success"
          text={`Booked with ${booked.practitioner.name} on ${formatDateTime(booked.start_at, timeZone)}.`}
        />
      )}
      {cancel.isError && <Message severity="error" text={errorMessage(cancel.error)} />}
      <div className="two-column">
        <Card title="Upcoming">
          {upcoming.length === 0 ? (
            <p className="muted">No upcoming appointments.</p>
          ) : (
            <ul className="appointment-list">{upcoming.map((a) => item(a, true))}</ul>
          )}
        </Card>
        <Card title="Book an appointment">
          <BookingPanel
            onBooked={(a) => {
              setBooked(a);
              queryClient.invalidateQueries({ queryKey: ['my-appointments'] });
            }}
          />
        </Card>
      </div>
      {past.length > 0 && (
        <Card title="Past and cancelled">
          <ul className="appointment-list">{past.map((a) => item(a, false))}</ul>
        </Card>
      )}
    </>
  );
}
