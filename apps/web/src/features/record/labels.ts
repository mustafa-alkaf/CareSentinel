import type {
  AlertSeverity,
  Consciousness,
  News2Risk,
  Prescription,
  PrescriptionStatus,
  TimelineKind,
  VitalSigns,
} from './types';

export const NEWS2_RISK_LABEL: Record<News2Risk, string> = {
  low: 'Low',
  low_medium: 'Low–medium',
  medium: 'Medium',
  high: 'High',
};

/** Tag colour for a NEWS2 risk band (RCP: medium and high need an urgent clinical response). */
export function news2Severity(risk: News2Risk | null): 'success' | 'warning' | 'danger' | 'info' {
  if (risk === 'high' || risk === 'medium') return 'danger';
  if (risk === 'low_medium') return 'warning';
  if (risk === 'low') return 'success';
  return 'info';
}

export const CONSCIOUSNESS_OPTIONS: { label: string; value: Consciousness }[] = [
  { label: 'Alert', value: 'alert' },
  { label: 'New confusion', value: 'new_confusion' },
  { label: 'Responds to voice', value: 'voice' },
  { label: 'Responds to pain', value: 'pain' },
  { label: 'Unresponsive', value: 'unresponsive' },
];

/** One-line summary of a set of observations, e.g. "BP 124/78 · HR 72 · SpO2 98%". */
export function vitalsSummary(v: VitalSigns): string {
  const parts: string[] = [];
  if (v.systolic_bp !== null) parts.push(`BP ${v.systolic_bp}/${v.diastolic_bp}`);
  if (v.heart_rate !== null) parts.push(`HR ${v.heart_rate}`);
  if (v.respiratory_rate !== null) parts.push(`RR ${v.respiratory_rate}`);
  if (v.spo2 !== null) parts.push(`SpO2 ${v.spo2}%${v.on_supplemental_oxygen ? ' on O2' : ''}`);
  if (v.temperature_c !== null) parts.push(`T ${v.temperature_c.toFixed(1)}°C`);
  if (v.weight_kg !== null) parts.push(`${v.weight_kg} kg`);
  if (v.bmi !== null) parts.push(`BMI ${v.bmi}`);
  if (v.pain_score !== null) parts.push(`Pain ${v.pain_score}/10`);
  return parts.join(' · ') || 'No observations';
}

export const TIMELINE_ICON: Record<TimelineKind, string> = {
  appointment: 'pi pi-calendar',
  encounter: 'pi pi-briefcase',
  vitals: 'pi pi-heart',
  diagnosis: 'pi pi-tag',
  note: 'pi pi-file-edit',
  allergy: 'pi pi-exclamation-triangle',
  prescription: 'pi pi-box',
};

export const NOTE_SECTIONS = [
  { key: 'subjective', label: 'Subjective', hint: 'History in the patient’s words' },
  { key: 'objective', label: 'Objective', hint: 'Examination and findings' },
  { key: 'assessment', label: 'Assessment', hint: 'Your clinical impression' },
  { key: 'plan', label: 'Plan', hint: 'Treatment, advice, follow-up' },
] as const;

export const ALERT_LABEL: Record<AlertSeverity, string> = {
  contraindicated: 'Contraindicated',
  major: 'Major',
  moderate: 'For information',
};

/** PrimeReact Message severity for a prescribing alert. */
export function alertSeverity(severity: AlertSeverity): 'error' | 'warn' | 'info' {
  if (severity === 'contraindicated') return 'error';
  return severity === 'major' ? 'warn' : 'info';
}

export const PRESCRIPTION_STATUS_LABEL: Record<PrescriptionStatus, string> = {
  active: 'Current',
  completed: 'Course finished',
  stopped: 'Stopped',
  entered_in_error: 'Entered in error',
};

/** "1 capsule three times a day for 5 days" */
export function directions(p: Pick<Prescription, 'dose' | 'frequency' | 'duration_days'>): string {
  const course = p.duration_days
    ? ` for ${p.duration_days} day${p.duration_days === 1 ? '' : 's'}`
    : '';
  return `${p.dose} ${p.frequency}${course}`;
}
