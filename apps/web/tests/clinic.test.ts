import { describe, expect, it } from 'vitest';
import { visibleNavigation } from '../src/app/navigation';
import { patientSchema } from '../src/features/clinic/patientSchema';
import { age, calendarDate, dateInZone, formatTime } from '../src/features/clinic/time';
import { queueEventsUrl } from '../src/features/clinic/useQueueEvents';

describe('clinic time', () => {
  it('formats times in the clinic time zone, not the browser zone', () => {
    const iso = '2030-01-08T03:30:00Z';
    expect(formatTime(iso, 'Asia/Kolkata')).toMatch(/09:00|9:00/);
    expect(formatTime(iso, 'UTC')).toMatch(/03:30|3:30/);
  });

  it('finds the calendar date in a zone', () => {
    const lateEvening = new Date('2030-01-07T20:00:00Z');
    expect(dateInZone(lateEvening, 'UTC')).toBe('2030-01-07');
    expect(dateInZone(lateEvening, 'Asia/Tokyo')).toBe('2030-01-08');
  });

  it('turns a picked calendar date into YYYY-MM-DD without shifting days', () => {
    expect(calendarDate(new Date(2030, 0, 5))).toBe('2030-01-05');
  });

  it('computes age with birthdays', () => {
    const today = new Date(2030, 5, 15);
    expect(age('1990-06-15', today)).toBe(40);
    expect(age('1990-06-16', today)).toBe(39);
    expect(age(null, today)).toBeNull();
  });
});

describe('patient form validation', () => {
  const valid = {
    given_name: ' Aisha ',
    family_name: 'Rahman',
    date_of_birth: null,
    sex_at_birth: null,
    email: '',
    phone: '',
    city: '',
    postal_code: '',
    emergency_contact_name: '',
    emergency_contact_phone: '',
  };

  it('trims names and turns empty optional fields into null', () => {
    const parsed = patientSchema.parse(valid);
    expect(parsed.given_name).toBe('Aisha');
    expect(parsed.email).toBeNull();
    expect(parsed.phone).toBeNull();
  });

  it('rejects blank names, bad emails and future birth dates', () => {
    expect(patientSchema.safeParse({ ...valid, given_name: '  ' }).success).toBe(false);
    expect(patientSchema.safeParse({ ...valid, email: 'nope' }).success).toBe(false);
    const future = new Date();
    future.setFullYear(future.getFullYear() + 1);
    expect(patientSchema.safeParse({ ...valid, date_of_birth: future }).success).toBe(false);
  });
});

describe('queue events URL', () => {
  it('uses ws/wss matching the API scheme', () => {
    expect(queueEventsUrl('http://127.0.0.1:8000/api/v1')).toBe(
      'ws://127.0.0.1:8000/api/v1/queue/events',
    );
    expect(queueEventsUrl('https://api.example.org/api/v1/')).toBe(
      'wss://api.example.org/api/v1/queue/events',
    );
  });
});

describe('clinic navigation', () => {
  const paths = (roles: Parameters<typeof visibleNavigation>[1]) =>
    visibleNavigation(true, roles).flatMap((s) => s.items.map((i) => i.path));

  it('gives patients their own care pages but not the clinic', () => {
    expect(paths(['patient'])).toEqual(expect.arrayContaining(['/my/appointments', '/my/profile']));
    expect(paths(['patient'])).not.toContain('/clinic/patients');
  });

  it('gives staff the queue and patient list', () => {
    for (const role of ['doctor', 'nurse', 'receptionist', 'clinic_admin'] as const) {
      expect(paths([role])).toEqual(expect.arrayContaining(['/clinic/queue', '/clinic/patients']));
      expect(paths([role])).not.toContain('/my/appointments');
    }
  });

  it('hides clinic pages from public health analysts', () => {
    expect(paths(['public_health_analyst'])).not.toContain('/clinic/patients');
  });
});
