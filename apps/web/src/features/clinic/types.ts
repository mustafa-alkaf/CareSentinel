export type AppointmentStatus =
  'booked' | 'checked_in' | 'in_consultation' | 'completed' | 'cancelled' | 'no_show';
export type Urgency = 'routine' | 'urgent';

export type PatientSummary = {
  id: string;
  medical_record_number: string;
  given_name: string;
  family_name: string;
  date_of_birth: string | null;
  sex_at_birth: string | null;
  phone: string | null;
  email: string | null;
};

export type Patient = PatientSummary & {
  address_line_1: string | null;
  address_line_2: string | null;
  city: string | null;
  state: string | null;
  postal_code: string | null;
  country: string | null;
  emergency_contact_name: string | null;
  emergency_contact_phone: string | null;
  emergency_contact_relationship: string | null;
  has_account: boolean;
  is_active: boolean;
  created_at: string;
};

export type PatientPage = { total: number; limit: number; offset: number; items: PatientSummary[] };

/** Fields accepted when registering or updating a patient. */
export type PatientInput = {
  given_name: string;
  family_name: string;
  date_of_birth?: string | null;
  sex_at_birth?: string | null;
  email?: string | null;
  phone?: string | null;
  city?: string | null;
  postal_code?: string | null;
  emergency_contact_name?: string | null;
  emergency_contact_phone?: string | null;
};

export type Department = { id: string; code: string; name: string; description: string | null };

export type Practitioner = {
  id: string;
  department_id: string;
  role: 'doctor' | 'nurse';
  given_name: string;
  family_name: string;
  title: string | null;
  specialty: string | null;
  display_name: string;
};

export type Slot = { start_at: string; end_at: string };
export type DaySlots = { practitioner_id: string; date: string; timezone: string; slots: Slot[] };

export type Appointment = {
  id: string;
  patient: { id: string; name: string };
  medical_record_number: string;
  practitioner: { id: string; name: string };
  department: string;
  start_at: string;
  end_at: string;
  status: AppointmentStatus;
  source: 'reception' | 'patient_portal' | 'triage';
  urgency: Urgency;
  reason: string | null;
  checked_in_at: string | null;
  consultation_started_at: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  cancellation_reason: string | null;
  encounter_id: string | null;
};

export type QueueEntry = Appointment & {
  position: number | null;
  waiting_minutes: number | null;
  news2_score: number | null;
  news2_risk: 'low' | 'low_medium' | 'medium' | 'high' | null;
  vitals_recorded_at: string | null;
};
export type QueueResponse = { date: string; timezone: string; entries: QueueEntry[] };

export type BookingRequest = {
  practitioner_id: string;
  start_at: string;
  reason?: string;
  urgency?: Urgency;
  patient_id?: string;
};

export type AppointmentAction = 'check-in' | 'start' | 'complete' | 'no-show';
