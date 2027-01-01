import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('../src/features/surveillance/api', async () => {
  const actual = await vi.importActual<typeof import('../src/features/surveillance/api')>(
    '../src/features/surveillance/api',
  );
  return {
    ...actual,
    getCounts: vi.fn(),
    getDefinitions: vi.fn(),
    getSignals: vi.fn(),
    getForecast: vi.fn(),
  };
});

import {
  getCounts,
  getDefinitions,
  getForecast,
  getSignals,
} from '../src/features/surveillance/api';
import { CountsChart, type ChartPoint } from '../src/features/surveillance/components/CountsChart';
import { CountsTable } from '../src/features/surveillance/components/CountsTable';
import { ForecastPanel } from '../src/features/surveillance/components/ForecastPanel';
import { SignalsTable } from '../src/features/surveillance/components/SignalsTable';
import SurveillancePage from '../src/features/surveillance/pages/SurveillancePage';
import type {
  CountSeries,
  Definitions,
  Forecast,
  SignalPage,
} from '../src/features/surveillance/types';

const WITHHELD = 'fewer than the minimum publishable count';

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function point(starting: string, value: number | null, alarm = false): ChartPoint {
  return {
    starting,
    total: { value, withheld: value === null ? WITHHELD : null },
    by_group: {},
    alarm,
  };
}

const series: CountSeries = {
  syndrome: 'all_presentations',
  source: null,
  interval: 'day',
  dimension: 'district',
  starting: '2027-01-01',
  ending: '2027-01-03',
  minimum_count: 5,
  withheld: 2,
  definitions_version: '2027.01',
  points: [
    {
      starting: '2027-01-01',
      total: { value: 12, withheld: null },
      by_group: { NE2: { value: 7, withheld: null }, SW1: { value: 5, withheld: null } },
    },
    {
      starting: '2027-01-02',
      total: { value: 9, withheld: null },
      by_group: {
        NE2: { value: null, withheld: WITHHELD },
        SW1: {
          value: null,
          withheld: 'withheld so that another withheld count cannot be worked out',
        },
      },
    },
    {
      starting: '2027-01-03',
      total: { value: 0, withheld: null },
      by_group: { NE2: { value: 0, withheld: null }, SW1: { value: 0, withheld: null } },
    },
  ],
};

const signals: SignalPage = {
  starting: '2027-01-01',
  ending: '2027-01-31',
  notice: 'A signal is a count above a baseline, not an outbreak and not a diagnosis.',
  items: [
    {
      occurred_on: '2027-01-15',
      detected_at: '2027-01-16T03:00:00+00:00',
      syndrome: 'influenza_like_illness',
      stream: 'triage',
      detector: 'c2',
      observed: 40,
      expected: 4.2,
      threshold: 7.3,
      statistic: 35.8,
      parameters: 'baseline=7,lag=2,deviations=3.0',
      definitions_version: '2027.01',
    },
  ],
};

const definitions: Definitions = {
  version: '2027.01',
  notice: 'Syndrome groups simplified from public case definitions, for teaching only.',
  age_bands: ['0-4', '5-14', '65+'],
  minimum_count: 5,
  syndromes: [
    {
      key: 'influenza_like_illness',
      label: 'Influenza-like illness',
      definition: 'Fever with a cough or a sore throat.',
      symptoms: [['high_fever', 'chills'], ['cough']],
      icd10: ['J09', 'J10'],
    },
  ],
};

describe('the series chart', () => {
  it('draws a withheld day differently from a day with nobody on it', () => {
    render(
      <CountsChart
        points={[point('2027-01-01', 0), point('2027-01-02', null)]}
        interval="day"
        syndrome="all_presentations"
      />,
    );

    expect(screen.getByRole('button', { name: /: 0$/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: new RegExp(`: ${WITHHELD}$`) })).toBeInTheDocument();
  });

  it('says in the key that a withheld count is not the same as none', () => {
    render(<CountsChart points={[point('2027-01-01', 3)]} interval="day" syndrome="x" />);

    expect(screen.getByText(/not the same as none/)).toBeInTheDocument();
  });

  it('names an alarm in the accessible label, not only in the colour', () => {
    render(<CountsChart points={[point('2027-01-01', 40, true)]} interval="day" syndrome="x" />);

    expect(screen.getByRole('button', { name: /a detector alarmed/ })).toBeInTheDocument();
  });

  it('labels the highest bar and leaves the rest to the axis and the table', () => {
    render(
      <CountsChart
        points={[point('2027-01-01', 4), point('2027-01-02', 31)]}
        interval="day"
        syndrome="x"
      />,
    );

    expect(screen.getByText('31')).toBeInTheDocument();
    expect(screen.queryByText('4')).toBeNull();
  });

  it('reads a day out when one is hovered', async () => {
    const user = userEvent.setup();
    render(<CountsChart points={[point('2027-01-04', 1)]} interval="day" syndrome="x" />);

    await user.hover(screen.getByRole('button', { name: /: 1$/ }));

    expect(screen.getByText(/1 presentation$/)).toBeInTheDocument();
  });

  it('says how many weeks and how many were withheld, for a screen reader', () => {
    render(
      <CountsChart
        points={[point('2027-01-04', 12), point('2027-01-11', null)]}
        interval="week"
        syndrome="influenza_like_illness"
      />,
    );

    expect(
      screen.getByRole('group', { name: /2 weeks, 1 counts withheld, 0 with an alarm/ }),
    ).toBeInTheDocument();
  });
});

