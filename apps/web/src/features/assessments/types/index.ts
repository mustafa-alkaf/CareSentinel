import type { ConditionDetail } from '../../../types/api';
export interface AssessmentResult {
  assessment_id: string;
  request_id: string;
  result_status: string;
  predicted_condition: string | null;
  raw_model_label: string | null;
  canonical_condition: string | null;
  canonical_condition_id: string | null;
  resolved_alias: string | null;
  recognized_symptoms: string[];
  unknown_symptoms: string[];
  duplicate_symptoms: string[];
  suggestions: Record<string, string>;
  safety_messages: string[];
  model: Record<string, string>;
  dataset: Record<string, string>;
  input_feature_count: number;
  condition_details: ConditionDetail | null;
  generated_at: string;
}
