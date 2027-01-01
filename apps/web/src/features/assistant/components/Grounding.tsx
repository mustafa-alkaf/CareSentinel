/**
 * The parts every grounded answer is shown with: its warnings, its sources and who wrote it.
 *
 * All four assistant features — triage explanation, pre-visit note, copilot answer, scribe draft —
 * return the same grounding fields, so they are rendered by the same components here. That is not
 * only tidiness: it means no screen can show one of these answers with the citations left off.
 */
import { Panel } from 'primereact/panel';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { provenance } from '../labels';
import type { Fact, Passage, Retrieved } from '../types';

/** Everything the API said should be read beside the answer. Nothing is dropped. */
export function Warnings({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return null;
  return (
    <ul className="plain-list" aria-label="Warnings about this answer">
      {warnings.map((warning) => (
        <li key={warning}>
          <Message severity="warn" text={warning} />
        </li>
      ))}
    </ul>
  );
}

/** How much of the answer's wording was found in what it cites, 0 to 1. */
export function SupportTag({ support, needsReview }: { support: number; needsReview: boolean }) {
  return (
    <Tag
      value={`Support ${support.toFixed(2)}`}
      severity={needsReview ? 'warning' : 'success'}
      title="Share of the answer's own wording found in the sources it cites"
    />
  );
}

/** Reference passages, each with the citation sentence that identifies its source and version. */
export function PassageCitations({
  passages,
  header = 'Reference sources',
}: {
  passages: Passage[];
  header?: string;
}) {
  if (passages.length === 0) return null;
  return (
    <Panel header={`${header} (${passages.length})`} toggleable>
      <ol className="stack">
        {passages.map((passage) => (
          <li key={passage.reference}>
            <strong>{passage.title}</strong> <Tag value={passage.kind} severity="info" />
            <p>{passage.body}</p>
            <p className="muted small">{passage.citation}</p>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

/** The same, for passages that came back from a search and carry their scores. */
export function RetrievedCitations({
  items,
  header = 'Reference sources',
}: {
  items: Retrieved[];
  header?: string;
}) {
  if (items.length === 0) return null;
  return (
    <Panel header={`${header} (${items.length})`} toggleable>
      <ol className="stack">
        {items.map((item) => (
          <li key={item.passage.reference}>
            <strong>{item.passage.title}</strong> <Tag value={item.passage.kind} severity="info" />
            <p>{item.passage.body}</p>
            <p className="muted small">
              {item.passage.citation} · relevance {item.score.toFixed(3)} (meaning{' '}
              {item.cosine.toFixed(2)}, words {item.bm25.toFixed(2)})
            </p>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

/** Rows of this patient's record, which are authoritative about them and about nobody else. */
export function FactCitations({
  facts,
  header = 'From this record',
}: {
  facts: Fact[];
  header?: string;
}) {
  if (facts.length === 0) return null;
  return (
    <Panel header={`${header} (${facts.length})`} toggleable>
      <ol className="stack">
        {facts.map((fact) => (
          <li key={fact.reference}>
            <strong>{fact.title}</strong> <Tag value={fact.kind.replaceAll('_', ' ')} />
            <p>{fact.body}</p>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

/** Who wrote the text, how long it took, and what the reference data was at the time. */
export function ProvenanceLine({
  source,
  corpusVersion,
}: {
  source: { backend: string; model: string; duration_ms: number };
  corpusVersion?: string;
}) {
  return (
    <p className="muted small">
      {provenance(source)}
      {corpusVersion ? ` · reference data ${corpusVersion}` : ''}
    </p>
  );
}

/** Numbers in the text that appear in none of its sources. Always shown when there are any. */
export function InventedNumbers({ numbers }: { numbers: string[] }) {
  if (numbers.length === 0) return null;
  return (
    <Message
      severity="error"
      text={`Not found in any cited source: ${numbers.join(', ')}. Check before acting on this.`}
    />
  );
}
