/**
 * The AI assistant's contracts, as the API returns them.
 *
 * Every one of these carries its own provenance — which backend wrote it, what it cites, whether
 * it was withheld and why — because a screen that shows the sentence without the provenance is
 * showing a clinical assertion from an unnamed source. The types keep those fields required so a
 * component cannot quietly leave them out.
 */
import type { ClinicalSummary, RedFlags, UrgencyLevel } from '../record/types';

export type Audience = 'patient' | 'clinician';
export type Answer = 'yes' | 'no' | 'unsure';

/** symptom and fact are answered; observation is measured. */
export type QuestionKind = 'symptom' | 'fact' | 'observation';

export type InterviewQuestion = {
  key: string;
  text: string;
  level: UrgencyLevel;
  /** The rules waiting on this answer. */
  rule_ids: string[];
  kind: QuestionKind;
};

export type Reply = { key: string; answer?: Answer; value?: number };

/** What a turn read out of the opening complaint, and what it threw away. */
export type Extraction = {
  present: string[];
  denied: string[];
  unrecognised: string[];
  contradictory: string[];
  backend: string;
  model: string;
};

export type InterviewRequest = {
  complaint: string;
  age_years: number | null;
  audience: Audience;
  /** Sent back on every turn after the first so the complaint is read once, not once per turn. */
  extraction?: { present: string[]; denied: string[] };
  replies: Reply[];
};

export type StopReason = 'emergency' | 'nothing_left_to_ask' | 'question_limit';

export type InterviewTurn = {
  question: InterviewQuestion | null;
  preamble: string;
  finished: boolean;
  stop_reason: StopReason | null;
  history_is_complete: boolean;
  red_flags: RedFlags;
  extraction: Extraction;
  cannot_ask: InterviewQuestion[];
  questions_asked: number;
  questions_remaining: number;
  notice: string;
};

export type Vocabulary = { ruleset_version: string; symptoms: Record<string, string> };

export type Passage = {
  reference: string;
  kind: string;
  title: string;
  body: string;
  citation: string;
  path: string;
  source_version: string;
  origin: string;
  tags: string[];
};

export type Retrieved = {
  passage: Passage;
  score: number;
  cosine: number;
  bm25: number;
  vector_rank: number | null;
  lexical_rank: number | null;
  matched_terms: string[];
};

export type Explanation = {
  text: string;
  written_by_model: boolean;
  /** Why a model's wording was not used, e.g. disagreed_with_the_decision. Null when it was. */
  withheld: string | null;
  citations: Passage[];
  unsupported_numbers: string[];
  support: number;
  needs_review: boolean;
  warnings: string[];
  corpus_version: string;
  backend: string;
  model: string;
  duration_ms: number;
};

export type Candidate = {
  label: string;
  probability: number;
  rank: number;
  urgency: UrgencyLevel | null;
};

export type TriageRequest = InterviewRequest & {
  session_identifier: string | null;
  source: string;
  disclaimer_acknowledged: boolean;
  history_is_complete?: boolean | null;
};

export type Triage = {
  assessment_id: string | null;
  level: UrgencyLevel;
  /** red_flag, model, abstention, safety_net or default. */
  decided_by: string;
  summary: string;
  explanation: Explanation;
  red_flags: RedFlags | null;
  differential: Candidate[];
  abstained: boolean;
  safety_netted: boolean;
  extraction: Extraction;
  unmapped_symptoms: string[];
  unanswered: string[];
  history_is_complete: boolean;
  ruleset_version: string;
  notice: string;
};

/** One row of the record, as a summary or an answer cites it. */
export type Fact = {
  reference: string;
  kind: string;
  title: string;
  body: string;
  record_id: string | null;
};

export type PreVisit = {
  patient_id: string;
  /** The summary itself: the record grouped for the next consultation. Always present. */
  record: ClinicalSummary;
  red_flags: RedFlags | null;
  note: string;
  written_by_model: boolean;
  /** nothing_recorded, model_failed, unsupported or invented_a_number. Null when a note is shown. */
  unusable: string | null;
  citations: Fact[];
  shown: Fact[];
  invented_numbers: string[];
  support: number;
  needs_review: boolean;
  warnings: string[];
  backend: string;
  model: string;
  duration_ms: number;
};

export type CopilotAnswer = {
  question: string;
  answer: string;
  answered: boolean;
  /** no_sources, not_in_sources, unsupported, invented_a_number or model_failed. */
  unanswered: string | null;
  record: Fact[];
  reference: Retrieved[];
  shown: string[];
  unsupported_numbers: string[];
  support: number;
  needs_review: boolean;
  warnings: string[];
  backend: string;
  model: string;
  duration_ms: number;
};

export type SuggestedCode = { code: string; description: string; billable: boolean; rank: number };

export type DraftNote = {
  subjective: string;
  objective: string;
  assessment: string;
  plan: string;
  codes: SuggestedCode[];
  rejected_codes: string[];
  written_by_model: boolean;
  /** nothing_to_organise, model_failed, invented_a_number or nothing_written. */
  withheld: string | null;
  invented_numbers: string[];
  notes: string;
  observations: string;
  warnings: string[];
  backend: string;
  model: string;
  duration_ms: number;
};
