import { api } from '../../services/api';
import type {
  Appointment,
  AppointmentAction,
  BookingRequest,
  DaySlots,
  Department,
  Patient,
  PatientInput,
  PatientPage,
  Practitioner,
  QueueResponse,
} from './types';

const data = <T>(promise: Promise<{ data: T }>) => promise.then((r) => r.data);

export const searchPatients = (search: string, offset: number, limit = 20) =>
  data(api.get<PatientPage>('/patients', { params: { search, offset, limit } }));
export const getPatient = (id: string) => data(api.get<Patient>(`/patients/${id}`));
export const registerPatient = (input: PatientInput) => data(api.post<Patient>('/patients', input));
export const getPatientAppointments = (id: string) =>
  data(api.get<Appointment[]>(`/patients/${id}/appointments`));

export const getMyProfile = () => data(api.get<Patient>('/patients/me'));
export const createMyProfile = (input: PatientInput) =>
  data(api.post<Patient>('/patients/me', input));
export const updateMyProfile = (input: PatientInput) =>
  data(api.put<Patient>('/patients/me', input));

export const getDepartments = () => data(api.get<Department[]>('/departments'));
export const getPractitioners = (departmentId?: string) =>
  data(
    api.get<Practitioner[]>('/practitioners', {
      params: { department_id: departmentId, role: 'doctor' },
    }),
  );
export const getMyPractitioner = () => data(api.get<Practitioner>('/practitioners/me'));
export const getSlots = (practitionerId: string, date: string) =>
  data(api.get<DaySlots>(`/practitioners/${practitionerId}/slots`, { params: { date } }));

export const bookAppointment = (request: BookingRequest) =>
  data(api.post<Appointment>('/appointments', request));
export const getMyAppointments = () => data(api.get<Appointment[]>('/appointments/mine'));
export const cancelAppointment = (id: string, reason?: string) =>
  data(api.post<Appointment>(`/appointments/${id}/cancel`, { reason }));
export const runAppointmentAction = (id: string, action: AppointmentAction) =>
  data(api.post<Appointment>(`/appointments/${id}/${action}`));

export const getQueue = (date: string, practitionerId?: string) =>
  data(api.get<QueueResponse>('/queue', { params: { date, practitioner_id: practitionerId } }));
