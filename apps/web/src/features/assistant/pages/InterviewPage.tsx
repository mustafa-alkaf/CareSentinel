/**
 * The adaptive symptom interview, one question at a time.
 *
 * The transcript lives here, in this component, and is sent whole on every turn: the server keeps
 * no interview, so leaving the page throws the answers away rather than leaving them in a table
 * somewhere. Reloading therefore starts again, which is the intended trade.
 */
import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Checkbox } from 'primereact/checkbox';
import { InputNumber } from 'primereact/inputnumber';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { Panel } from 'primereact/panel';
import { SelectButton } from 'primereact/selectbutton';
import { Tag } from 'primereact/tag';
import { errorMessage } from '../../../services/api';
import { useSession } from '../../../auth/useSession';
import { RedFlagPanel } from '../../record/components/RedFlagPanel';
import { decide, takeTurn } from '../api';
import { STOP_REASON_LABEL } from '../labels';
import { QuestionCard } from '../components/QuestionCard';
import { TriageDecision } from '../components/TriageDecision';
import type { Audience, Extraction, InterviewTurn, Reply, Triage } from '../types';

/** One anonymous session identifier, shared with the one-shot symptom checker. */
function sessionId(): string {
  const key = 'healthcare-anonymous-session';
  let value = localStorage.getItem(key);
  if (!value) {
    value = crypto.randomUUID();
    localStorage.setItem(key, value);
  }
  return value;
}

const AUDIENCES: { label: string; value: Audience }[] = [
  { label: 'The patient answers', value: 'patient' },
  { label: 'I am taking the history', value: 'clinician' },
];

