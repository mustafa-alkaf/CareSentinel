import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Card } from 'primereact/card';
import { Dropdown } from 'primereact/dropdown';
import { Message } from 'primereact/message';
import { Panel } from 'primereact/panel';
import { ProgressSpinner } from 'primereact/progressspinner';
import { SelectButton } from 'primereact/selectbutton';
import { DIMENSION_LABEL, STREAM_LABEL, getCounts, getDefinitions, getSignals } from '../api';
import { CountsChart, type ChartPoint } from '../components/CountsChart';
import { CountsTable } from '../components/CountsTable';
import { ForecastPanel } from '../components/ForecastPanel';
import { SignalsTable } from '../components/SignalsTable';
import type { Dimension, Interval, Stream } from '../types';

const ALL_PRESENTATIONS = 'all_presentations';

const WINDOWS = [
  { label: '30 days', value: 30 },
  { label: '90 days', value: 90 },
  { label: '26 weeks', value: 182 },
];

const INTERVALS: { label: string; value: Interval }[] = [
  { label: 'By day', value: 'day' },
  { label: 'By week', value: 'week' },
];

const STREAMS: { label: string; value: Stream }[] = (['all', 'triage', 'encounter'] as const).map(
  (value) => ({ label: STREAM_LABEL[value], value }),
);

const DIMENSIONS: { label: string; value: Dimension | 'none' }[] = [
  { label: 'No breakdown', value: 'none' },
  ...(['district', 'age_band', 'sex', 'urgency'] as const).map((value) => ({
    label: DIMENSION_LABEL[value],
    value,
  })),
];

function isoDay(offset: number): string {
  const day = new Date();
  day.setDate(day.getDate() - offset);
  return day.toISOString().slice(0, 10);
}

