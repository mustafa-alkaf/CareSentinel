import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { DETECTOR_LABEL, STREAM_LABEL } from '../api';
import type { Signal, SignalPage } from '../types';

/**
 * What the detectors said, as they said it.
 *
 * Several rows for one event is the expected reading, not duplication: five methods run on the
 * same series and they disagree. Each row carries the parameters it ran with, because an alarm
 * that cannot be reproduced is an anecdote.
 */

function days(signal: Signal): string {
  const raised = new Date(signal.detected_at);
  const about = new Date(`${signal.occurred_on}T00:00:00`);
  const apart = Math.round((raised.getTime() - about.getTime()) / 86_400_000);
  return apart <= 0 ? 'same day' : `${apart} day${apart === 1 ? '' : 's'} later`;
}

export function SignalsTable({ page }: { page: SignalPage }) {
  return (
    <>
      <Message severity="info" text={page.notice} />
      <DataTable
        value={page.items}
        dataKey={(signal: Signal) =>
          `${signal.occurred_on}:${signal.syndrome}:${signal.stream}:${signal.detector}`
        }
        size="small"
        scrollable
        scrollHeight="340px"
        className="mt-3"
        aria-label="Recorded detector alarms"
        emptyMessage="No alarms in this range — which is most ranges, and is the point."
      >
        <Column field="occurred_on" header="Day" />
        <Column header="Syndrome" body={(signal: Signal) => signal.syndrome.replaceAll('_', ' ')} />
        <Column
          header="Stream"
          body={(signal: Signal) => STREAM_LABEL[signal.stream] ?? signal.stream}
        />
        <Column
          header="Method"
          body={(signal: Signal) => (
            <span title={signal.parameters}>
              {DETECTOR_LABEL[signal.detector] ?? signal.detector}
            </span>
          )}
        />
        <Column
          header="Counted"
          body={(signal: Signal) => <Tag value={signal.observed} severity="danger" />}
        />
        <Column header="Expected" body={(signal: Signal) => signal.expected.toFixed(1)} />
        <Column header="Would alarm above" body={(signal: Signal) => signal.threshold.toFixed(1)} />
        <Column header="Raised" body={days} />
      </DataTable>
    </>
  );
}
