/**
 * The words for the assistant's own reasons.
 *
 * Every refusal the API can return is named here. A reason the UI cannot put into words would
 * reach the screen as a bare enum value or, worse, as silence — and the whole point of returning
 * the reason is that the person can see why there is no sentence.
 */
import type { StopReason } from './types';

export const STOP_REASON_LABEL: Record<StopReason, string> = {
  emergency: 'Stopped: this needs help now, so no further questions were asked.',
  nothing_left_to_ask: 'Every question the rules had has been answered.',
  question_limit: 'That is as many questions as this interview asks.',
};

/** Why the decision is in the rules' reviewed wording rather than a model's sentence. */
export const WITHHELD_LABEL: Record<string, string> = {
  no_evidence: 'No reference passage supported the decision, so nothing was written about it.',
  model_failed: 'The local model did not answer, so the reviewed wording is shown instead.',
  unsupported: 'The model’s wording was not supported by the passages it was given.',
  disagreed_with_the_decision: 'The model described a different urgency than the rules decided.',
  reassured: 'The model’s wording was reassuring about an urgent decision.',
  named_a_dose: 'The model named a dose, which an explanation of urgency must not do.',
};

/** Why the pre-visit summary has no note. */
export const UNUSABLE_LABEL: Record<string, string> = {
  nothing_recorded: 'There is nothing in this record to summarise yet.',
  model_failed: 'The local model did not answer.',
  unsupported: 'The draft was not supported by the records it was shown.',
  invented_a_number: 'The draft contained a number that is in no record it cited.',
};

/** Why the copilot did not answer. */
export const UNANSWERED_LABEL: Record<string, string> = {
  no_sources: 'Nothing in this record or the reference data matched the question.',
  not_in_sources: 'The sources shown do not answer this question.',
  unsupported: 'The answer was not supported by the sources it cited.',
  invented_a_number: 'The answer contained a number that is in none of its sources.',
  model_failed: 'The local model did not answer.',
};

/** Why the scribe produced no draft. */
export const SCRIBE_WITHHELD_LABEL: Record<string, string> = {
  nothing_to_organise: 'There were no notes to organise.',
  model_failed: 'The local model did not answer, so your notes are returned unchanged.',
  invented_a_number: 'The draft contained a number that is in neither the notes nor the record.',
  nothing_written: 'The model returned an empty draft.',
};

/** A reason in plain words, falling back to the raw value so nothing is ever shown as silence. */
export function reasonText(labels: Record<string, string>, reason: string): string {
  return labels[reason] ?? reason.replaceAll('_', ' ');
}

/**
 * "llama3.1:8b via ollama, 812 ms" — who wrote this and how long it took.
 *
 * Two cases are not a model and must not read like one: `stub` means none is installed, and an
 * empty backend means none was asked, which is what the API returns when a check refused the
 * text before any model saw it.
 */
export function provenance(source: {
  backend: string;
  model: string;
  duration_ms: number;
}): string {
  if (!source.backend) return 'no model was asked';
  const who =
    source.backend === 'stub' ? 'no model installed' : `${source.model} via ${source.backend}`;
  return `${who}, ${Math.round(source.duration_ms)} ms`;
}

/** The sentence shown when no language model is installed and the text is a stand-in. */
export const NO_MODEL_NOTICE =
  'No local language model is installed, so nothing here was written by one. Install Ollama and pull a model to see the assistant write.';
