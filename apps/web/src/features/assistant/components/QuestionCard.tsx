/**
 * One question, asked in the words the rule was reviewed with.
 *
 * The wording is not editable and is not regenerated: the model neither chooses nor words a
 * question (ADR 0017). What this component decides is only how to collect the answer — three
 * buttons for something the person knows, a number field for something somebody measured.
 */
import { useState } from 'react';
import { Button } from 'primereact/button';
import { InputNumber } from 'primereact/inputnumber';
import { Tag } from 'primereact/tag';
import { URGENCY_LABEL, urgencySeverity } from '../../record/labels';
import type { Answer, InterviewQuestion, Reply } from '../types';

export function QuestionCard({
  question,
  asked,
  remaining,
  busy,
  onAnswer,
}: {
  question: InterviewQuestion;
  asked: number;
  remaining: number;
  busy: boolean;
  onAnswer: (reply: Reply) => void;
}) {
  const [value, setValue] = useState<number | null>(null);
  const measured = question.kind === 'observation';

  const answer = (given: Answer) => {
    setValue(null);
    onAnswer({ key: question.key, answer: given });
  };

  return (
    <section className="interview-question" aria-labelledby="interview-question-text">
      <div className="toolbar">
        <Tag value={`Question ${asked + 1}`} severity="info" />
        <Tag value={URGENCY_LABEL[question.level]} severity={urgencySeverity(question.level)} />
        <span className="muted small">
          {remaining} {remaining === 1 ? 'question' : 'questions'} left at most
        </span>
      </div>

      <h2 className="card-heading" id="interview-question-text">
        {question.text}
      </h2>

      {measured ? (
        <form
          className="inline-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (value === null) return;
            onAnswer({ key: question.key, value });
            setValue(null);
          }}
        >
          <label className="sr-only" htmlFor="measurement">
            {question.text}
          </label>
          <InputNumber
            inputId="measurement"
            value={value}
            onValueChange={(event) => setValue(event.value ?? null)}
            minFractionDigits={0}
            maxFractionDigits={1}
            autoFocus
          />
          <Button type="submit" label="Record" loading={busy} disabled={value === null} />
          <Button
            type="button"
            label="Not measured"
            severity="secondary"
            outlined
            disabled={busy}
            onClick={() => answer('unsure')}
          />
        </form>
      ) : (
        <div className="actions">
          <Button label="Yes" icon="pi pi-check" loading={busy} onClick={() => answer('yes')} />
          <Button
            label="No"
            icon="pi pi-times"
            severity="secondary"
            disabled={busy}
            onClick={() => answer('no')}
          />
          <Button
            label="Not sure"
            severity="secondary"
            outlined
            disabled={busy}
            onClick={() => answer('unsure')}
          />
        </div>
      )}

      <p className="muted small">
        Asked because of {question.rule_ids.length === 1 ? 'rule' : 'rules'}{' '}
        {question.rule_ids.join(', ')}.
      </p>
    </section>
  );
}
