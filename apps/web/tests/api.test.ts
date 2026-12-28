import { AxiosError, AxiosHeaders } from 'axios';
import { describe, expect, it } from 'vitest';
import { emergencyAccessAvailable, errorMessage } from '../src/services/api';

function httpError(status: number, data: unknown, headers: Record<string, string> = {}) {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError('failed', String(status), config, null, {
    status,
    statusText: '',
    data,
    headers,
    config,
  });
}

describe('error normalization', () => {
  it('handles unknown errors safely', () =>
    expect(errorMessage('bad')).toBe('An unexpected error occurred.'));

  it('shows the server message for conflicts and permission errors', () => {
    expect(errorMessage(httpError(409, { detail: 'Sign your draft first' }))).toBe(
      'Sign your draft first',
    );
    expect(errorMessage(httpError(403, { detail: 'Only doctors can do this' }))).toBe(
      'Only doctors can do this',
    );
    expect(errorMessage(httpError(403, {}))).toBe('You do not have permission for this action.');
  });

  it('turns validation errors into plain sentences', () => {
    const modelCheck = {
      detail: [{ loc: ['body'], msg: 'Value error, Record at least one observation' }],
    };
    expect(errorMessage(httpError(422, modelCheck))).toBe('Record at least one observation');
    const fieldCheck = {
      detail: [{ loc: ['body', 'spo2'], msg: 'Input should be less than or equal to 100' }],
    };
    expect(errorMessage(httpError(422, fieldCheck))).toBe(
      'spo2: Input should be less than or equal to 100',
    );
    expect(errorMessage(httpError(422, { detail: [] }))).toBe(
      'Please check the values you entered.',
    );
  });

  it('detects when emergency access can be requested', () => {
    expect(
      emergencyAccessAvailable(httpError(403, {}, { 'x-emergency-access': 'available' })),
    ).toBe(true);
    expect(emergencyAccessAvailable(httpError(403, {}))).toBe(false);
    expect(emergencyAccessAvailable(new Error('x'))).toBe(false);
  });
});
