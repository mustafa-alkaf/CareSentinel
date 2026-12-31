import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Card } from 'primereact/card';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import axios from 'axios';
import { QueryError } from '../../../components/feedback/QueryState';
import { errorMessage } from '../../../services/api';
import { formatDateTime, useClinicTimezone } from '../../clinic/time';
import { getMySummary, getMyTimeline } from '../api';
import { AllergyBanner } from '../components/AllergyPanel';
import { LabOrderList } from '../components/LabOrderList';
import { MedicationList } from '../components/MedicationList';
import { ProblemList } from '../components/ProblemList';
import { TimelineList } from '../components/TimelineList';
import { vitalsSummary } from '../labels';

/** The patient's own record: allergies, current problems and everything that happened. */
export default function MyHealthPage() {
  const timeZone = useClinicTimezone();
  const summary = useQuery({ queryKey: ['my-summary'], queryFn: getMySummary, retry: false });
  const timeline = useQuery({ queryKey: ['my-timeline'], queryFn: getMyTimeline, retry: false });

  if (summary.isLoading) return <ProgressSpinner aria-label="Loading your record" />;
  if (axios.isAxiosError(summary.error) && summary.error.response?.status === 404) {
    return (
      <>
        <h1>My health record</h1>
        <Message severity="info" text="Complete your profile to see your health record." />
        <Link to="/my/profile">Go to my profile</Link>
      </>
    );
  }
  if (summary.isError) {
    return <QueryError message={errorMessage(summary.error)} retry={() => summary.refetch()} />;
  }
  const s = summary.data!;
  return (
    <>
      <h1>My health record</h1>
      <p className="muted">
        What your clinic has recorded about your care. Speak to your clinic if anything looks wrong.
      </p>
      <AllergyBanner list={s.allergies} />
      <div className="card-grid">
        <Card title="Current conditions">
          <ProblemList patientId="" problems={s.problems} editable={false} />
        </Card>
        <Card title="Current medicines">
          <MedicationList patientId="" medications={s.medications} editable={false} />
        </Card>
        <Card title="Latest measurements">
          {s.latest_vitals ? (
            <>
              <p>{vitalsSummary(s.latest_vitals)}</p>
              <p className="muted small">{formatDateTime(s.latest_vitals.recorded_at, timeZone)}</p>
            </>
          ) : (
            <p className="muted">No measurements recorded.</p>
          )}
        </Card>
      </div>
      <h2>Test results</h2>
      <p className="muted">
        Results appear here once a doctor has reviewed them. Ask your clinic if you are waiting for
        a result.
      </p>
      <LabOrderList
        orders={s.lab_orders}
        timeZone={timeZone}
        emptyText="No test results have been shared with you yet."
      />
      <h2>Timeline</h2>
      {timeline.isError ? (
        <QueryError message={errorMessage(timeline.error)} retry={() => timeline.refetch()} />
      ) : (
        <TimelineList events={timeline.data?.events ?? []} timeZone={timeZone} />
      )}
    </>
  );
}
