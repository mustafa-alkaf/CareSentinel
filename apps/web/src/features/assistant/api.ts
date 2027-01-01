import { api } from '../../services/api';
import type {
  CopilotAnswer,
  DraftNote,
  InterviewRequest,
  InterviewTurn,
  PreVisit,
  Triage,
  TriageRequest,
  Vocabulary,
} from './types';

const data = <T>(promise: Promise<{ data: T }>) => promise.then((r) => r.data);

/** Every symptom the interview can record. A name outside this list is never recorded. */
export const getVocabulary = () => data(api.get<Vocabulary>('/assistant/interview/vocabulary'));

/**
 * Work out what to ask next from the whole transcript.
 *
 * There is no interview on the server: each call sends everything said so far and the reply
 * carries back everything the next call needs, so a half-finished interview is never left
 * anywhere with somebody's symptoms in it.
 */
export const takeTurn = (request: InterviewRequest) =>
  data(api.post<InterviewTurn>('/assistant/interview', request));

/** Turn a finished interview into a decision. The decision is recorded; the words are not. */
export const decide = (request: TriageRequest) =>
  data(api.post<Triage>('/assistant/interview/decide', request));

/** The record grouped for a doctor about to see this patient, with a note about it. */
export const getPreVisit = (patientId: string) =>
  data(api.get<PreVisit>(`/patients/${patientId}/pre-visit`));

/** Ask about one patient, answered from their record and the reference corpus at once. */
export const askAboutPatient = (patientId: string, question: string) =>
  data(api.post<CopilotAnswer>(`/patients/${patientId}/copilot`, { question }));

/** Organise rough consultation notes into a SOAP draft. Nothing is saved by this call. */
export const draftNote = (encounterId: string, notes: string) =>
  data(api.post<DraftNote>(`/encounters/${encounterId}/scribe`, { notes }));