export default function SurveillancePage() {
  const [syndrome, setSyndrome] = useState(ALL_PRESENTATIONS);
  const [days, setDays] = useState(90);
  const [interval, setInterval] = useState<Interval>('day');
  const [stream, setStream] = useState<Stream>('all');
  const [dimension, setDimension] = useState<Dimension | 'none'>('none');

  const starting = useMemo(() => isoDay(days - 1), [days]);
  const ending = useMemo(() => isoDay(0), []);

  const definitions = useQuery({
    queryKey: ['surveillance', 'definitions'],
    queryFn: getDefinitions,
  });

  // A triage has no district: nobody has been identified when it is recorded. Offering the choice
  // and then refusing it would teach the wrong thing about what the early signal is.
  const districtImpossible = stream === 'triage';
  const asked: Dimension | undefined =
    dimension === 'none' || (dimension === 'district' && districtImpossible)
      ? undefined
      : dimension;

  const counts = useQuery({
    queryKey: ['surveillance', 'counts', syndrome, starting, ending, stream, interval, asked],
    queryFn: () =>
      getCounts({
        syndrome,
        starting,
        ending,
        interval,
        ...(stream === 'all' ? {} : { source: stream }),
        ...(asked ? { dimension: asked } : {}),
      }),
  });

  const signals = useQuery({
    queryKey: ['surveillance', 'signals', syndrome, starting, ending, stream],
    queryFn: () =>
      getSignals({
        starting,
        ending,
        syndrome,
        ...(stream === 'all' ? {} : { stream }),
      }),
  });

  const alarmDays = useMemo(
    () => new Set((signals.data?.items ?? []).map((signal) => signal.occurred_on)),
    [signals.data],
  );

  const charted: ChartPoint[] = useMemo(
    () =>
      (counts.data?.points ?? []).map((point) => ({
        ...point,
        alarm: interval === 'day' ? alarmDays.has(point.starting) : false,
      })),
    [counts.data, alarmDays, interval],
  );

  const counted = charted.reduce((total, point) => total + (point.total.value ?? 0), 0);

  return (
    <>
      <h1>Surveillance</h1>
      <p className="muted">
        How many people arrived looking broadly like this, and whether that is more than it should
        be. Nothing here identifies anybody: a presentation is counted as a date, an age band and a
        district, and the record it came from is not linked to the count.
      </p>

      <div className="filters" role="group" aria-label="What to show">
        <Dropdown
          value={syndrome}
          onChange={(event) => setSyndrome(event.value)}
          options={[
            { label: 'All presentations', value: ALL_PRESENTATIONS },
            ...(definitions.data?.syndromes ?? []).map((item) => ({
              label: item.label,
              value: item.key,
            })),
          ]}
          aria-label="Syndrome"
          className="filters__wide"
        />
        <Dropdown
          value={stream}
          onChange={(event) => setStream(event.value)}
          options={STREAMS}
          aria-label="Which stream"
          className="filters__wide"
        />
        <Dropdown
          value={dimension}
          onChange={(event) => setDimension(event.value)}
          options={DIMENSIONS}
          aria-label="Breakdown"
        />
        <SelectButton
          value={interval}
          onChange={(event) => event.value && setInterval(event.value)}
          options={INTERVALS}
          aria-label="Bucket size"
        />
        <SelectButton
          value={days}
          onChange={(event) => event.value && setDays(event.value)}
          options={WINDOWS}
          aria-label="How far back"
        />
      </div>

      {districtImpossible && dimension === 'district' && (
        <Message
          severity="warn"
          text="A triage has no district — nobody has been identified when it is recorded. The early signal is a time series and never a map."
        />
      )}

      <div className="stat-row">
        <Card title="Counted" className="stat">
          <p className="stat__figure">{counted}</p>
          <p className="muted">presentations published over {days} days</p>
        </Card>
        <Card title="Withheld" className="stat">
          <p className="stat__figure">{counts.data?.withheld ?? 0}</p>
          <p className="muted">
            counts below the publishable minimum of {counts.data?.minimum_count ?? '—'}
          </p>
        </Card>
        <Card title="Alarms" className="stat">
          <p className="stat__figure">{signals.data?.items.length ?? 0}</p>
          <p className="muted">recorded by the detectors, across all five methods</p>
        </Card>
      </div>

      <Card title="Presentations over time" className="mt-3">
        {counts.isPending && <ProgressSpinner aria-label="Loading the series" />}
        {counts.isError && <Message severity="error" text="The series could not be loaded." />}
        {counts.data && (
          <>
            {interval === 'week' && (
              <p className="muted">
                Weeks are counted from the first day shown, not from Monday. A week hides far less
                of itself than its days do.
              </p>
            )}
            <CountsChart points={charted} interval={interval} syndrome={syndrome} />
            <Panel header="Every number, including the withheld ones" toggleable collapsed>
              <CountsTable series={counts.data} />
            </Panel>
            <p className="muted">
              Counted under definitions {counts.data.definitions_version}. A series counted under
              two versions of a definition is two series.
            </p>
          </>
        )}
      </Card>

      <Card title="The next week, if nothing changes" className="mt-3">
        <ForecastPanel syndrome={syndrome} {...(stream === 'all' ? {} : { source: stream })} />
      </Card>

      <Card title="What the detectors said" className="mt-3">
        {signals.isPending && <ProgressSpinner aria-label="Loading the signals" />}
        {signals.isError && <Message severity="error" text="The signals could not be loaded." />}
        {signals.data && <SignalsTable page={signals.data} />}
      </Card>

      {definitions.data && (
        <Card title="What these counts mean" className="mt-3">
          <Message severity="info" text={definitions.data.notice} />
          <Panel
            header={`Syndrome definitions ${definitions.data.version}`}
            toggleable
            collapsed
            className="mt-3"
          >
            <ul className="definitions">
              {definitions.data.syndromes.map((item) => (
                <li key={item.key}>
                  <strong>{item.label}</strong>
                  <p>{item.definition}</p>
                  <p className="muted">
                    From an interview:{' '}
                    {item.symptoms.map((clause) => clause.join(' or ')).join(', and ')}
                  </p>
                  <p className="muted">From a coded visit: {item.icd10.join(', ')}</p>
                </li>
              ))}
            </ul>
            <p className="muted">
              Age bands: {definitions.data.age_bands.join(', ')}. A district is the first characters
              of a postcode and never an address.
            </p>
          </Panel>
        </Card>
      )}
    </>
  );
}
