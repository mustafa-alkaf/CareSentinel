import { Button } from 'primereact/button';
import { Message } from 'primereact/message';
import { useNavigate } from 'react-router-dom';
import type { FollowUpQuestion } from '../types';

/**
 * What the app shows when the findings given are consistent with too much to narrow down.
 *
 * The earlier model could not say this: one symptom still produced a confident label, which is how
 * a fever came back as a fungal infection. Refusing is only an improvement if it leads somewhere,
 * so the questions that would separate the leaders fastest are listed, and answering them starts a
 * new assessment with the findings already entered.
 */
export function NotEnoughInformation({
  notice,
  questions,
  symptoms,
}: {
  notice: string;
  questions: FollowUpQuestion[];
  symptoms: string[];
}) {
  const nav = useNavigate();
  return (
    <section className="not-enough">
      <Message
        severity="info"
        text={notice || 'The symptoms given are consistent with too many conditions to rank them.'}
      />
      {questions.length > 0 && (
        <>
          <h2>Answering any of these would narrow it down</h2>
          <ul className="follow-ups">
            {questions.map((question) => (
              <li key={question.id}>{question.question}</li>
            ))}
          </ul>
          <Button
            label="Add more symptoms"
            icon="pi pi-arrow-right"
            onClick={() => nav('/symptom-assessment', { state: { symptoms } })}
          />
        </>
      )}
    </section>
  );
}
