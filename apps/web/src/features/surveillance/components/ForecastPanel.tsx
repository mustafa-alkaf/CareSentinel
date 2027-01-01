import { useQuery } from '@tanstack/react-query';
import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import { METHOD_LABEL, getForecast } from '../api';
import type { ForecastDay } from '../types';

/**
 * The next week, and how wrong this method has been on this series.
 *
 * The accuracy line is not decoration. A forecast shown without it invites an analyst to read a
 * decimal as a fact; shown with it, the same number comes with the size of its own error.
 */

const HORIZON = 7;

function Expected({ day }: { day: ForecastDay }) {
  if (day.expected === null) {
    return (
      <span className="viz-note" title={day.withheld ?? undefined}>
        withheld
      </span>
    );
  }
  return <strong>{day.expected.toFixed(1)}</strong>;
}

function Range({ day }: { day: ForecastDay }) {
  if (day.lower === null || day.upper === null) return <span className="muted">—</span>;
  return (
    <span>
      {day.lower} to {day.upper}
    </span>
  );
}

export function ForecastPanel({
  syndrome,
  source,
}: {
  syndrome: string;
  source?: 'triage' | 'encounter';
}) {
  const forecast = useQuery({
    queryKey: ['surveillance', 'forecast', syndrome, source],
    queryFn: () => getForecast({ syndrome, horizon: HORIZON, ...(source ? { source } : {}) }),
    retry: false,
  });

  if (forecast.isPending) return <ProgressSpinner aria-label="Working out the forecast" />;
  if (forecast.isError) {
    return (
      <Message
        severity="info"
        text="Not enough history behind this series to forecast it. A guess would be worse than nothing."
      />
    );
  }

  const made = forecast.data;
  const accuracy = made.accuracy;

  return (
    <>
      <Message severity="info" text={made.notice} />
      <p className="muted">
        From {made.history} days of history, by {METHOD_LABEL[made.method] ?? made.method}. The
        range is the central {Math.round(made.interval * 100)}% of what an ordinary day would give.
      </p>
      <DataTable
        value={made.days}
        dataKey="on"
        size="small"
        aria-label="Forecast days"
        emptyMessage="No days forecast."
      >
        <Column field="on" header="Day" />
        <Column header="Expected" body={(day: ForecastDay) => <Expected day={day} />} />
        <Column header="Ordinarily between" body={(day: ForecastDay) => <Range day={day} />} />
      </DataTable>
      {accuracy ? (
        // One string rather than a sentence stitched out of expressions: a screen reader and a
        // test both read this as the claim it is.
        <p className="muted">
          {[
            `Held back ${accuracy.origins} week${accuracy.origins === 1 ? '' : 's'} of this series to check:`,
            `out by ${accuracy.mean_absolute_error.toFixed(1)} a day on average,`,
            `and ${Math.round(accuracy.coverage * 100)}% of real counts fell inside the range,`,
            `against the ${Math.round(accuracy.claimed_coverage * 100)}% it claims.`,
          ].join(' ')}
        </p>
      ) : (
        <p className="muted">
          Too short a series to hold any of it back, so there is no measured error to report.
        </p>
      )}
    </>
  );
}
