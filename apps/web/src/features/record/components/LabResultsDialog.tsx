import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Dialog } from 'primereact/dialog';
import { InputNumber } from 'primereact/inputnumber';
import { InputText } from 'primereact/inputtext';
import { Message } from 'primereact/message';
import { errorMessage } from '../../../services/api';
import { recordLabResults, searchLabPanels } from '../api';
import type { LabOrder, LabResultEntry } from '../types';

type Props = {
  order: LabOrder | null;
  onHide: () => void;
  onSaved: (order: LabOrder) => void;
};

/** Enter the laboratory's values for one panel. Results cannot be changed afterwards. */
export function LabResultsDialog({ order, onHide, onSaved }: Props) {
  const [values, setValues] = useState<Record<string, number | null>>({});
  const [comments, setComments] = useState<Record<string, string>>({});
  const panel = useQuery({
    queryKey: ['lab-panel', order?.panel_code],
    queryFn: async () => {
      const panels = await searchLabPanels(order!.panel_name);
      return panels.find((p) => p.code === order!.panel_code) ?? null;
    },
    enabled: order !== null,
  });
  const analytes = panel.data?.analytes ?? [];
  const entries: LabResultEntry[] = analytes
    .map((a) => ({
      analyte_code: a.code,
      value: values[a.code] ?? null,
      text_value: comments[a.code]?.trim() || null,
    }))
    .filter((entry) => entry.value !== null || entry.text_value !== null);
  const save = useMutation({
    mutationFn: () => recordLabResults(order!.id, entries),
    onSuccess: (saved) => {
      setValues({});
      setComments({});
      onSaved(saved);
    },
  });

  return (
    <Dialog
      header={order ? `${order.panel_name} results` : ''}
      visible={order !== null}
      onHide={onHide}
      style={{ width: 'min(42rem, 96vw)' }}
      footer={
        <div className="form-actions">
          <Button label="Cancel" text onClick={onHide} />
          <Button
            label="Save results"
            icon="pi pi-check"
            disabled={entries.length === 0}
            loading={save.isPending}
            onClick={() => save.mutate()}
          />
        </div>
      }
    >
      <p className="muted small">
        Enter the laboratory&rsquo;s values. Each is checked against the reference range for this
        patient. Leave an analyte empty if it was not reported; use the comment box for a sample
        problem.
      </p>
      {panel.isError && <Message severity="error" text={errorMessage(panel.error)} />}
      <table className="lab-entry">
        <tbody>
          {analytes.map((analyte) => (
            <tr key={analyte.code}>
              <th scope="row">
                <label htmlFor={`lab-${analyte.code}`}>{analyte.name}</label>
                <div className="muted small">
                  {analyte.reference} {analyte.unit}
                </div>
              </th>
              <td>
                <InputNumber
                  inputId={`lab-${analyte.code}`}
                  value={values[analyte.code] ?? null}
                  minFractionDigits={0}
                  maxFractionDigits={analyte.decimals}
                  onValueChange={(e) =>
                    setValues((current) => ({ ...current, [analyte.code]: e.value ?? null }))
                  }
                />
              </td>
              <td>
                <InputText
                  aria-label={`${analyte.name} comment`}
                  placeholder="Comment"
                  value={comments[analyte.code] ?? ''}
                  onChange={(e) =>
                    setComments((current) => ({ ...current, [analyte.code]: e.target.value }))
                  }
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {save.isError && <Message severity="error" text={errorMessage(save.error)} />}
    </Dialog>
  );
}
