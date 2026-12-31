import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Dialog } from 'primereact/dialog';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { SelectButton } from 'primereact/selectbutton';
import { Tag } from 'primereact/tag';
import { errorMessage } from '../../../services/api';
import { stopPrescription } from '../api';
import { PRESCRIPTION_STATUS_LABEL, directions } from '../labels';
import type { Prescription } from '../types';

type Props = {
  patientId: string;
  medications: Prescription[];
  editable: boolean;
  /** Prescriptions written in this visit are marked as new. */
  encounterId?: string;
  emptyText?: string;
  onChange?: () => void;
};

const STOP_CHOICES = [
  { label: 'Stop', value: 'stopped' },
  { label: 'Entered in error', value: 'entered_in_error' },
];

export function MedicationList({
  patientId,
  medications,
  editable,
  encounterId,
  emptyText = 'No current medicines.',
  onChange,
}: Props) {
  const [stopping, setStopping] = useState<Prescription | null>(null);
  const [status, setStatus] = useState<'stopped' | 'entered_in_error'>('stopped');
  const [reason, setReason] = useState('');
  const stop = useMutation({
    mutationFn: () => stopPrescription(patientId, stopping!.id, status, reason.trim()),
    onSuccess: () => {
      setStopping(null);
      setReason('');
      onChange?.();
    },
  });

  if (medications.length === 0) return <p className="muted">{emptyText}</p>;
  return (
    <>
      <ul className="plain-list" aria-label="Medicines">
        {medications.map((p) => (
          <li key={p.id} className="medication">
            <div>
              <strong>
                {p.drug_name} {p.strength} {p.form}
              </strong>{' '}
              {encounterId && p.encounter_id === encounterId && <Tag value="New" />}{' '}
              {p.status !== 'active' && (
                <Tag value={PRESCRIPTION_STATUS_LABEL[p.status]} severity="secondary" />
              )}{' '}
              {p.override_reason && (
                <Tag value="Alert overridden" severity="warning" title={p.override_reason} />
              )}
            </div>
            <div className="small">{directions(p)}</div>
            {p.instructions && <div className="muted small">{p.instructions}</div>}
            <div className="muted small">
              From {p.start_on}
              {p.end_on && ` to ${p.end_on}`} · {p.prescriber_name}
            </div>
            {editable && p.status === 'active' && (
              <Button
                label="Stop"
                size="small"
                text
                severity="danger"
                aria-label={`Stop ${p.drug_name}`}
                onClick={() => {
                  setStatus('stopped');
                  setStopping(p);
                }}
              />
            )}
          </li>
        ))}
      </ul>
      <Dialog
        header={stopping ? `Stop ${stopping.drug_name}` : ''}
        visible={stopping !== null}
        onHide={() => setStopping(null)}
        style={{ width: 'min(30rem, 96vw)' }}
        footer={
          <div className="form-actions">
            <Button label="Cancel" text onClick={() => setStopping(null)} />
            <Button
              label="Confirm"
              severity="danger"
              disabled={reason.trim().length < 5}
              loading={stop.isPending}
              onClick={() => stop.mutate()}
            />
          </div>
        }
      >
        <div className="stack">
          <SelectButton
            aria-label="Why"
            value={status}
            options={STOP_CHOICES}
            onChange={(e) => e.value && setStatus(e.value)}
          />
          <label htmlFor="rx-stop-reason">Reason</label>
          <InputTextarea
            id="rx-stop-reason"
            rows={2}
            autoResize
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          {stop.isError && <Message severity="error" text={errorMessage(stop.error)} />}
        </div>
      </Dialog>
    </>
  );
}
