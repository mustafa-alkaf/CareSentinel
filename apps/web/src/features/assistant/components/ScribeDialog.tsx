/**
 * Rough consultation notes, organised into a draft SOAP note for the doctor to edit and sign.
 *
 * Nothing here is saved by the assistant. The draft is put into the doctor's own note editor only
 * when they press the button, and it fills empty sections only — whatever they have already
 * written is theirs and is left alone. The note becomes the record when it is signed, and the
 * signature is the doctor's ([ADR 0009](../../../../../docs/adr/0009-clinical-record-is-append-only.md)).
 */
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Dialog } from 'primereact/dialog';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { useState } from 'react';
import { errorMessage } from '../../../services/api';
import { NOTE_SECTIONS } from '../../record/labels';
import type { NoteInput } from '../../record/types';
import { draftNote } from '../api';
import { SCRIBE_WITHHELD_LABEL, reasonText } from '../labels';
import { InventedNumbers, ProvenanceLine, Warnings } from './Grounding';

export function ScribeDialog({
  encounterId,
  visible,
  onHide,
  onUse,
}: {
  encounterId: string;
  visible: boolean;
  onHide: () => void;
  /** Hands the four sections to the doctor's draft editor. Nothing is saved until they save it. */
  onUse: (values: NoteInput) => void;
}) {
  const [notes, setNotes] = useState('');
  const draft = useMutation({ mutationFn: (text: string) => draftNote(encounterId, text) });
  const result = draft.data;

  const close = () => {
    draft.reset();
    onHide();
  };

  return (
    <Dialog
      header="Draft a note from your notes"
      visible={visible}
      onHide={close}
      style={{ width: 'min(46rem, 95vw)' }}
    >
      <div className="stack">
        <label htmlFor="scribe-notes">Your notes, in your own shorthand</label>
        <InputTextarea
          id="scribe-notes"
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
          rows={4}
          autoResize
          maxLength={6000}
          placeholder="cough 3/7, no fever, chest clear, prob viral, fluids and review if worse"
        />
        <div className="row-actions">
          <Button
            label="Organise into a draft"
            icon="pi pi-sparkles"
            size="small"
            loading={draft.isPending}
            disabled={notes.trim().length < 3}
            onClick={() => draft.mutate(notes.trim())}
          />
        </div>
        {draft.isError && <Message severity="error" text={errorMessage(draft.error)} />}

        {result && (
          <section className="stack" aria-label="Draft note">
            <div className="toolbar">
              <Tag
                value={result.written_by_model ? 'Draft, not saved' : 'Your notes, unchanged'}
                severity={result.written_by_model ? 'info' : 'warning'}
              />
            </div>

            {result.withheld && (
              <Message severity="warn" text={reasonText(SCRIBE_WITHHELD_LABEL, result.withheld)} />
            )}
            <InventedNumbers numbers={result.invented_numbers} />
            <Warnings warnings={result.warnings} />

            <dl className="soap">
              {NOTE_SECTIONS.map((section) =>
                result[section.key] ? (
                  <div key={section.key}>
                    <dt>{section.label}</dt>
                    <dd>{result[section.key]}</dd>
                  </div>
                ) : null,
              )}
            </dl>

            {result.codes.length > 0 && (
              <>
                <h3 className="card-heading">Possible diagnosis codes</h3>
                <ul className="plain-list">
                  {result.codes.map((code) => (
                    <li key={code.code}>
                      <span className="code">{code.code}</span>
                      {code.description}
                      {!code.billable && <Tag value="Not billable" severity="warning" />}
                    </li>
                  ))}
                </ul>
                <p className="muted small">
                  Looked up in the ICD-10-CM table and shown with the table’s wording, not the
                  model’s. Adding one to the record is a separate, deliberate step.
                </p>
              </>
            )}
            {result.rejected_codes.length > 0 && (
              <p className="muted small">
                Suggested and dropped, because they are not billable codes in this release:{' '}
                {result.rejected_codes.join(', ')}.
              </p>
            )}

            {result.observations && (
              <p className="muted small">
                Written with this visit’s observations in view: {result.observations}
              </p>
            )}
            <ProvenanceLine source={result} />

            <div className="row-actions">
              <Button
                label="Put into my draft note"
                icon="pi pi-arrow-right"
                size="small"
                onClick={() => {
                  onUse({
                    subjective: result.subjective,
                    objective: result.objective,
                    assessment: result.assessment,
                    plan: result.plan,
                  });
                  close();
                }}
              />
              <Button label="Discard" size="small" text onClick={close} />
            </div>
            <p className="muted small">
              This fills only the sections you have not written yet, and saves nothing. You edit and
              sign the note yourself.
            </p>
          </section>
        )}
      </div>
    </Dialog>
  );
}