describe('the table view', () => {
  it('shows a withheld cell as withheld and never as a zero', () => {
    render(<CountsTable series={series} />);

    expect(screen.getAllByText('withheld')).toHaveLength(2);
    expect(screen.getByText('12')).toBeInTheDocument();
  });

  it('has a column for each group and one for the total', () => {
    render(<CountsTable series={series} />);

    expect(screen.getByText('NE2')).toBeInTheDocument();
    expect(screen.getByText('SW1')).toBeInTheDocument();
    expect(screen.getByText('All')).toBeInTheDocument();
  });
});

describe('the signals', () => {
  it('attaches the notice that a signal is not an outbreak', () => {
    render(<SignalsTable page={signals} />);

    expect(screen.getByText(/not an outbreak and not a diagnosis/)).toBeInTheDocument();
  });

  it('names the method and how long after the day it was raised', () => {
    render(<SignalsTable page={signals} />);

    expect(screen.getByText('C2 (7 days, 2 behind)')).toBeInTheDocument();
    expect(screen.getByText('1 day later')).toBeInTheDocument();
    expect(screen.getByText('7.3')).toBeInTheDocument();
  });

  it('says plainly when there is nothing, rather than looking broken', () => {
    render(<SignalsTable page={{ ...signals, items: [] }} />);

    expect(screen.getByText(/most ranges, and is the point/)).toBeInTheDocument();
  });
});

const forecast: Forecast = {
  syndrome: 'all_presentations',
  source: null,
  method: 'poisson',
  interval: 0.9,
  horizon: 2,
  history: 150,
  notice: 'A forecast is what an uneventful continuation of this series looks like.',
  accuracy: {
    origins: 16,
    mean_absolute_error: 2.68,
    root_mean_square_error: 3.52,
    coverage: 0.925,
    claimed_coverage: 0.9,
  },
  days: [
    { on: '2027-01-04', expected: 11.8, lower: 6, upper: 18, withheld: null },
    { on: '2027-01-05', expected: null, lower: null, upper: null, withheld: WITHHELD },
  ],
};

describe('the forecast', () => {
  beforeEach(() => {
    vi.mocked(getForecast).mockResolvedValue(forecast);
  });

  it('says how wrong the method has been on days it had not seen', async () => {
    render(<ForecastPanel syndrome="all_presentations" />, { wrapper });

    expect(
      await screen.findByText(/Held back 16 weeks of this series to check/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/and 93% of real counts fell inside the range, against the 90% it claims/),
    ).toBeInTheDocument();
  });

  it('withholds a forecast below the publishable minimum, like a count', async () => {
    render(<ForecastPanel syndrome="all_presentations" />, { wrapper });

    expect(await screen.findByText('11.8')).toBeInTheDocument();
    expect(screen.getByText('withheld')).toBeInTheDocument();
  });

  it('says plainly when a series is too short, rather than guessing', async () => {
    vi.mocked(getForecast).mockRejectedValue(new Error('422'));
    render(<ForecastPanel syndrome="all_presentations" />, { wrapper });

    expect(await screen.findByText(/A guess would be worse than nothing/)).toBeInTheDocument();
  });
});

describe('the surveillance page', () => {
  beforeEach(() => {
    vi.mocked(getCounts).mockResolvedValue(series);
    vi.mocked(getSignals).mockResolvedValue(signals);
    vi.mocked(getDefinitions).mockResolvedValue(definitions);
    vi.mocked(getForecast).mockResolvedValue(forecast);
  });

  it('counts what was published and says how much was withheld', async () => {
    render(<SurveillancePage />, { wrapper });

    expect(await screen.findByText('21')).toBeInTheDocument(); // 12 + 9 + 0
    expect(screen.getByText('2')).toBeInTheDocument(); // withheld
    expect(screen.getByText(/publishable minimum of 5/)).toBeInTheDocument();
  });

  it('names the definitions the counts were made under', async () => {
    render(<SurveillancePage />, { wrapper });

    expect(await screen.findByText(/Counted under definitions 2027\.01/)).toBeInTheDocument();
    expect(screen.getByText(/two versions of a definition is two series/)).toBeInTheDocument();
  });

  /** PrimeReact puts the accessible name on a hidden select with `pointer-events: none`, so the
   *  visible control is opened with fireEvent rather than a pointer gesture. */
  function choose(name: string, option: string) {
    const control = screen.getByLabelText(name).closest('.p-dropdown');
    expect(control).not.toBeNull();
    fireEvent.click(control as Element);
    // The hidden select holds an <option> of the same text, so take the one in the open list.
    const choice = screen.getAllByText(option).find((node) => node.closest('.p-dropdown-item'));
    expect(choice, `no open list item for ${option}`).toBeDefined();
    fireEvent.click(choice as HTMLElement);
  }

  it('refuses a district breakdown of the interview stream, and says why', async () => {
    render(<SurveillancePage />, { wrapper });
    await screen.findByText(/Counted under definitions 2027\.01/);

    choose('Which stream', 'Interviews only (early)');
    choose('Breakdown', 'District');

    expect(
      await screen.findByText(/nobody has been identified when it is recorded/),
    ).toBeInTheDocument();
    expect(vi.mocked(getCounts).mock.calls.every(([query]) => query.dimension !== 'district')).toBe(
      true,
    );
  });
});
