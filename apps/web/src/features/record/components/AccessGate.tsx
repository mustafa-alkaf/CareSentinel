import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import { errorMessage } from '../../../services/api';
import { formatDateTime } from '../../clinic/time';
import { getAccess, requestEmergencyAccess } from '../api';

const MIN_REASON = 15;

type Props = { patientId: string; timeZone: string; children: ReactNode };

/**
 * Shows the clinical record only to clinicians caring for the patient. Other doctors and
 * nurses can "break the glass" with a written reason; the access is logged and time-limited.
 */
export function AccessGate({ patientId, timeZone, children }: Props) {
  const queryClient = useQueryClient();
  const [reason, setReason] = useState('');
  const access = useQuery({ queryKey: ['access', patientId], queryFn: () => getAccess(patientId) });
  const request = useMutation({
    mutationFn: () => requestEmergencyAccess(patientId, reason),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['access', patientId] }),
  });

  if (access.isLoading) return <ProgressSpinner aria-label="Checking access" />;
  if (access.isError) return <Message severity="error" text={errorMessage(access.error)} />;
  const decision = access.data!;
  if (decision.basis === 'treating') return <>{children}</>;
  if (decision.basis === 'emergency') {
    return (
      <>
        <Message
          severity="warn"
          text={`Emergency access until ${formatDateTime(decision.emergency_expires_at!, timeZone)}. Your reason and every record you open are logged for review.`}
        />
        {children}
      </>
    );
  }
  if (!decision.can_request_emergency) {
    return (
      <Message
        severity="info"
        text="Clinical records are only available to the doctors and nurses caring for this patient."
      />
    );
  }
  return (
    <div className="break-glass">
      <Message
        severity="warn"
        text="You are not caring for this patient. You can request emergency access for 4 hours. The clinic administrator reviews every request."
      />
      <label htmlFor="emergency-reason">Why do you need this record now?</label>
      <InputTextarea
        id="emergency-reason"
        rows={3}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder="For example: covering for Dr Okafor, patient re-attended with chest pain"
      />
      <div className="row-actions">
        <Button
          label="Request emergency access"
          icon="pi pi-lock-open"
          severity="danger"
          disabled={reason.trim().length < MIN_REASON}
          loading={request.isPending}
          onClick={() => request.mutate()}
        />
        <span className="muted small">At least {MIN_REASON} characters.</span>
      </div>
      {request.isError && <Message severity="error" text={errorMessage(request.error)} />}
    </div>
  );
}
