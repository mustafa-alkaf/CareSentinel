import { api } from '../../services/api';
import type {
  Access,
  Allergy,
  AllergyInput,
  AllergyList,
  ClinicalSummary,
  Diagnosis,
  DiagnosisInput,
  Drug,
  EmergencyAccessGrant,
  Encounter,
  Icd10Code,
  LabOrder,
  LabOrderInput,
  LabPanel,
  LabResultEntry,
  LabWorklistEntry,
  Note,
  NoteInput,
  Prescription,
  PrescriptionCheck,
  PrescriptionDraft,
  PrescriptionInput,
  Timeline,
  VitalSigns,
  VitalSignsInput,
} from './types';

const data = <T>(promise: Promise<{ data: T }>) => promise.then((r) => r.data);

// Access and summary
export const getAccess = (patientId: string) =>
  data(api.get<Access>(`/patients/${patientId}/access`));
export const requestEmergencyAccess = (patientId: string, reason: string) =>
  data(api.post<EmergencyAccessGrant>(`/patients/${patientId}/emergency-access`, { reason }));
export const getSummary = (patientId: string) =>
  data(api.get<ClinicalSummary>(`/patients/${patientId}/clinical-summary`));
export const getTimeline = (patientId: string) =>
  data(api.get<Timeline>(`/patients/${patientId}/timeline`));
export const getMySummary = () => data(api.get<ClinicalSummary>('/patients/me/clinical-summary'));
export const getMyTimeline = () => data(api.get<Timeline>('/patients/me/timeline'));
export const getEmergencyAccessLog = () =>
  data(api.get<EmergencyAccessGrant[]>('/audit/emergency-access'));

// Vitals and allergies
export const recordVitals = (patientId: string, input: VitalSignsInput) =>
  data(api.post<VitalSigns>(`/patients/${patientId}/vitals`, input));
export const addAllergy = (patientId: string, input: AllergyInput) =>
  data(api.post<Allergy>(`/patients/${patientId}/allergies`, input));
export const updateAllergy = (patientId: string, allergyId: string, status: Allergy['status']) =>
  data(api.patch<Allergy>(`/patients/${patientId}/allergies/${allergyId}`, { status }));
export const confirmAllergiesReviewed = (patientId: string) =>
  data(api.post<AllergyList>(`/patients/${patientId}/allergies/reviewed`));
export const updateDiagnosis = (
  patientId: string,
  diagnosisId: string,
  change: Partial<Pick<Diagnosis, 'clinical_status' | 'is_chronic' | 'rank'>>,
) => data(api.patch<Diagnosis>(`/patients/${patientId}/diagnoses/${diagnosisId}`, change));

// The visit
export const getEncounter = (id: string) => data(api.get<Encounter>(`/encounters/${id}`));
export const updateChiefComplaint = (id: string, chief_complaint: string | null) =>
  data(api.patch<Encounter>(`/encounters/${id}`, { chief_complaint }));
export const createNote = (encounterId: string, input: NoteInput) =>
  data(api.post<Note>(`/encounters/${encounterId}/notes`, input));
export const saveNote = (encounterId: string, noteId: string, input: NoteInput) =>
  data(api.put<Note>(`/encounters/${encounterId}/notes/${noteId}`, input));
export const signNote = (encounterId: string, noteId: string) =>
  data(api.post<Note>(`/encounters/${encounterId}/notes/${noteId}/sign`));
export const discardNote = (encounterId: string, noteId: string) =>
  api.delete(`/encounters/${encounterId}/notes/${noteId}`);
export const addAddendum = (encounterId: string, noteId: string, body: string) =>
  data(api.post<Note>(`/encounters/${encounterId}/notes/${noteId}/addenda`, { body }));
export const addDiagnosis = (encounterId: string, input: DiagnosisInput) =>
  data(api.post<Diagnosis>(`/encounters/${encounterId}/diagnoses`, input));
export const searchIcd10 = (q: string) =>
  data(api.get<Icd10Code[]>('/terminology/icd10', { params: { q, limit: 15 } }));

// Prescribing
export const searchDrugs = (q: string) =>
  data(api.get<Drug[]>('/terminology/drugs', { params: { q, limit: 15 } }));
export const checkPrescription = (encounterId: string, draft: PrescriptionDraft) =>
  data(api.post<PrescriptionCheck>(`/encounters/${encounterId}/prescriptions/check`, draft));
export const prescribe = (encounterId: string, input: PrescriptionInput) =>
  data(api.post<Prescription>(`/encounters/${encounterId}/prescriptions`, input));
export const stopPrescription = (
  patientId: string,
  prescriptionId: string,
  status: 'stopped' | 'entered_in_error',
  reason: string,
) =>
  data(
    api.patch<Prescription>(`/patients/${patientId}/prescriptions/${prescriptionId}`, {
      status,
      reason,
    }),
  );

// Laboratory tests
export const searchLabPanels = (q: string) =>
  data(api.get<LabPanel[]>('/terminology/lab-panels', { params: { q, limit: 20 } }));
export const orderLabPanel = (encounterId: string, input: LabOrderInput) =>
  data(api.post<LabOrder>(`/encounters/${encounterId}/lab-orders`, input));
export const getPatientLabOrders = (patientId: string) =>
  data(api.get<LabOrder[]>(`/patients/${patientId}/lab-orders`));
export const getLabWorklist = () => data(api.get<LabWorklistEntry[]>('/lab-orders/worklist'));
export const markSpecimenCollected = (orderId: string) =>
  data(api.post<LabOrder>(`/lab-orders/${orderId}/collected`));
export const recordLabResults = (orderId: string, results: LabResultEntry[]) =>
  data(api.post<LabOrder>(`/lab-orders/${orderId}/results`, { results }));
export const reviewLabResults = (orderId: string, comment: string | null) =>
  data(api.post<LabOrder>(`/lab-orders/${orderId}/review`, { comment }));
export const cancelLabOrder = (orderId: string, reason: string) =>
  data(api.post<LabOrder>(`/lab-orders/${orderId}/cancel`, { reason }));
