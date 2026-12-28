import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Calendar } from 'primereact/calendar';
import { Dropdown } from 'primereact/dropdown';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { SelectButton } from 'primereact/selectbutton';
import { errorMessage } from '../../../services/api';
import { bookAppointment, getDepartments, getPractitioners, getSlots } from '../api';
import { calendarDate, formatTime, useClinicTimezone } from '../time';
import type { Appointment, Urgency } from '../types';

type Props = {
  /** Set when staff book for a patient; omitted when patients book for themselves. */
  patientId?: string;
  allowUrgency?: boolean;
  onBooked: (appointment: Appointment) => void;
};

export function BookingPanel({ patientId, allowUrgency = false, onBooked }: Props) {
  const timeZone = useClinicTimezone();
  const queryClient = useQueryClient();
  const [departmentId, setDepartmentId] = useState<string>();
  const [practitionerId, setPractitionerId] = useState<string>();
  const [day, setDay] = useState<Date | null>(null);
  const [slot, setSlot] = useState<string>();
  const [reason, setReason] = useState('');
  const [urgency, setUrgency] = useState<Urgency>('routine');

  const departments = useQuery({ queryKey: ['departments'], queryFn: getDepartments });
  const practitioners = useQuery({
    queryKey: ['practitioners', departmentId],
    queryFn: () => getPractitioners(departmentId),
    enabled: Boolean(departmentId),
  });
  const date = day ? calendarDate(day) : undefined;
  const slots = useQuery({
    queryKey: ['slots', practitionerId, date],
    queryFn: () => getSlots(practitionerId!, date!),
    enabled: Boolean(practitionerId && date),
  });
  const booking = useMutation({
    mutationFn: () =>
      bookAppointment({
        practitioner_id: practitionerId!,
        start_at: slot!,
        reason: reason.trim() || undefined,
        urgency,
        patient_id: patientId,
      }),
    onSuccess: (appointment) => {
      queryClient.invalidateQueries({ queryKey: ['slots'] });
      setSlot(undefined);
      setReason('');
      onBooked(appointment);
    },
    onError: () => queryClient.invalidateQueries({ queryKey: ['slots'] }),
  });

  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const lastDay = new Date(today);
  lastDay.setDate(lastDay.getDate() + 60);

  return (
    <div className="booking">
      <div className="booking-grid">
        <div>
          <label htmlFor="booking-department">Department</label>
          <Dropdown
            inputId="booking-department"
            value={departmentId}
            options={departments.data ?? []}
            optionLabel="name"
            optionValue="id"
            placeholder="Choose a department"
            loading={departments.isLoading}
            onChange={(e) => {
              setDepartmentId(e.value);
              setPractitionerId(undefined);
              setSlot(undefined);
            }}
          />
        </div>
        <div>
          <label htmlFor="booking-practitioner">Doctor</label>
          <Dropdown
            inputId="booking-practitioner"
            value={practitionerId}
            options={practitioners.data ?? []}
            optionLabel="display_name"
            optionValue="id"
            placeholder={departmentId ? 'Choose a doctor' : 'Choose a department first'}
            disabled={!departmentId}
            onChange={(e) => {
              setPractitionerId(e.value);
              setSlot(undefined);
            }}
          />
        </div>
        <div>
          <label htmlFor="booking-date">Date</label>
          <Calendar
            inputId="booking-date"
            value={day}
            onChange={(e) => {
              setDay(e.value ?? null);
              setSlot(undefined);
            }}
            minDate={today}
            maxDate={lastDay}
            disabledDays={[0, 6]}
            dateFormat="D d M yy"
            showIcon
            disabled={!practitionerId}
          />
        </div>
      </div>

      {practitionerId && date && (
        <fieldset className="slots" aria-busy={slots.isFetching}>
          <legend>Available times ({timeZone})</legend>
          {slots.isError && <Message severity="error" text={errorMessage(slots.error)} />}
          {slots.data?.slots.length === 0 && (
            <Message severity="info" text="No free times on this day. Please try another date." />
          )}
          <div className="slot-list">
            {slots.data?.slots.map((s) => (
              <Button
                key={s.start_at}
                type="button"
                label={formatTime(s.start_at, timeZone)}
                outlined={slot !== s.start_at}
                size="small"
                aria-pressed={slot === s.start_at}
                onClick={() => setSlot(s.start_at)}
              />
            ))}
          </div>
        </fieldset>
      )}

      {slot && (
        <>
          <label htmlFor="booking-reason">Reason for visit (optional)</label>
          <InputTextarea
            id="booking-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={2}
            maxLength={1000}
            autoResize
          />
          {allowUrgency && (
            <>
              <label id="booking-urgency">Urgency</label>
              <SelectButton
                aria-labelledby="booking-urgency"
                value={urgency}
                onChange={(e) => setUrgency(e.value ?? 'routine')}
                options={[
                  { label: 'Routine', value: 'routine' },
                  { label: 'Urgent', value: 'urgent' },
                ]}
              />
            </>
          )}
          {booking.isError && <Message severity="error" text={errorMessage(booking.error)} />}
          <div className="actions">
            <Button
              label={`Book ${formatTime(slot, timeZone)}`}
              icon="pi pi-calendar-plus"
              loading={booking.isPending}
              onClick={() => booking.mutate()}
            />
          </div>
        </>
      )}
    </div>
  );
}
