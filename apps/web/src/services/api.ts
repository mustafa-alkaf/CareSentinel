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

export function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    if (error.response?.status === 401) return 'Your session has expired. Please sign in again.';
    if (error.response?.status === 403) return 'You do not have permission for this action.';
    if (error.response?.status === 404) return 'The requested item was not found.';
    return typeof error.response?.data?.detail === 'string'
      ? error.response.data.detail
      : 'The service is temporarily unavailable.';
  }
  return error instanceof Error ? error.message : 'An unexpected error occurred.';
}
