import { Tag } from 'primereact/tag';
import type { AppointmentStatus, Urgency } from '../types';

const LABELS: Record<
  AppointmentStatus,
  [string, 'info' | 'warning' | 'success' | 'danger' | 'secondary' | 'contrast']
> = {
  booked: ['Booked', 'info'],
  checked_in: ['Waiting', 'warning'],
  in_consultation: ['With doctor', 'contrast'],
  completed: ['Completed', 'success'],
  cancelled: ['Cancelled', 'secondary'],
  no_show: ['No-show', 'danger'],
};

export function AppointmentStatusTag({ status }: { status: AppointmentStatus }) {
  const [label, severity] = LABELS[status];
  return <Tag value={label} severity={severity} />;
}

export function UrgencyTag({ urgency }: { urgency: Urgency }) {
  return urgency === 'urgent' ? (
    <Tag value="Urgent" severity="danger" icon="pi pi-exclamation-triangle" />
  ) : null;
}
