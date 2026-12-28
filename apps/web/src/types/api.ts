export interface Page<T> {
  total: number;
  limit: number;
  offset: number;
  items: T[];
}
export interface Symptom {
  id: string;
  code: string;
  name: string;
  normalized_name: string;
  description: string | null;
  aliases: string[];
  is_active: boolean;
}
export interface Condition {
  id: string;
  code: string;
  name: string;
  description: string | null;
  clinical_summary: string | null;
  review_status: string;
  is_active: boolean;
}
export interface OrderedItem {
  position: number;
  text: string;
}
export interface ConditionDetail extends Condition {
  symptoms: Symptom[];
  precautions: OrderedItem[];
  medications: { name: string; note: string | null }[];
  diets: OrderedItem[];
  workouts: OrderedItem[];
  aliases: string[];
  provenance: Record<string, string | null>;
}
export interface Platform {
  application_name: string;
  api_version: string;
  environment: string;
  enabled_modules: string[];
  model: Record<string, string | null>;
  dataset: Record<string, string | null>;
  disclaimer: { version: string; summary: string };
  statistics: { symptoms: number; conditions: number; medications: number };
  clinic_timezone: string;
}
export interface Health {
  status: string;
  service: string;
  database: string;
  version: string;
}

export type Me = {
  user_id: string;
  subject: string;
  username: string | null;
  email: string | null;
  given_name: string | null;
  family_name: string | null;
  roles: string[];
};

export type AuditEvent = {
  id: string;
  created_at: string;
  event_type: string;
  action: string;
  actor_user_id: string | null;
  actor_email: string | null;
  request_id: string | null;
  ip_address: string | null;
  status_code: number | null;
};

export type AuditEventPage = { total: number; limit: number; offset: number; items: AuditEvent[] };
