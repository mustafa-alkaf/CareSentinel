import { Panel } from 'primereact/panel';
import { Tag } from 'primereact/tag';
import { URGENCY_LABEL, urgencySeverity } from '../labels';
import type { RedFlags } from '../types';

/**
 * What the red-flag rules make of the observations recorded in this visit.
 *
 * The rules see the measurements and the level of consciousness, not the history, so everything
 * resting on a symptom stays undecided. That is the useful half: the questions are what the
 * clinician still has to ask, most urgent first.
 */
export function RedFlagPanel({ flags }: { flags: RedFlags | null }) {
  if (!flags) return null;
  const raised = flags.level === 'emergency' || flags.level === 'urgent';

  return (
    <section
      aria-labelledby="red-flags-heading"
      className={`red-flags ${raised ? 'red-flags--raised' : 'red-flags--quiet'}`}
      {...(flags.level === 'emergency' ? { role: 'alert' } : {})}
    >
      <div className="red-flags__head">
        <i className={raised ? 'pi pi-exclamation-triangle' : 'pi pi-check-circle'} aria-hidden />
        <h2 className="card-heading" id="red-flags-heading">
          Red flags
        </h2>
        {flags.level && (
          <Tag value={URGENCY_LABEL[flags.level]} severity={urgencySeverity(flags.level)} />
        )}
        <span>{flags.summary}</span>
      </div>

      {flags.fired.length > 0 && (
        <ul className="plain-list">
          {flags.fired.map((rule) => (
            <li key={rule.id}>
              <strong>{rule.title}</strong>{' '}
              <Tag value={URGENCY_LABEL[rule.level]} severity={urgencySeverity(rule.level)} />
              <div>{rule.advice}</div>
              <div className="muted small">
                {rule.rationale} ({rule.source})
              </div>
            </li>
          ))}
        </ul>
      )}

      {flags.questions.length > 0 && (
        <Panel header={`Still to ask (${flags.questions.length})`} toggleable collapsed>
          <ol className="stack">
            {flags.questions.map((question) => (
              <li key={question.key}>
                {question.text}{' '}
                <Tag
                  value={URGENCY_LABEL[question.level]}
                  severity={urgencySeverity(question.level)}
                />
              </li>
            ))}
          </ol>
          {flags.unanswered.length > 0 && (
            <p className="muted small">
              {flags.unanswered.length === 1
                ? 'One rule cannot be ruled out until these are answered: '
                : `${flags.unanswered.length} rules cannot be ruled out until these are answered: `}
              {flags.unanswered.map((rule) => rule.title).join('; ')}.
            </p>
          )}
        </Panel>
      )}

      <p className="muted small">
        Rules {flags.ruleset_version}. {flags.notice}
      </p>
    </section>
  );
}
