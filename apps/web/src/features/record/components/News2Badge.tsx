import { Tag } from 'primereact/tag';
import { NEWS2_RISK_LABEL, news2Severity } from '../labels';
import type { News2Risk } from '../types';

type Props = { score: number | null; risk: News2Risk | null; note?: string | null };

export function News2Badge({ score, risk, note }: Props) {
  if (score === null || risk === null) {
    return note ? <span className="muted small">{note}</span> : null;
  }
  return (
    <Tag
      value={`NEWS2 ${score} · ${NEWS2_RISK_LABEL[risk]}`}
      severity={news2Severity(risk)}
      icon={risk === 'high' || risk === 'medium' ? 'pi pi-exclamation-circle' : undefined}
      aria-label={`NEWS2 score ${score}, ${NEWS2_RISK_LABEL[risk]} risk`}
    />
  );
}
