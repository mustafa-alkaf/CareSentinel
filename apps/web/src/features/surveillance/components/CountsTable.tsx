import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { DIMENSION_LABEL } from '../api';
import type { CountSeries, PublishedCount } from '../types';

/**
 * The chart's accessible twin, and the only honest way to show a breakdown.
 *
 * Summing a column that has withheld cells in it would produce a number nobody can stand behind,
 * so the breakdown is a table of periods and never a total.
 */

function Cell({ count }: { count: PublishedCount | undefined }) {
  if (!count) return <span className="muted">—</span>;
  if (count.value === null) {
    return (
      <span className="viz-note" title={count.withheld ?? undefined}>
        withheld
      </span>
    );
  }
  return <span>{count.value}</span>;
}

export function CountsTable({ series }: { series: CountSeries }) {
  const groups = Object.keys(series.points[0]?.by_group ?? {});
  const rows = series.points.map((point) => ({ ...point, key: point.starting }));

  return (
    <DataTable
      value={rows}
      dataKey="key"
      size="small"
      scrollable
      scrollHeight="340px"
      aria-label={`Every count in the series${series.dimension ? `, broken down by ${DIMENSION_LABEL[series.dimension].toLowerCase()}` : ''}`}
      emptyMessage="No days in this range."
    >
      <Column field="starting" header={series.interval === 'week' ? 'Week of' : 'Day'} />
      <Column header="All" body={(row) => <Cell count={row.total} />} />
      {groups.map((group) => (
        <Column key={group} header={group} body={(row) => <Cell count={row.by_group[group]} />} />
      ))}
    </DataTable>
  );
}
