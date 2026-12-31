import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Dialog } from 'primereact/dialog';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { SelectButton } from 'primereact/selectbutton';
import { errorMessage } from '../../../services/api';
import { orderLabPanel } from '../api';
import type { LabOrder, LabPanel } from '../types';
import { LabPanelPicker } from './LabPanelPicker';

type Props = {
  encounterId: string;
  patientName: string;
  visible: boolean;
  onHide: () => void;
  onSaved: (order: LabOrder) => void;
};

const PRIORITIES = [
  { label: 'Routine', value: 'routine' },
  { label: 'Urgent', value: 'urgent' },
];

export function LabOrderDialog({ encounterId, patientName, visible, onHide, onSaved }: Props) {
  const [panel, setPanel] = useState<LabPanel | null>(null);
  const [priority, setPriority] = useState<'routine' | 'urgent'>('routine');
  const [details, setDetails] = useState('');
  const request = useMutation({
    mutationFn: () =>
      orderLabPanel(encounterId, {
        panel_code: panel!.code,
        priority,
        clinical_details: details.trim() || null,
      }),
    onSuccess: (saved) => {
      setPanel(null);
      setPriority('routine');
      setDetails('');
      onSaved(saved);
    },
  });

  return (
    <Dialog
      header={`Request tests for ${patientName}`}
      visible={visible}
      onHide={onHide}
      style={{ width: 'min(36rem, 96vw)' }}
      footer={
        <div className="form-actions">
          <Button label="Cancel" text onClick={onHide} />
          <Button
            label="Request"
            icon="pi pi-check"
            disabled={!panel}
            loading={request.isPending}
            onClick={() => request.mutate()}
          />
        </div>
      }
    >
      <div className="stack">
        <div className="field">
          <label htmlFor="lab-search">Test</label>
          <LabPanelPicker value={panel} onChange={setPanel} />
        </div>
        {panel && (
          <div className="muted small">
            {panel.specimen} · {panel.analytes.map((a) => a.name).join(', ')}
          </div>
        )}
        <div className="field">
          <span id="lab-priority-label">Priority</span>
          <SelectButton
            aria-labelledby="lab-priority-label"
            value={priority}
            options={PRIORITIES}
            onChange={(e) => e.value && setPriority(e.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="lab-details">Clinical details for the laboratory (optional)</label>
          <InputTextarea
            id="lab-details"
            rows={2}
            autoResize
            value={details}
            onChange={(e) => setDetails(e.target.value)}
          />
        </div>
        {request.isError && <Message severity="error" text={errorMessage(request.error)} />}
      </div>
    </Dialog>
  );
}
