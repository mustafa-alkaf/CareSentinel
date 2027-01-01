/**
 * The record grouped for a clinician about to see this patient, and a note about it.
 *
 * Asked for, not fetched on sight. It is a model call over somebody's record, and a screen that
 * made it on every page load would be summarising patients nobody was about to see.
 *
 * The record half — the facts the summary was written from — is shown whether or not a note
 * survived its checks, because the facts are the useful part and the sentences are the rendering.
 */
import { useQuery } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import { Tag } from 'primereact/tag';
import { useState } from 'react';
import { errorMessage } from '../../../services/api';
import { getPreVisit } from '../api';
import { UNUSABLE_LABEL, reasonText } from '../labels';
import { FactCitations, InventedNumbers, ProvenanceLine, SupportTag, Warnings } from './Grounding';

export function PreVisitPanel({ patientId }: { patientId: string }) {
  const [asked, setAsked] = useState(false);
  const summary = useQuery({
    queryKey: ['pre-visit', patientId],
    queryFn: () => getPreVisit(patientId),
    enabled: asked,
    retry: false,
    staleTime: 5 * 60 * 1000,
  });

  if (!asked) {
    return (
      <div className="stack">
        <p className="muted small">
          Groups this record — red flags, allergies, abnormal results, medicines, problems, recent
          visits — and writes four sentences about it, every one of them checked against the rows it
          cites.
        </p>
        <Button
          label="Prepare for this visit"
          icon="pi pi-sparkles"
          size="small"
          outlined
          onClick={() => setAsked(true)}
        />
      </div>
    );
  }

  if (summary.isLoading) return <ProgressSpinner aria-label="Reading the record" />;
  if (summary.isError)
    return (
      <div className="stack">
        <Message severity="error" text={errorMessage(summary.error)} />
        <Button label="Try again" size="small" text onClick={() => summary.refetch()} />
      </div>
    );

  const note = summary.data!;
  return (
    <div className="stack">
      <div className="toolbar">
        <Tag
          value={note.written_by_model ? 'Written by a local model' : 'No model wrote this'}
          severity={note.written_by_model ? 'info' : 'warning'}
        />
        {note.written_by_model && (
          <SupportTag support={note.support} needsReview={note.needs_review} />
        )}
      </div>

      {note.note ? (
        <p className="assistant-answer">{note.note}</p>
      ) : (
        <Message
          severity="info"
          text={
            note.unusable
              ? reasonText(UNUSABLE_LABEL, note.unusable)
              : 'No summary was written. The record below is what it would have been written from.'
          }
        />
      )}

      <InventedNumbers numbers={note.invented_numbers} />
      <Warnings warnings={note.warnings} />
      <FactCitations facts={note.citations} header="Records the summary cites" />
      <FactCitations facts={note.shown} header="Everything it was shown" />
      <ProvenanceLine source={note} />
    </div>
  );
}
