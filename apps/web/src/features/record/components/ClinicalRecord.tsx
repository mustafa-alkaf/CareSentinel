import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Card } from 'primereact/card';
import { ProgressSpinner } from 'primereact/progressspinner';
import { TabPanel, TabView } from 'primereact/tabview';
import { Tag } from 'primereact/tag';
import { QueryError } from '../../../components/feedback/QueryState';
import { errorMessage } from '../../../services/api';
import { formatDateTime } from '../../clinic/time';
import { getSummary, getTimeline } from '../api';
import { vitalsSummary } from '../labels';
import { AllergyPanel } from './AllergyPanel';
import { LabOrderList } from './LabOrderList';
import { MedicationList } from './MedicationList';
import { News2Badge } from './News2Badge';
import { ProblemList } from './ProblemList';
import { TimelineList } from './TimelineList';

type Props = { patientId: string; timeZone: string; isDoctor: boolean };

/** The clinical part of a patient's record, for clinicians with access (see AccessGate). */
export function ClinicalRecord({ patientId, timeZone, isDoctor }: Props) {
  const queryClient = useQueryClient();
  const summary = useQuery({
    queryKey: ['clinical-summary', patientId],
    queryFn: () => getSummary(patientId),
  });
  const timeline = useQuery({
    queryKey: ['timeline', patientId],
    queryFn: () => getTimeline(patientId),
  });
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['clinical-summary', patientId] });
    queryClient.invalidateQueries({ queryKey: ['timeline', patientId] });
  };

  if (summary.isLoading) return <ProgressSpinner aria-label="Loading clinical record" />;
  if (summary.isError) {
    return <QueryError message={errorMessage(summary.error)} retry={() => summary.refetch()} />;
  }
  const s = summary.data!;
  return (
    <TabView>
      <TabPanel header="Summary">
        <div className="card-grid">
          <Card title="Allergies">
            <AllergyPanel
              patientId={patientId}
              list={s.allergies}
              timeZone={timeZone}
              onChange={refresh}
            />
          </Card>
          <Card title="Problem list">
            <ProblemList
              patientId={patientId}
              problems={s.problems}
              editable={isDoctor}
              onChange={refresh}
            />
          </Card>
          <Card title="Current medicines">
            <MedicationList
              patientId={patientId}
              medications={s.medications}
              editable={isDoctor}
              onChange={refresh}
            />
          </Card>
          <Card title="Latest vital signs">
            {s.latest_vitals ? (
              <div className="stack">
                <News2Badge
                  score={s.latest_vitals.news2_score}
                  risk={s.latest_vitals.news2_risk}
                  note={s.latest_vitals.news2_note}
                />
                <span>{vitalsSummary(s.latest_vitals)}</span>
                <span className="muted small">
                  {formatDateTime(s.latest_vitals.recorded_at, timeZone)}
                </span>
              </div>
            ) : (
              <p className="muted">No observations recorded.</p>
            )}
          </Card>
          <Card title="Recent visits">
            {s.recent_encounters.length === 0 ? (
              <p className="muted">No visits yet.</p>
            ) : (
              <ul className="plain-list">
                {s.recent_encounters.map((e) => (
                  <li key={e.id}>
                    <Link to={`/clinic/visits/${e.id}`}>
                      {formatDateTime(e.started_at, timeZone)}
                    </Link>{' '}
                    {e.status === 'in_progress' && <Tag value="In progress" severity="warning" />}
                    <div className="muted small">
                      {e.practitioner_name}
                      {(e.primary_diagnosis ?? e.chief_complaint) &&
                        ` · ${e.primary_diagnosis ?? e.chief_complaint}`}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </TabPanel>
      <TabPanel header="Laboratory">
        <LabOrderList
          orders={s.lab_orders}
          timeZone={timeZone}
          canReview={isDoctor}
          canRecord
          onChange={refresh}
        />
      </TabPanel>
      <TabPanel header="Timeline">
        {timeline.isError ? (
          <QueryError message={errorMessage(timeline.error)} retry={() => timeline.refetch()} />
        ) : (
          <TimelineList events={timeline.data?.events ?? []} timeZone={timeZone} linkVisits />
        )}
      </TabPanel>
    </TabView>
  );
}
