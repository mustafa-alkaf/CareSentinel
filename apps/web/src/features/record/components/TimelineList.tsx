import { Link } from 'react-router-dom';
import { Tag } from 'primereact/tag';
import { formatDateTime } from '../../clinic/time';
import { TIMELINE_ICON } from '../labels';
import type { TimelineEvent } from '../types';

type Props = {
  events: TimelineEvent[];
  timeZone: string;
  /** Staff can open the visit an event belongs to. */
  linkVisits?: boolean;
};

export function TimelineList({ events, timeZone, linkVisits = false }: Props) {
  if (events.length === 0) return <p className="muted">Nothing recorded yet.</p>;
  return (
    <ol className="timeline" aria-label="Health timeline">
      {events.map((event) => (
        <li
          key={`${event.kind}-${event.reference_id}`}
          className={`timeline-item timeline-${event.kind}`}
        >
          <i className={TIMELINE_ICON[event.kind]} aria-hidden />
          <div>
            <div className="timeline-title">
              {linkVisits && event.kind === 'encounter' ? (
                <Link to={`/clinic/visits/${event.reference_id}`}>{event.title}</Link>
              ) : (
                event.title
              )}{' '}
              {event.status && event.status !== 'active' && (
                <Tag value={event.status.replaceAll('_', ' ')} severity="secondary" />
              )}
            </div>
            {event.detail && <div className="muted">{event.detail}</div>}
            <time className="small muted" dateTime={event.occurred_at}>
              {formatDateTime(event.occurred_at, timeZone)}
            </time>
          </div>
        </li>
      ))}
    </ol>
  );
}
