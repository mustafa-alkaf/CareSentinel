import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Dialog } from 'primereact/dialog';
import { Dropdown } from 'primereact/dropdown';
import { InputNumber } from 'primereact/inputnumber';
import { InputText } from 'primereact/inputtext';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import { errorMessage } from '../../../services/api';
import { checkPrescription, prescribe } from '../api';
import type { Drug, Prescription } from '../types';
import { AlertList } from './AlertList';
import { DrugPicker } from './DrugPicker';

const FREQUENCIES = [
  'once a day',
  'twice a day',
  'three times a day',
  'four times a day',
  'once a day at night',
  'when required',
  'once a week',
];
const MINIMUM_OVERRIDE_REASON = 10;

type Props = {
  encounterId: string;
  patientName: string;
  visible: boolean;
  onHide: () => void;
  onSaved: (prescription: Prescription) => void;
};

/** Choose a medicine and product; the safety checks run as soon as the product is known. */
export function PrescribeDialog({ encounterId, patientName, visible, onHide, onSaved }: Props) {
  const [drug, setDrug] = useState<Drug | null>(null);
  const [productIndex, setProductIndex] = useState(0);
  const [dose, setDose] = useState('');
  const [frequency, setFrequency] = useState('');
  const [duration, setDuration] = useState<number | null>(null);
  const [instructions, setInstructions] = useState('');
  const [reason, setReason] = useState('');
  const product = drug?.products[productIndex];

  const check = useQuery({
    queryKey: ['prescription-check', encounterId, drug?.code, product?.strength, product?.form],
    queryFn: () =>
      checkPrescription(encounterId, {
        drug_code: drug!.code,
        strength: product!.strength,
        form: product!.form,
      }),
    enabled: visible && Boolean(drug && product),
    staleTime: 0,
  });
  const reset = () => {
    setDrug(null);
    setProductIndex(0);
    setDose('');
    setFrequency('');
    setDuration(null);
    setInstructions('');
    setReason('');
  };
  const save = useMutation({
    mutationFn: () =>
      prescribe(encounterId, {
        drug_code: drug!.code,
        strength: product!.strength,
        form: product!.form,
        dose: dose.trim(),
        frequency: frequency.trim(),
        duration_days: duration,
        instructions: instructions.trim() || null,
        override_reason: check.data?.override_required ? reason.trim() : null,
      }),
    onSuccess: (saved) => {
      reset();
      onSaved(saved);
    },
  });

  const result = check.data;
  const needsReason = Boolean(result?.override_required);
  const ready =
    drug &&
    product &&
    dose.trim() &&
    frequency.trim() &&
    result &&
    !check.isFetching &&
    !result.blocked &&
    (!needsReason || reason.trim().length >= MINIMUM_OVERRIDE_REASON);

  return (
    <Dialog
      header={`Prescribe for ${patientName}`}
      visible={visible}
      onHide={onHide}
      style={{ width: 'min(44rem, 96vw)' }}
      footer={
        <div className="form-actions">
          <Button label="Cancel" text onClick={onHide} />
          <Button
            label={needsReason ? 'Prescribe with override' : 'Prescribe'}
            icon="pi pi-check"
            severity={needsReason ? 'warning' : undefined}
            disabled={!ready}
            loading={save.isPending}
            onClick={() => save.mutate()}
          />
        </div>
      }
    >
      <div className="stack">
        <div className="field">
          <label htmlFor="drug-search">Medicine</label>
          <DrugPicker
            value={drug}
            onChange={(next) => {
              setDrug(next);
              setProductIndex(0);
            }}
          />
        </div>
        {drug && (
          <>
            <div className="field">
              <label htmlFor="rx-product">Product</label>
              <Dropdown
                inputId="rx-product"
                value={productIndex}
                options={drug.products.map((p, index) => ({
                  label: `${p.strength} ${p.form} (${p.route})`,
                  value: index,
                }))}
                onChange={(e) => setProductIndex(e.value)}
              />
            </div>
            <section aria-label="Safety checks" aria-live="polite">
              {check.isFetching && <ProgressSpinner aria-label="Checking" style={{ width: 24 }} />}
              {check.isError && <Message severity="error" text={errorMessage(check.error)} />}
              {result && !check.isFetching && (
                <>
                  {result.alerts.length === 0 ? (
                    <Message
                      severity="success"
                      text="No allergy, interaction or duplicate-therapy alerts."
                    />
                  ) : (
                    <AlertList alerts={result.alerts} />
                  )}
                  {result.blocked && (
                    <Message
                      severity="error"
                      text="This medicine is contraindicated for this patient and cannot be prescribed."
                    />
                  )}
                </>
              )}
            </section>
            <div className="form-grid">
              <div className="field">
                <label htmlFor="rx-dose">Dose</label>
                <InputText
                  id="rx-dose"
                  value={dose}
                  placeholder={`e.g. 1 ${product?.form ?? ''}`}
                  onChange={(e) => setDose(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="rx-frequency">How often</label>
                <InputText
                  id="rx-frequency"
                  list="rx-frequencies"
                  value={frequency}
                  onChange={(e) => setFrequency(e.target.value)}
                />
                <datalist id="rx-frequencies">
                  {FREQUENCIES.map((f) => (
                    <option key={f} value={f} />
                  ))}
                </datalist>
              </div>
              <div className="field">
                <label htmlFor="rx-duration">Days (empty if long-term)</label>
                <InputNumber
                  inputId="rx-duration"
                  value={duration}
                  min={1}
                  max={365}
                  onValueChange={(e) => setDuration(e.value ?? null)}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="rx-instructions">Instructions for the patient (optional)</label>
              <InputTextarea
                id="rx-instructions"
                rows={2}
                autoResize
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
              />
            </div>
            {needsReason && (
              <div className="field">
                <label htmlFor="rx-override">Reason for continuing despite the major alerts</label>
                <InputTextarea
                  id="rx-override"
                  rows={2}
                  autoResize
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
                <small className="muted">
                  At least {MINIMUM_OVERRIDE_REASON} characters. The reason is kept with the
                  prescription.
                </small>
              </div>
            )}
          </>
        )}
        {save.isError && <Message severity="error" text={errorMessage(save.error)} />}
      </div>
    </Dialog>
  );
}
