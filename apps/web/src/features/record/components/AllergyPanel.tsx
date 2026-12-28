import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Dropdown } from 'primereact/dropdown';
import { InputText } from 'primereact/inputtext';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { errorMessage } from '../../../services/api';
import { formatDateTime } from '../../clinic/time';
import { addAllergy, confirmAllergiesReviewed, updateAllergy } from '../api';
import type { AllergyCategory, AllergyList, AllergySeverity } from '../types';

const CATEGORIES: { label: string; value: AllergyCategory }[] = [
  { label: 'Medication', value: 'medication' },
  { label: 'Food', value: 'food' },
  { label: 'Environment', value: 'environment' },
  { label: 'Other', value: 'other' },
];
const SEVERITIES: { label: string; value: AllergySeverity }[] = [
  { label: 'Mild', value: 'mild' },
  { label: 'Moderate', value: 'moderate' },
  { label: 'Severe', value: 'severe' },
];

/** The allergy banner shown at the top of every clinical view. */
export function AllergyBanner({ list }: { list: AllergyList }) {
  if (list.allergies.length > 0) {
    return (
      <div className="allergy-banner allergy-banner--present" role="alert">
        <i className="pi pi-exclamation-triangle" aria-hidden />
        <strong>Allergies:</strong>
        {list.allergies.map((a) => (
          <span key={a.id}>
            {a.substance}
            {a.reaction ? ` (${a.reaction})` : ''}
          </span>
        ))}
      </div>
    );
  }
  return (
    <div
      className={`allergy-banner ${list.reviewed_at ? 'allergy-banner--none' : 'allergy-banner--unknown'}`}
    >
      <i
        className={list.reviewed_at ? 'pi pi-check-circle' : 'pi pi-question-circle'}
        aria-hidden
      />
      {list.reviewed_at ? 'No known allergies' : 'Allergies not yet recorded'}
    </div>
  );
}

type Props = { patientId: string; list: AllergyList; timeZone: string; onChange: () => void };

export function AllergyPanel({ patientId, list, timeZone, onChange }: Props) {
  const [substance, setSubstance] = useState('');
  const [category, setCategory] = useState<AllergyCategory>('medication');
  const [reaction, setReaction] = useState('');
  const [severity, setSeverity] = useState<AllergySeverity | null>(null);
  const add = useMutation({
    mutationFn: () =>
      addAllergy(patientId, {
        substance,
        category,
        reaction: reaction || undefined,
        severity,
      }),
    onSuccess: () => {
      setSubstance('');
      setReaction('');
      setSeverity(null);
      onChange();
    },
  });
  const review = useMutation({
    mutationFn: () => confirmAllergiesReviewed(patientId),
    onSuccess: onChange,
  });
  const deactivate = useMutation({
    mutationFn: (id: string) => updateAllergy(patientId, id, 'inactive'),
    onSuccess: onChange,
  });
  const error = add.error ?? review.error ?? deactivate.error;

  return (
    <div className="stack">
      <AllergyBanner list={list} />
      {list.allergies.length > 0 && (
        <ul className="plain-list">
          {list.allergies.map((a) => (
            <li key={a.id}>
              <strong>{a.substance}</strong> <Tag value={a.category} severity="secondary" />{' '}
              {a.severity && <Tag value={a.severity} severity="warning" />}{' '}
              {a.reaction && <span className="muted">{a.reaction}</span>}
              <Button
                label="No longer applies"
                size="small"
                text
                onClick={() => deactivate.mutate(a.id)}
              />
            </li>
          ))}
        </ul>
      )}
      <div className="inline-form">
        <InputText
          aria-label="Allergen"
          placeholder="Allergen, e.g. Penicillin"
          value={substance}
          onChange={(e) => setSubstance(e.target.value)}
        />
        <Dropdown
          aria-label="Allergy type"
          value={category}
          options={CATEGORIES}
          onChange={(e) => setCategory(e.value)}
        />
        <InputText
          aria-label="Reaction"
          placeholder="Reaction"
          value={reaction}
          onChange={(e) => setReaction(e.target.value)}
        />
        <Dropdown
          aria-label="Severity"
          placeholder="Severity"
          value={severity}
          options={SEVERITIES}
          onChange={(e) => setSeverity(e.value)}
          showClear
        />
        <Button
          label="Add allergy"
          icon="pi pi-plus"
          size="small"
          disabled={substance.trim().length < 2}
          loading={add.isPending}
          onClick={() => add.mutate()}
        />
      </div>
      <div className="row-actions">
        <Button
          label={list.allergies.length ? 'Confirm list with patient' : 'Record no known allergies'}
          icon="pi pi-check"
          size="small"
          outlined
          loading={review.isPending}
          onClick={() => review.mutate()}
        />
        {list.reviewed_at && (
          <span className="muted small">
            Last reviewed {formatDateTime(list.reviewed_at, timeZone)}
          </span>
        )}
      </div>
      {error && <Message severity="error" text={errorMessage(error)} />}
    </div>
  );
}