export default function InterviewPage() {
  const { roles } = useSession();
  const clinician = roles.includes('doctor') || roles.includes('nurse');

  const [complaint, setComplaint] = useState('');
  const [age, setAge] = useState<number | null>(null);
  const [audience, setAudience] = useState<Audience>('patient');
  const [acknowledged, setAcknowledged] = useState(false);
  const [started, setStarted] = useState(false);
  const [replies, setReplies] = useState<Reply[]>([]);
  const [turn, setTurn] = useState<InterviewTurn | null>(null);
  const [triage, setTriage] = useState<Triage | null>(null);

  /** Read once, then handed back on every later turn so it cannot change mid-interview. */
  const readBack = (extraction: Extraction) => ({
    present: extraction.present,
    denied: extraction.denied,
  });

  const transcript = (given: Reply[]) => ({
    complaint,
    age_years: age,
    audience,
    ...(turn ? { extraction: readBack(turn.extraction) } : {}),
    replies: given,
  });

  const asking = useMutation({
    mutationFn: (given: Reply[]) => takeTurn(transcript(given)),
    onSuccess: (next, given) => {
      setReplies(given);
      setTurn(next);
      setStarted(true);
    },
  });

  const deciding = useMutation({
    mutationFn: () =>
      decide({
        ...transcript(replies),
        session_identifier: sessionId(),
        source: 'web',
        disclaimer_acknowledged: true,
      }),
    onSuccess: setTriage,
  });

  const restart = () => {
    setStarted(false);
    setReplies([]);
    setTurn(null);
    setTriage(null);
    asking.reset();
    deciding.reset();
  };

  const busy = asking.isPending || deciding.isPending;
  /** A patient does not need the rule engine's running commentary; a clinician does. */
  const showFlags =
    turn !== null &&
    (audience === 'clinician' ||
      turn.red_flags.fired.length > 0 ||
      turn.red_flags.level === 'urgent' ||
      turn.red_flags.level === 'emergency');

  if (triage) {
    return (
      <>
        <div className="page-heading">
          <h1>Your result</h1>
          <Tag value="Not a diagnosis" severity="warning" />
        </div>
        <TriageDecision triage={triage} />
        <div className="actions">
          <Button label="Start another interview" icon="pi pi-refresh" onClick={restart} />
        </div>
      </>
    );
  }

  return (
    <>
      <div className="page-heading">
        <h1>Guided symptom interview</h1>
        <Tag value="Not a diagnosis" severity="warning" />
      </div>

      {!started && (
        <>
          <Message
            severity="warn"
            text="This asks the questions the clinic's red-flag rules need, decides how soon you should be seen, and does not diagnose. If you feel very unwell now, seek emergency care rather than finishing this."
          />
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (!acknowledged) return;
              asking.mutate([]);
            }}
          >
            <label htmlFor="complaint">What is the problem, in your own words?</label>
            <InputTextarea
              id="complaint"
              value={complaint}
              onChange={(event) => setComplaint(event.target.value)}
              rows={4}
              autoResize
              maxLength={2000}
              placeholder="For example: I have had a cough and a fever since Tuesday and I am short of breath going upstairs."
            />
            <p className="muted small">
              What you write here is read for symptoms the rules know; anything else in it is
              ignored and nothing of it is stored.
            </p>

            <label htmlFor="age">Age in years (optional)</label>
            <InputNumber
              inputId="age"
              value={age}
              onValueChange={(event) => setAge(event.value ?? null)}
              min={0}
              max={130}
            />
            <p className="muted small">
              Some rules only apply at certain ages, and without an age those rules stay undecided.
            </p>

            {clinician && (
              <>
                <label htmlFor="audience">Who is answering?</label>
                <SelectButton
                  id="audience"
                  value={audience}
                  options={AUDIENCES}
                  onChange={(event) => event.value && setAudience(event.value as Audience)}
                  allowEmpty={false}
                />
                <p className="muted small">
                  Taking the history yourself adds the measured questions — respiratory rate, blood
                  pressure, oxygen saturation — which nobody should answer from memory.
                </p>
              </>
            )}

            <div className="ack">
              <Checkbox
                inputId="ack"
                checked={acknowledged}
                onChange={(event) => setAcknowledged(Boolean(event.checked))}
              />
              <label htmlFor="ack">
                I understand this is not a diagnosis and does not replace seeing a clinician.
              </label>
            </div>

            {asking.isError && <Message severity="error" text={errorMessage(asking.error)} />}

            <div className="actions">
              <Button
                type="submit"
                label="Start the interview"
                icon="pi pi-comments"
                loading={asking.isPending}
                disabled={!acknowledged}
              />
            </div>
          </form>
        </>
      )}

      {turn && (
        <div className="stack">
          {turn.preamble && <Message severity="info" text={turn.preamble} />}

          {turn.question && (
            <QuestionCard
              key={turn.question.key}
              question={turn.question}
              asked={turn.questions_asked}
              remaining={turn.questions_remaining}
              busy={busy}
              onAnswer={(reply) => asking.mutate([...replies, reply])}
            />
          )}

          {turn.finished && (
            <section className="stack" aria-labelledby="finished-heading">
              <h2 className="card-heading" id="finished-heading">
                {turn.questions_asked === 0
                  ? 'There was nothing to ask'
                  : `${turn.questions_asked} ${turn.questions_asked === 1 ? 'question' : 'questions'} answered`}
              </h2>
              {turn.stop_reason && (
                <Message
                  severity={turn.stop_reason === 'emergency' ? 'error' : 'info'}
                  text={STOP_REASON_LABEL[turn.stop_reason]}
                />
              )}
              {!turn.history_is_complete && turn.stop_reason !== 'emergency' && (
                <Message
                  severity="warn"
                  text="Not every question was asked, so the result can only be too cautious, never too reassuring."
                />
              )}
              {deciding.isError && <Message severity="error" text={errorMessage(deciding.error)} />}
              <div className="actions">
                <Button
                  label="See the result"
                  icon="pi pi-check-circle"
                  loading={deciding.isPending}
                  onClick={() => deciding.mutate()}
                />
                <Button
                  label="Start again"
                  severity="secondary"
                  outlined
                  disabled={busy}
                  onClick={restart}
                />
              </div>
            </section>
          )}

          {asking.isError && <Message severity="error" text={errorMessage(asking.error)} />}

          {showFlags && <RedFlagPanel flags={turn.red_flags} />}

          <Panel header="What was read from what you said" toggleable collapsed>
            <dl className="details">
              <dt>Reported</dt>
              <dd>{turn.extraction.present.join(', ') || 'Nothing'}</dd>
              <dt>Ruled out</dt>
              <dd>{turn.extraction.denied.join(', ') || 'Nothing'}</dd>
              {turn.extraction.unrecognised.length > 0 && (
                <>
                  <dt>Not in the vocabulary</dt>
                  <dd>{turn.extraction.unrecognised.join(', ')}</dd>
                </>
              )}
              {turn.extraction.contradictory.length > 0 && (
                <>
                  <dt>Said both ways, so asked</dt>
                  <dd>{turn.extraction.contradictory.join(', ')}</dd>
                </>
              )}
            </dl>
            {turn.cannot_ask.length > 0 && (
              <>
                <p className="muted small">
                  Open questions this interview cannot put to you, left undecided rather than
                  guessed at:
                </p>
                <ul className="plain-list">
                  {turn.cannot_ask.map((question) => (
                    <li key={question.key} className="muted small">
                      {question.text}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Panel>

          {turn.notice && <p className="muted small">{turn.notice}</p>}
        </div>
      )}
    </>
  );
}
