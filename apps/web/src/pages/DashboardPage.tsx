import { useQuery } from '@tanstack/react-query';
import { Card } from 'primereact/card';
import { Message } from 'primereact/message';
import { Button } from 'primereact/button';
import { Link } from 'react-router-dom';
import { getPlatform } from '../services/queries';
import { errorMessage } from '../services/api';
import { QueryError } from '../components/feedback/QueryState';
export default function DashboardPage() {
  const q = useQuery({ queryKey: ['platform'], queryFn: getPlatform });
  if (q.isError) return <QueryError message={errorMessage(q.error)} retry={() => q.refetch()} />;
  const p = q.data;
  return (
    <>
      <h1>Welcome to CareSentinel</h1>
      <Message
        severity="warn"
        text="Educational and research platform—not a diagnostic device. Seek professional help for urgent symptoms."
      />
      <section className="card-grid">
        <Card title="Welcome">
          <p>
            Check your symptoms, explore the clinical knowledge base, or sign in to the clinic
            workspace.
          </p>
          <Link to="/symptom-assessment">
            <Button label="Start symptom assessment" icon="pi pi-search" />
          </Link>
        </Card>
        {[
          ['Symptoms', p?.statistics.symptoms],
          ['Conditions', p?.statistics.conditions],
          ['Medication knowledge', p?.statistics.medications],
          ['Model', p?.model.version],
          ['Dataset', p?.dataset.version],
        ].map(([k, v]) => (
          <Card key={String(k)} title={String(k)}>
            <strong className="metric">{q.isLoading ? '…' : String(v ?? 'Unavailable')}</strong>
          </Card>
        ))}
      </section>
      <Card title="Safety and limitations">
        <ul>
          <li>Does not prescribe medication.</li>
          <li>
            The baseline model is trained on a small public dataset and is not clinically validated.
          </li>
          <li>Emergency symptoms require professional care.</li>
        </ul>
      </Card>
    </>
  );
}
