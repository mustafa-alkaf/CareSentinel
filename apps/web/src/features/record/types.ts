export type Consciousness = 'alert' | 'new_confusion' | 'voice' | 'pain' | 'unresponsive';
export type News2Risk = 'low' | 'low_medium' | 'medium' | 'high';

export type VitalSigns = {
  id: string;
  patient_id: string;
  appointment_id: string | null;
  encounter_id: string | null;
  recorded_at: string;
  recorded_by: string | null;
  respiratory_rate: number | null;
  spo2: number | null;
  on_supplemental_oxygen: boolean | null;
  temperature_c: number | null;
  systolic_bp: number | null;
  diastolic_bp: number | null;
  heart_rate: number | null;
  consciousness: Consciousness | null;
  weight_kg: number | null;
  height_cm: number | null;
  bmi: number | null;
  pain_score: number | null;
  news2_score: number | null;
  news2_risk: News2Risk | null;
  news2_note: string | null;
};

export type VitalSignsInput = {
  appointment_id?: string;
  encounter_id?: string;
  respiratory_rate?: number | null;
  spo2?: number | null;
  on_supplemental_oxygen?: boolean | null;
  temperature_c?: number | null;
  systolic_bp?: number | null;
  diastolic_bp?: number | null;
  heart_rate?: number | null;
  consciousness?: Consciousness | null;
  weight_kg?: number | null;
  height_cm?: number | null;
  pain_score?: number | null;
};

export type NoteKind = 'progress' | 'addendum';
export type Note = {
  id: string;
  encounter_id: string;
  author_user_id: string;
  author_name: string;
  kind: NoteKind;
  status: 'draft' | 'signed';
  amends_note_id: string | null;
  subjective: string | null;
  objective: string | null;
  assessment: string | null;
  plan: string | null;
  body: string | null;
  signed_at: string | null;
  created_at: string;
  updated_at: string;
};
export type NoteInput = Pick<Note, 'subjective' | 'objective' | 'assessment' | 'plan'>;

export type ClinicalStatus = 'active' | 'resolved' | 'entered_in_error';
export type Diagnosis = {
  id: string;
  patient_id: string;
  encounter_id: string;
  code: string;
  description: string;
  rank: 'primary' | 'secondary';
  clinical_status: ClinicalStatus;
  is_chronic: boolean;
  onset_on: string | null;
  resolved_on: string | null;
  comment: string | null;
  recorded_at: string;
};
export type DiagnosisInput = {
  code: string;
  rank: 'primary' | 'secondary';
  is_chronic: boolean;
  comment?: string;
};

export type Icd10Code = {
  code: string;
  billable: boolean;
  short_description: string;
  long_description: string;
};

export type AllergyCategory = 'medication' | 'food' | 'environment' | 'other';
export type AllergySeverity = 'mild' | 'moderate' | 'severe';
export type Allergy = {
  id: string;
  substance: string;
  category: AllergyCategory;
  drug_code: string | null;
  drug_class: string | null;
  reaction: string | null;
  severity: AllergySeverity | null;
  status: 'active' | 'inactive' | 'entered_in_error';
  created_at: string;
};
export type AllergyInput = {
  substance: string;
  category: AllergyCategory;
  reaction?: string;
  severity?: AllergySeverity | null;
};
export type AllergyList = { reviewed_at: string | null; allergies: Allergy[] };

export type EncounterSummary = {
  id: string;
  status: 'in_progress' | 'finished';
  practitioner_name: string;
  started_at: string;
  finished_at: string | null;
  chief_complaint: string | null;
  primary_diagnosis: string | null;
};

export type Encounter = {
  id: string;
  status: 'in_progress' | 'finished';
  appointment_id: string | null;
  patient: {
    id: string;
    name: string;
    medical_record_number: string;
    date_of_birth: string | null;
    sex_at_birth: string | null;
  };
  practitioner_id: string;
  practitioner_name: string;
  started_at: string;
  finished_at: string | null;
  chief_complaint: string | null;
  vitals: VitalSigns[];
  notes: Note[];
  diagnoses: Diagnosis[];
  allergies: AllergyList;
};

export type ClinicalSummary = {
  allergies: AllergyList;
  problems: Diagnosis[];
  latest_vitals: VitalSigns | null;
  recent_encounters: EncounterSummary[];
};

export type TimelineKind =
  'appointment' | 'encounter' | 'vitals' | 'diagnosis' | 'note' | 'allergy';
export type TimelineEvent = {
  kind: TimelineKind;
  occurred_at: string;
  title: string;
  detail: string | null;
  status: string | null;
  reference_id: string;
  encounter_id: string | null;
};
export type Timeline = { patient_id: string; events: TimelineEvent[] };

export type Access = {
  basis: 'treating' | 'emergency' | null;
  can_request_emergency: boolean;
  emergency_expires_at: string | null;
};

export type EmergencyAccessGrant = {
  id: string;
  user_id: string;
  user_name: string;
  patient_id: string;
  patient_name: string;
  medical_record_number: string;
  reason: string;
  granted_at: string;
  expires_at: string;
};
