import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Checkbox } from 'primereact/checkbox';
import { Message } from 'primereact/message';
import { SelectButton } from 'primereact/selectbutton';
import { Tag } from 'primereact/tag';
import { errorMessage } from '../../../services/api';
import { addDiagnosis } from '../api';
import type { Diagnosis, Icd10Code } from '../types';
import { Icd10Picker } from './Icd10Picker';

type Props = {
  encounterId: string;
  diagnoses: Diagnosis[];
  canEdit: boolean;
  onChange: () => void;
};

const RANKS = [
  { label: 'Primary', value: 'primary' },
  { label: 'Secondary', value: 'secondary' },
];

export function DiagnosesSection({ encounterId, diagnoses, canEdit, onChange }: Props) {
  const live = diagnoses.filter((d) => d.clinical_status !== 'entered_in_error');
  const hasPrimary = live.some((d) => d.rank === 'primary');
  const [code, setCode] = useState<Icd10Code | null>(null);
  const [rank, setRank] = useState<'primary' | 'secondary'>(hasPrimary ? 'secondary' : 'primary');
  const [chronic, setChronic] = useState(false);
  const [pickerKey, setPickerKey] = useState(0);
  const add = useMutation({
    mutationFn: () => addDiagnosis(encounterId, { code: code!.code, rank, is_chronic: chronic }),
    onSuccess: () => {
      setCode(null);
      setChronic(false);
      setRank('secondary');
      setPickerKey((k) => k + 1);
      onChange();
    },
  });
  return (
    <div className="stack">
      {live.length === 0 ? (
        <p className="muted">No diagnoses recorded for this visit.</p>
      ) : (
        <ul className="plain-list">
          {live.map((d) => (
            <li key={d.id}>
              <span className="code">{d.code}</span> {d.description}{' '}
              {d.rank === 'primary' && <Tag value="Primary" />}{' '}
              {d.is_chronic && <Tag value="Chronic" severity="info" />}{' '}
              {d.clinical_status === 'resolved' && <Tag value="Resolved" severity="secondary" />}
            </li>
          ))}
        </ul>
      )}
      {canEdit && (
        <div className="diagnosis-form">
          <Icd10Picker key={pickerKey} value={code} onChange={setCode} />
          <SelectButton
            aria-label="Diagnosis rank"
            value={rank}
            options={RANKS}
            onChange={(e) => e.value && setRank(e.value)}
          />
          <div className="checkbox-field">
            <Checkbox
              inputId="diagnosis-chronic"
              checked={chronic}
              onChange={(e) => setChronic(Boolean(e.checked))}
            />
            <label htmlFor="diagnosis-chronic">Chronic (keep on the problem list)</label>
          </div>
          <Button
            label="Add diagnosis"
            icon="pi pi-plus"
            size="small"
            disabled={!code}
            loading={add.isPending}
            onClick={() => add.mutate()}
          />
        </div>
      )}
      {add.isError && <Message severity="error" text={errorMessage(add.error)} />}
    </div>
  );
}
