/**
 * One question about one patient, answered from their record and the reference data at once.
 *
 * The two kinds of source are shown separately and labelled, because they mean different things:
 * a row of this record is authoritative about this patient and about nobody else, and a reference
 * passage is the reverse. An answer resting on the record is marked as such — it is the case where
 * reading the rows before acting matters most.
 */
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { useState } from 'react';
import { errorMessage } from '../../../services/api';
import { askAboutPatient } from '../api';
import { UNANSWERED_LABEL, reasonText } from '../labels';
import {
  FactCitations,
  InventedNumbers,
  ProvenanceLine,
  RetrievedCitations,
  SupportTag,
  Warnings,
} from './Grounding';

const EXAMPLES = [
  'Is anything they take now a problem with ibuprofen?',
  'What did the last blood tests show?',
  'Has anything been recorded that would change the dose?',
];

export function CopilotPanel({ patientId }: { patientId: string }) {
  const [question, setQuestion] = useState('');
  const ask = useMutation({
    mutationFn: (asked: string) => askAboutPatient(patientId, asked),
  });
  const answer = ask.data;

  return (
    <div className="stack">
      <form
        className="stack"
        onSubmit={(event) => {
          event.preventDefault();
          if (question.trim().length >= 3) ask.mutate(question.trim());
        }}
      >
        <label htmlFor="copilot-question">Ask about this patient</label>
        <InputTextarea
          id="copilot-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          rows={2}
          autoResize
          maxLength={600}
          placeholder={EXAMPLES[0]}
        />
        <div className="row-actions">
          <Button
            type="submit"
            label="Ask"
            icon="pi pi-send"
            size="small"
            loading={ask.isPending}
            disabled={question.trim().length < 3}
          />
          {ask.data && (
            <Button
              type="button"
              label="Clear"
              size="small"
              text
              onClick={() => {
                setQuestion('');
                ask.reset();
              }}
            />
          )}
        </div>
      </form>

      {ask.isError && <Message severity="error" text={errorMessage(ask.error)} />}

      {answer && (
        <section className="stack" aria-label="Answer">
          <div className="toolbar">
            <Tag
              value={answer.answered ? 'Answered from the sources below' : 'Not answered'}
              severity={answer.answered ? 'info' : 'warning'}
            />
            {answer.answered && (
              <SupportTag support={answer.support} needsReview={answer.needs_review} />
            )}
            {answer.record.length > 0 && <Tag value="Rests on this record" severity="warning" />}
          </div>

          {answer.answered ? (
            <p className="assistant-answer">{answer.answer}</p>
          ) : (
            <Message
              severity="info"
              text={
                answer.unanswered
                  ? reasonText(UNANSWERED_LABEL, answer.unanswered)
                  : 'No answer was given.'
              }
            />
          )}

          <InventedNumbers numbers={answer.unsupported_numbers} />
          <Warnings warnings={answer.warnings} />
          <FactCitations facts={answer.record} header="From this record" />
          <RetrievedCitations items={answer.reference} header="From the reference data" />
          <ProvenanceLine source={answer} />
          <p className="muted small">
            Nothing here is a prescription or a diagnosis, and nothing it says has been written to
            the record.
          </p>
        </section>
      )}

      {!answer && !ask.isPending && (
        <ul className="plain-list">
          {EXAMPLES.slice(1).map((example) => (
            <li key={example}>
              <Button label={example} size="small" text onClick={() => setQuestion(example)} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
