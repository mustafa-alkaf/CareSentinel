/**
 * The triage decision, and everything needed to judge it.
 *
 * The level comes first and on its own, because the level is the answer. The explanation below it
 * is a rendering of that answer and never changes it (ADR 0018), so it is shown with the reason it
 * was withheld when a model's wording was rejected — an empty space would read as agreement.
 */
import { Message } from 'primereact/message';
import { Panel } from 'primereact/panel';
import { Tag } from 'primereact/tag';
import { URGENCY_LABEL, urgencySeverity } from '../../record/labels';
import { RedFlagPanel } from '../../record/components/RedFlagPanel';
import { WITHHELD_LABEL, reasonText } from '../labels';
import {
  InventedNumbers,
  PassageCitations,
  ProvenanceLine,
  SupportTag,
  Warnings,
} from './Grounding';
import type { Triage } from '../types';

const DECIDED_BY: Record<string, string> = {
  red_flag: 'A red-flag rule set this level.',
  model: 'The symptom model’s differential set this level.',
  abstention:
    'The symptom model named nothing it was confident about, so this is the safe default.',
  safety_net: 'A safety net raised this level above what the model alone would have given.',
  default: 'Nothing raised the level above routine.',
};

export function TriageDecision({ triage }: { triage: Triage }) {
  const urgent = triage.level === 'emergency' || triage.level === 'urgent';

  return (
    <div className="stack">
      <section
        className={`decision ${urgent ? 'decision--urgent' : 'decision--quiet'}`}
        aria-labelledby="decision-heading"
        {...(triage.level === 'emergency' ? { role: 'alert' } : {})}
      >
        <h2 className="card-heading" id="decision-heading">
          {URGENCY_LABEL[triage.level]}
        </h2>
        <p>{triage.summary}</p>
        <p className="muted small">
          {DECIDED_BY[triage.decided_by] ?? triage.decided_by}
          {triage.safety_netted && triage.decided_by !== 'safety_net'
            ? ' A safety net also applied.'
            : ''}
        </p>
      </section>

      {!triage.history_is_complete && (
        <Message
          severity="warn"
          text="The interview did not finish, so an unasked symptom cannot be taken as absent. This level can only have been too low, never too high."
        />
      )}

      <section aria-labelledby="explanation-heading">
        <div className="toolbar">
          <h2 className="card-heading" id="explanation-heading">
            What this means
          </h2>
          <Tag
            value={
              triage.explanation.written_by_model ? 'Written by a local model' : 'Reviewed wording'
            }
            severity={triage.explanation.written_by_model ? 'info' : 'success'}
          />
          <SupportTag
            support={triage.explanation.support}
            needsReview={triage.explanation.needs_review}
          />
        </div>
        <p>{triage.explanation.text}</p>
        {triage.explanation.withheld && (
          <Message severity="info" text={reasonText(WITHHELD_LABEL, triage.explanation.withheld)} />
        )}
        <InventedNumbers numbers={triage.explanation.unsupported_numbers} />
        <Warnings warnings={triage.explanation.warnings} />
        <PassageCitations passages={triage.explanation.citations} />
        <ProvenanceLine
          source={triage.explanation}
          corpusVersion={triage.explanation.corpus_version}
        />
      </section>

      {triage.red_flags && <RedFlagPanel flags={triage.red_flags} />}

      {triage.differential.length > 0 && (
        <Panel
          header={`What the symptom model considered (${triage.differential.length})`}
          toggleable
        >
          <ol className="plain-list">
            {triage.differential.map((candidate) => (
              <li key={candidate.label}>
                <strong>{candidate.label}</strong>{' '}
                <Tag value={`${Math.round(candidate.probability * 100)}%`} severity="info" />{' '}
                {candidate.urgency && (
                  <Tag
                    value={URGENCY_LABEL[candidate.urgency]}
                    severity={urgencySeverity(candidate.urgency)}
                  />
                )}
              </li>
            ))}
          </ol>
          <p className="muted small">
            These are possibilities the model weighed, not a diagnosis. The clinic’s urgency map,
            not the model’s confidence, is what can raise the level.
          </p>
        </Panel>
      )}

      {triage.abstained && (
        <Message
          severity="info"
          text="The symptom model named nothing it was confident enough to include, so this was decided without it. Not knowing is not reassurance."
        />
      )}

      {triage.unanswered.length > 0 && (
        <Panel header={`Still unanswered (${triage.unanswered.length})`} toggleable collapsed>
          <ul className="plain-list">
            {triage.unanswered.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>
          <p className="muted small">Answering these could still change this result.</p>
        </Panel>
      )}

      {triage.unmapped_symptoms.length > 0 && (
        <p className="muted small">
          Recorded but outside the symptom model’s vocabulary, so it never saw them:{' '}
          {triage.unmapped_symptoms.join(', ')}.
        </p>
      )}

      <p className="muted small">
        Rules {triage.ruleset_version}. {triage.notice}
      </p>
    </div>
  );
}
