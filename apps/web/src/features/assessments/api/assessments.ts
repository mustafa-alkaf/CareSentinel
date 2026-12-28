import { api } from '../../../services/api';
import type { AssessmentResult } from '../types';
export const predictAssessment = (symptoms: string[], session_identifier: string) =>
  api
    .post<AssessmentResult>('/assessments/predict', {
      symptoms,
      session_identifier,
      source: 'web',
      disclaimer_acknowledged: true,
    })
    .then((r) => r.data);
export const getAssessmentResult = (id: string) =>
  api.get<AssessmentResult>(`/assessments/${id}/result`).then((r) => r.data);
