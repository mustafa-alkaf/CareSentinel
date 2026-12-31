import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Dialog } from 'primereact/dialog';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { errorMessage } from '../../../services/api';
import { formatDateTime } from '../../clinic/time';
import { cancelLabOrder, markSpecimenCollected, reviewLabResults } from '../api';
import { RESULT_FLAG_LABEL, flagSeverity, labOrderState, resultValue } from '../labels';
import type { LabOrder } from '../types';
import { LabResultsDialog } from './LabResultsDialog';

type Props = {
  orders: LabOrder[];
  timeZone: string;
  /** Doctors review, cancel and request; nurses take samples and enter results. */
  canReview?: boolean;
  canRecord?: boolean;
  emptyText?: string;
  onChange?: () => void;
};

export function LabResultTable({ order }: { order: LabOrder }) {
  return (
    <table className="lab-results" aria-label={`${order.panel_name} results`}>
      <thead>
        <tr>
          <th scope="col">Test</th>
          <th scope="col">Result</th>
          <th scope="col">Reference</th>
        </tr>
      </thead>
      <tbody>
        {order.results.map((result) => (
          <tr key={result.id}>
            <th scope="row">{result.analyte_name}</th>
            <td>
              {resultValue(result)}{' '}
              {result.flag !== 'normal' && (
                <Tag value={RESULT_FLAG_LABEL[result.flag]} severity={flagSeverity(result.flag)} />
              )}
              {result.note && <div className="muted small">{result.note}</div>}
            </td>
            <td className="muted">{result.reference_text}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function LabOrderList({
  orders,
  timeZone,
  canReview = false,
  canRecord = false,
  emptyText = 'No laboratory tests requested.',
  onChange,
}: Props) {
  const [entering, setEntering] = useState<LabOrder | null>(null);
  const [reviewing, setReviewing] = useState<LabOrder | null>(null);
  const [comment, setComment] = useState('');
  const done = () => {
    setEntering(null);
    setReviewing(null);
    setComment('');
    onChange?.();
  };
  const collect = useMutation({ mutationFn: markSpecimenCollected, onSuccess: done });
  const review = useMutation({
    mutationFn: () => reviewLabResults(reviewing!.id, comment.trim() || null),
    onSuccess: done,
  });
  const cancel = useMutation({
    mutationFn: (order: LabOrder) => cancelLabOrder(order.id, 'Cancelled by the requesting doctor'),
    onSuccess: done,
  });

  if (orders.length === 0) return <p className="muted">{emptyText}</p>;
  return (
    <>
      <ul className="plain-list" aria-label="Laboratory tests">
        {orders.map((order) => (
          <li key={order.id} className="lab-order">
            <div>
              <strong>{order.panel_name}</strong>{' '}
              {order.priority === 'urgent' && <Tag value="Urgent" severity="warning" />}{' '}
              {order.has_critical_result && <Tag value="Critical result" severity="danger" />}{' '}
              <Tag value={labOrderState(order)} severity="secondary" />
            </div>
            <div className="muted small">
              Requested {formatDateTime(order.ordered_at, timeZone)} by {order.ordered_by}
              {order.clinical_details && ` · ${order.clinical_details}`}
              {order.cancel_reason && ` · ${order.cancel_reason}`}
            </div>
            {order.results.length > 0 && <LabResultTable order={order} />}
            {order.review_comment && (
              <p className="small">
                <strong>Review:</strong> {order.review_comment}
              </p>
            )}
            <div className="row-actions">
              {canRecord && order.status === 'ordered' && (
                <Button
                  label="Sample taken"
                  size="small"
                  text
                  aria-label={`Sample taken for ${order.panel_name}`}
                  loading={collect.isPending}
                  onClick={() => collect.mutate(order.id)}
                />
              )}
              {canRecord && (order.status === 'ordered' || order.status === 'collected') && (
                <Button
                  label="Enter results"
                  size="small"
                  outlined
                  aria-label={`Enter ${order.panel_name} results`}
                  onClick={() => setEntering(order)}
                />
              )}
              {canReview && order.status === 'resulted' && !order.reviewed_at && (
                <Button
                  label="Review"
                  size="small"
                  severity="success"
                  aria-label={`Review ${order.panel_name} results`}
                  onClick={() => {
                    setComment('');
                    setReviewing(order);
                  }}
                />
              )}
              {canReview && (order.status === 'ordered' || order.status === 'collected') && (
                <Button
                  label="Cancel request"
                  size="small"
                  text
                  severity="danger"
                  aria-label={`Cancel ${order.panel_name}`}
                  loading={cancel.isPending}
                  onClick={() => cancel.mutate(order)}
                />
              )}
            </div>
          </li>
        ))}
      </ul>
      {(collect.isError || cancel.isError) && (
        <Message severity="error" text={errorMessage(collect.error ?? cancel.error)} />
      )}
      <LabResultsDialog order={entering} onHide={() => setEntering(null)} onSaved={done} />
      <Dialog
        header={reviewing ? `Review ${reviewing.panel_name}` : ''}
        visible={reviewing !== null}
        onHide={() => setReviewing(null)}
        style={{ width: 'min(34rem, 96vw)' }}
        footer={
          <div className="form-actions">
            <Button label="Cancel" text onClick={() => setReviewing(null)} />
            <Button
              label="Mark as reviewed"
              icon="pi pi-check"
              severity="success"
              loading={review.isPending}
              onClick={() => review.mutate()}
            />
          </div>
        }
      >
        <div className="stack">
          {reviewing && <LabResultTable order={reviewing} />}
          <label htmlFor="lab-review-comment">Comment for the patient (optional)</label>
          <InputTextarea
            id="lab-review-comment"
            rows={2}
            autoResize
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <p className="muted small">
            The patient sees these results, and your comment, once you mark them as reviewed.
          </p>
          {review.isError && <Message severity="error" text={errorMessage(review.error)} />}
        </div>
      </Dialog>
    </>
  );
}
