import { api } from '../../services/api';
import type { CountSeries, CountsQuery, Definitions, Dimension, SignalPage } from './types';

const data = <T>(promise: Promise<{ data: T }>) => promise.then((r) => r.data);

/** The definitions behind every number. Read these before reading a series. */
export const getDefinitions = () => data(api.get<Definitions>('/surveillance/definitions'));

/** One syndrome over time, suppressed. There is no parameter that returns the true counts. */
export const getCounts = (query: CountsQuery) =>
  data(api.get<CountSeries>('/surveillance/counts', { params: query }));

/** Alarms the detectors recorded. What the methods said, not what happened. */
export const getSignals = (params: {
  starting: string;
  ending: string;
  syndrome?: string;
  stream?: string;
  detector?: string;
}) => data(api.get<SignalPage>('/surveillance/signals', { params }));

export const DIMENSION_LABEL: Record<Dimension, string> = {
  district: 'District',
  age_band: 'Age band',
  sex: 'Sex',
  urgency: 'Triage level',
};

export const DETECTOR_LABEL: Record<string, string> = {
  c1: 'C1 (7 days)',
  c2: 'C2 (7 days, 2 behind)',
  c3: 'C3 (3 days of C2)',
  cusum: 'CUSUM',
  day_of_week: 'Same weekday',
};

export const STREAM_LABEL: Record<string, string> = {
  all: 'Interviews and visits',
  triage: 'Interviews only (early)',
  encounter: 'Coded visits only (confirmed)',
};
