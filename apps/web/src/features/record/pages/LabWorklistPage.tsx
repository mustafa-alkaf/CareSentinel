import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Card } from 'primereact/card';
import { ProgressSpinner } from 'primereact/progressspinner';
import { Tag } from 'primereact/tag';
import { QueryError } from '../../../components/feedback/QueryState';
import { errorMessage } from '../../../services/api';
import { useClinicTimezone } from '../../clinic/time';
import { getLabWorklist } from '../api';
import { LabOrderList } from '../components/LabOrderList';

/** Results nobody has reviewed yet, the critical ones first. */
export default function LabWorklistPage() {
  const timeZone = useClinicTimezone();
  const queryClient = useQueryClient();
  const worklist = useQuery({ queryKey: ['lab-worklist'], queryFn: getLabWorklist });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['lab-worklist'] });

  if (worklist.isLoading) return <ProgressSpinner aria-label="Loading results" />;
  if (worklist.isError) {
    return <QueryError message={errorMessage(worklist.error)} retry={() => worklist.refetch()} />;
  }
  const entries = worklist.data!;
  return (
    <>
      <h1>Results to review</h1>
      <p className="muted">
        Laboratory results waiting for a doctor, with critical values first. Patients see their
        results only after a review.
      </p>
      {entries.length === 0 ? (
        <p className="muted">Nothing is waiting. Every result has been reviewed.</p>
      ) : (
        <div className="stack">
          {entries.map((entry) => (
            <Card key={entry.order.id}>
              <h2 className="card-heading">
                <Link to={`/clinic/patients/${entry.order.patient_id}`}>{entry.patient_name}</Link>{' '}
                <Tag value={entry.medical_record_number} severity="secondary" />
              </h2>
              <LabOrderList
                orders={[entry.order]}
                timeZone={timeZone}
                canReview
                onChange={refresh}
              />
            </Card>
          ))}
        </div>
      )}
    </>
  );
}
