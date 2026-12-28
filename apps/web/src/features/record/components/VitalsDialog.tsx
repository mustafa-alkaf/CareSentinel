import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Checkbox } from 'primereact/checkbox';
import { Dialog } from 'primereact/dialog';
import { Dropdown } from 'primereact/dropdown';
import { InputNumber } from 'primereact/inputnumber';
import { Message } from 'primereact/message';
import { errorMessage } from '../../../services/api';
import { recordVitals } from '../api';
import { CONSCIOUSNESS_OPTIONS } from '../labels';
import type { Consciousness, VitalSigns, VitalSignsInput } from '../types';

type NumberField =
  | 'respiratory_rate'
  | 'spo2'
  | 'temperature_c'
  | 'systolic_bp'
  | 'diastolic_bp'
  | 'heart_rate'
  | 'weight_kg'
  | 'height_cm'
  | 'pain_score';

const CORE: { key: NumberField; label: string; unit: string; decimals?: number }[] = [
  { key: 'respiratory_rate', label: 'Respiratory rate', unit: '/min' },
  { key: 'spo2', label: 'SpO2', unit: '%' },
  { key: 'systolic_bp', label: 'Systolic BP', unit: 'mmHg' },
  { key: 'diastolic_bp', label: 'Diastolic BP', unit: 'mmHg' },
  { key: 'heart_rate', label: 'Heart rate', unit: '/min' },
  { key: 'temperature_c', label: 'Temperature', unit: '°C', decimals: 1 },
];
const EXTRA: { key: NumberField; label: string; unit: string; decimals?: number }[] = [
  { key: 'weight_kg', label: 'Weight', unit: 'kg', decimals: 1 },
  { key: 'height_cm', label: 'Height', unit: 'cm', decimals: 1 },
  { key: 'pain_score', label: 'Pain', unit: '/10' },
];

type Props = {
  patientId: string;
  patientName: string;
  appointmentId?: string;
  encounterId?: string;
  visible: boolean;
  onHide: () => void;
  onSaved: (vitals: VitalSigns) => void;
};

export function VitalsDialog({
  patientId,
  patientName,
  appointmentId,
  encounterId,
  visible,
  onHide,
  onSaved,
}: Props) {
  const [values, setValues] = useState<Partial<Record<NumberField, number | null>>>({});
  const [oxygen, setOxygen] = useState(false);
  const [consciousness, setConsciousness] = useState<Consciousness>('alert');
  const save = useMutation({
    mutationFn: () => {
      const input: VitalSignsInput = {
        ...values,
        on_supplemental_oxygen: oxygen,
        consciousness,
        appointment_id: appointmentId,
        encounter_id: encounterId,
      };
      return recordVitals(patientId, input);
    },
    onSuccess: (saved) => {
      setValues({});
      setOxygen(false);
      setConsciousness('alert');
      onSaved(saved);
    },
  });

  const field = (f: { key: NumberField; label: string; unit: string; decimals?: number }) => (
    <div key={f.key}>
      <label htmlFor={`vitals-${f.key}`}>
        {f.label} <span className="muted small">{f.unit}</span>
      </label>
      <InputNumber
        inputId={`vitals-${f.key}`}
        value={values[f.key] ?? null}
        onValueChange={(e) => setValues((current) => ({ ...current, [f.key]: e.value ?? null }))}
        minFractionDigits={f.decimals ? 0 : undefined}
        maxFractionDigits={f.decimals ?? 0}
        useGrouping={false}
      />
    </div>
  );

  return (
    <Dialog
      header={`Vital signs · ${patientName}`}
      visible={visible}
      onHide={onHide}
      style={{ width: 'min(40rem, 95vw)' }}
      footer={
        <div className="form-actions">
          <Button label="Cancel" text onClick={onHide} />
          <Button
            label="Save observations"
            icon="pi pi-check"
            loading={save.isPending}
            onClick={() => save.mutate()}
          />
        </div>
      }
    >
      <p className="muted small">
        NEWS2 is calculated when all seven parameters are recorded (adults only).
      </p>
      <div className="form-grid">
        {CORE.map(field)}
        <div>
          <label htmlFor="vitals-consciousness">Consciousness (ACVPU)</label>
          <Dropdown
            inputId="vitals-consciousness"
            value={consciousness}
            options={CONSCIOUSNESS_OPTIONS}
            onChange={(e) => setConsciousness(e.value)}
          />
        </div>
        <div className="checkbox-field">
          <Checkbox
            inputId="vitals-oxygen"
            checked={oxygen}
            onChange={(e) => setOxygen(Boolean(e.checked))}
          />
          <label htmlFor="vitals-oxygen">On supplemental oxygen</label>
        </div>
        {EXTRA.map(field)}
      </div>
      {save.isError && <Message severity="error" text={errorMessage(save.error)} />}
    </Dialog>
  );
}
