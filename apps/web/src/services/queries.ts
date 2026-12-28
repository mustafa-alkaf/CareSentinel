import { api } from './api';
import type {
  AuditEventPage,
  Condition,
  ConditionDetail,
  Health,
  Me,
  Page,
  Platform,
  Symptom,
} from '../types/api';
export const getPlatform = () => api.get<Platform>('/platform').then((r) => r.data);
export const getHealth = () => api.get<Health>('/health').then((r) => r.data);
export const getSymptoms = (search: string, offset: number) =>
  api
    .get<Page<Symptom>>('/symptoms', { params: { search, offset, limit: 10 } })
    .then((r) => r.data);
export const getConditions = (search: string, offset: number) =>
  api
    .get<Page<Condition>>('/conditions', { params: { search, offset, limit: 10 } })
    .then((r) => r.data);
export const getCondition = (id: string) =>
  api.get<ConditionDetail>(`/conditions/${id}`).then((r) => r.data);
export const getMe = () => api.get<Me>('/me').then((r) => r.data);
export const getAuditEvents = (offset: number, limit: number) =>
  api.get<AuditEventPage>('/audit-events', { params: { offset, limit } }).then((r) => r.data);
