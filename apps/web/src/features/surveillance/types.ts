/** Mirrors of the surveillance contracts. Every count here has already been suppressed. */

export type Stream = 'all' | 'triage' | 'encounter';
export type Interval = 'day' | 'week';
export type Dimension = 'district' | 'age_band' | 'sex' | 'urgency';

/** A count, or the reason there is not one. `value: null` is never the same as `0`. */
export interface PublishedCount {
  value: number | null;
  withheld: string | null;
}

export interface CountPoint {
  starting: string;
  total: PublishedCount;
  by_group: Record<string, PublishedCount>;
}

export interface CountSeries {
  syndrome: string;
  source: 'triage' | 'encounter' | null;
  interval: Interval;
  dimension: Dimension | null;
  starting: string;
  ending: string;
  minimum_count: number;
  withheld: number;
  definitions_version: string;
  points: CountPoint[];
}

export interface Signal {
  occurred_on: string;
  detected_at: string;
  syndrome: string;
  stream: string;
  detector: string;
  observed: number;
  expected: number;
  threshold: number;
  statistic: number;
  parameters: string;
  definitions_version: string;
}

export interface SignalPage {
  starting: string;
  ending: string;
  notice: string;
  items: Signal[];
}

export interface SyndromeDefinition {
  key: string;
  label: string;
  definition: string;
  symptoms: string[][];
  icd10: string[];
}

export interface Definitions {
  version: string;
  notice: string;
  age_bands: string[];
  minimum_count: number;
  syndromes: SyndromeDefinition[];
}

export interface CountsQuery {
  syndrome: string;
  starting: string;
  ending: string;
  source?: 'triage' | 'encounter';
  interval: Interval;
  dimension?: Dimension;
}

export interface ForecastDay {
  on: string;
  expected: number | null;
  lower: number | null;
  upper: number | null;
  withheld: string | null;
}

export interface ForecastAccuracy {
  origins: number;
  mean_absolute_error: number;
  root_mean_square_error: number;
  coverage: number;
  claimed_coverage: number;
}

export interface Forecast {
  syndrome: string;
  source: 'triage' | 'encounter' | null;
  method: string;
  interval: number;
  horizon: number;
  history: number;
  notice: string;
  accuracy: ForecastAccuracy | null;
  days: ForecastDay[];
}
