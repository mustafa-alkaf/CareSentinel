import { describe, expect, it } from 'vitest';
import { visibleNavigation } from '../src/app/navigation';
import {
  alertSeverity,
  directions,
  news2Severity,
  vitalsSummary,
} from '../src/features/record/labels';
import type { VitalSigns } from '../src/features/record/types';

const vitals: VitalSigns = {
  id: 'v1',
  patient_id: 'p1',
  appointment_id: null,
  encounter_id: null,
  recorded_at: '2030-01-07T09:00:00Z',
  recorded_by: 'Priya Nair',
  respiratory_rate: 22,
  spo2: 94,
  on_supplemental_oxygen: true,
  temperature_c: 38.25,
  systolic_bp: 104,
  diastolic_bp: 66,
  heart_rate: 118,
  consciousness: 'alert',
  weight_kg: null,
  height_cm: null,
  bmi: null,
  pain_score: 3,
  news2_score: 9,
  news2_risk: 'high',
  news2_note: null,
};

describe('NEWS2 display', () => {
  it('marks medium and high risk as needing an urgent response', () => {
    expect(news2Severity('high')).toBe('danger');
    expect(news2Severity('medium')).toBe('danger');
    expect(news2Severity('low_medium')).toBe('warning');
    expect(news2Severity('low')).toBe('success');
    expect(news2Severity(null)).toBe('info');
  });

  it('summarises observations on one line, leaving out what was not measured', () => {
    expect(vitalsSummary(vitals)).toBe(
      'BP 104/66 · HR 118 · RR 22 · SpO2 94% on O2 · T 38.3°C · Pain 3/10',
    );
    const none = { ...vitals, systolic_bp: null, heart_rate: null, respiratory_rate: null };
    expect(vitalsSummary({ ...none, spo2: null, temperature_c: null, pain_score: null })).toBe(
      'No observations',
    );
  });
});

describe('clinical record navigation', () => {
  const paths = (roles: Parameters<typeof visibleNavigation>[1]) =>
    visibleNavigation(true, roles).flatMap((s) => s.items.map((i) => i.path));

  it('gives patients their health record and admins the emergency access log', () => {
    expect(paths(['patient'])).toContain('/my/health');
    expect(paths(['doctor'])).not.toContain('/my/health');
    expect(paths(['clinic_admin'])).toContain('/admin/emergency-access');
    expect(paths(['doctor'])).not.toContain('/admin/emergency-access');
  });
});

describe('prescribing display', () => {
  it('shows contraindications as errors, major alerts as warnings and the rest as information', () => {
    expect(alertSeverity('contraindicated')).toBe('error');
    expect(alertSeverity('major')).toBe('warn');
    expect(alertSeverity('moderate')).toBe('info');
  });

  it('writes directions with the course length only when there is one', () => {
    expect(
      directions({ dose: '1 capsule', frequency: 'three times a day', duration_days: 5 }),
    ).toBe('1 capsule three times a day for 5 days');
    expect(directions({ dose: '1 tablet', frequency: 'once a day', duration_days: 1 })).toBe(
      '1 tablet once a day for 1 day',
    );
    expect(directions({ dose: '2 puffs', frequency: 'when required', duration_days: null })).toBe(
      '2 puffs when required',
    );
  });
});
