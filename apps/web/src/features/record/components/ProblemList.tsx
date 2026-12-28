import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { errorMessage } from '../../../services/api';
import { updateDiagnosis } from '../api';
import type { Diagnosis } from '../types';

type Props = {
  patientId: string;
  problems: Diagnosis[];
  /** Doctors can resolve problems; everyone else sees a read-only list. */
  editable: boolean;
  onChange?: () => void;
};

export function ProblemList({ patientId, problems, editable, onChange }: Props) {
  const resolve = useMutation({
    mutationFn: (id: string) => updateDiagnosis(patientId, id, { clinical_status: 'resolved' }),
    onSuccess: onChange,
  });
  if (problems.length === 0) return <p className="muted">No active problems.</p>;
  return (
    <>
      <ul className="plain-list">
        {problems.map((p) => (
          <li key={p.id}>
            <span className="code">{p.code}</span> {p.description}{' '}
            {p.is_chronic && <Tag value="Chronic" severity="info" />}
            {editable && (
              <Button
                label="Resolve"
                size="small"
                text
                loading={resolve.isPending && resolve.variables === p.id}
                onClick={() => resolve.mutate(p.id)}
              />
            )}
          </li>
        ))}
      </ul>
      {resolve.isError && <Message severity="error" text={errorMessage(resolve.error)} />}
    </>
  );
}
