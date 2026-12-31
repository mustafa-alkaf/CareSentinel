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

export type UrgencyLevel = 'routine' | 'soon' | 'urgent' | 'emergency';

export type RedFlagRule = {
  id: string;
  title: string;
  level: UrgencyLevel;
  category: string;
  advice: string;
  rationale: string;
  source: string;
};

export type RedFlagQuestion = { key: string; text: string; level: UrgencyLevel };

export type RedFlags = {
  ruleset_version: string;
  level: UrgencyLevel | null;
  summary: string;
  /** Rules the recorded observations satisfy. */
  fired: RedFlagRule[];
  /** Rules already part-way matched that an answer could still raise the level above. */
  unanswered: RedFlagRule[];
  /** What to ask or measure next, most urgent first. */
  questions: RedFlagQuestion[];
  notice: string;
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
  /** Written in this visit, whatever their status now. */
  prescriptions: Prescription[];
  /** The patient's current prescriptions, from any visit. */
  medications: Prescription[];
  /** Requested in this visit. */
  lab_orders: LabOrder[];
  allergies: AllergyList;
  /** Computed from the latest recorded observations; null until any are recorded. */
  red_flags: RedFlags | null;
};

export type ClinicalSummary = {
  allergies: AllergyList;
  problems: Diagnosis[];
  medications: Prescription[];
  lab_orders: LabOrder[];
  latest_vitals: VitalSigns | null;
  recent_encounters: EncounterSummary[];
};

export type TimelineKind =
  | 'appointment'
  | 'encounter'
  | 'vitals'
  | 'diagnosis'
  | 'note'
  | 'allergy'
  | 'prescription'
  | 'lab';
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

export type Product = { strength: string; form: string; route: string };
export type Drug = {
  code: string;
  name: string;
  synonyms: string[];
  classes: string[];
  products: Product[];
  caution: string | null;
};

export type AlertSeverity = 'contraindicated' | 'major' | 'moderate';
export type PrescriptionAlert = {
  kind: 'allergy' | 'interaction' | 'duplicate' | 'caution';
  severity: AlertSeverity;
  rule: string;
  message: string;
  advice: string | null;
  related_prescription_id: string | null;
  related_allergy_id: string | null;
  overridden: boolean;
};

/** What the safety checks need. */
export type PrescriptionDraft = { drug_code: string; strength: string; form: string };
export type PrescriptionInput = PrescriptionDraft & {
  dose: string;
  frequency: string;
  duration_days?: number | null;
  instructions?: string | null;
  override_reason?: string | null;
};
export type PrescriptionCheck = {
  formulary_version: string;
  blocked: boolean;
  override_required: boolean;
  alerts: PrescriptionAlert[];
};
export type PrescriptionStatus = 'active' | 'completed' | 'stopped' | 'entered_in_error';
export type Prescription = {
  id: string;
  encounter_id: string;
  drug_code: string;
  drug_name: string;
  strength: string;
  form: string;
  route: string;
  dose: string;
  frequency: string;
  duration_days: number | null;
  quantity: string | null;
  instructions: string | null;
  start_on: string;
  end_on: string | null;
  status: PrescriptionStatus;
  prescriber_name: string;
  issued_at: string;
  override_reason: string | null;
  stop_reason: string | null;
  stopped_at: string | null;
  alerts: PrescriptionAlert[];
};

export type LabAnalyte = {
  code: string;
  name: string;
  unit: string;
  decimals: number;
  reference: string;
  note: string | null;
};
export type LabPanel = { code: string; name: string; specimen: string; analytes: LabAnalyte[] };

export type ResultFlag = 'normal' | 'low' | 'high' | 'critical_low' | 'critical_high';
export type LabResult = {
  id: string;
  analyte_code: string;
  analyte_name: string;
  value: number | null;
  text_value: string | null;
  unit: string;
  decimals: number;
  flag: ResultFlag;
  reference_text: string | null;
  note: string | null;
  recorded_at: string;
  recorded_by: string | null;
};
export type LabOrderStatus = 'ordered' | 'collected' | 'resulted' | 'cancelled';
export type LabOrder = {
  id: string;
  encounter_id: string;
  patient_id: string;
  panel_code: string;
  panel_name: string;
  specimen: string;
  priority: 'routine' | 'urgent';
  status: LabOrderStatus;
  clinical_details: string | null;
  ordered_at: string;
  ordered_by: string;
  collected_at: string | null;
  resulted_at: string | null;
  cancel_reason: string | null;
  reviewed_at: string | null;
  reviewed_by: string | null;
  review_comment: string | null;
  has_critical_result: boolean;
  results: LabResult[];
};
export type LabOrderInput = {
  panel_code: string;
  priority?: 'routine' | 'urgent';
  clinical_details?: string | null;
};
export type LabResultEntry = {
  analyte_code: string;
  value?: number | null;
  text_value?: string | null;
};
export type LabWorklistEntry = {
  order: LabOrder;
  patient_name: string;
  medical_record_number: string;
};
