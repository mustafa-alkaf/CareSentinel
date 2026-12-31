import { Message } from 'primereact/message';
import { ALERT_LABEL, alertSeverity } from '../labels';
import type { PrescriptionAlert } from '../types';

/** Prescribing alerts, most severe first, each with its advice. */
export function AlertList({ alerts }: { alerts: PrescriptionAlert[] }) {
  return (
    <ul className="alert-list" aria-label="Prescribing alerts">
      {alerts.map((alert, index) => (
        <li key={`${alert.rule}-${index}`}>
          <Message
            severity={alertSeverity(alert.severity)}
            content={
              <div>
                <strong>{ALERT_LABEL[alert.severity]}:</strong> {alert.message}
                {alert.advice && <div className="small">{alert.advice}</div>}
              </div>
            }
          />
        </li>
      ))}
    </ul>
  );
}
