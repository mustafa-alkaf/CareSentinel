import axios from 'axios';
import { getAccessToken } from '../auth/config';

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000/api/v1',
  timeout: 8000,
});

api.interceptors.request.use((config) => {
  const token = getAccessToken();
  if (token) config.headers.set('Authorization', `Bearer ${token}`);
  return config;
});

type ValidationIssue = { loc?: (string | number)[]; msg?: string };

/** The first validation problem from a 422 response, in plain words. */
function validationMessage(detail: unknown): string | null {
  if (!Array.isArray(detail) || detail.length === 0) return null;
  const issue = detail[0] as ValidationIssue;
  if (!issue.msg) return null;
  const message = issue.msg.replace(/^Value error, /, '');
  const field = issue.loc?.filter((part) => part !== 'body').at(-1);
  // Model-level checks have no field; field-level ones read better with the field name.
  return typeof field === 'string' && !issue.msg.startsWith('Value error')
    ? `${field.replaceAll('_', ' ')}: ${message}`
    : message;
}

export function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const status = error.response?.status;
    const detail = error.response?.data?.detail;
    if (status === 401) return 'Your session has expired. Please sign in again.';
    if (status === 403)
      return typeof detail === 'string' ? detail : 'You do not have permission for this action.';
    if (status === 404) return 'The requested item was not found.';
    if (status === 422) return validationMessage(detail) ?? 'Please check the values you entered.';
    return typeof detail === 'string' ? detail : 'The service is temporarily unavailable.';
  }
  return error instanceof Error ? error.message : 'An unexpected error occurred.';
}

/** True when a 403 response says the user may request emergency ("break the glass") access. */
export function emergencyAccessAvailable(error: unknown): boolean {
  return (
    axios.isAxiosError(error) &&
    error.response?.status === 403 &&
    error.response.headers['x-emergency-access'] === 'available'
  );
}
