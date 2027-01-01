import type { DifferentialItem } from '../types';

/**
 * The ranked differential, as one bar per candidate.
 *
 * This is one series of magnitudes, so it takes one hue and no legend, and every value and name is
 * permanently visible rather than waiting behind a hover — which also makes the list its own table
 * view. The probabilities are a posterior over the conditions the knowledge base holds, so they sum
 * to one across *those* and not across medicine; the note under the list says so, because a number
 * like 0.42 reads as a confidence unless it is told what it is a fraction of.
 */
export function Differential({ items }: { items: DifferentialItem[] }) {
  if (items.length === 0) return null;
  const top = Math.max(...items.map((item) => item.probability), 0.01);
  return (
    <div className="viz differential">
      <ol className="differential-list">
        {items.map((item) => (
          <li key={item.condition} className="differential-row">
            <div className="differential-head">
              <span className="differential-rank" aria-hidden="true">
                {item.rank}
              </span>
              <span className="differential-name">{item.condition}</span>
              {item.icd10 && <span className="differential-code">ICD-10 {item.icd10}</span>}
              <span className="differential-value">{(item.probability * 100).toFixed(0)}%</span>
            </div>
            <div
              className="differential-track"
              role="img"
              aria-label={`${item.condition}: ${(item.probability * 100).toFixed(0)} percent of the ranked total`}
            >
              <div
                className="differential-bar"
                style={{ width: `${Math.max((item.probability / top) * 100, 1.5)}%` }}
              />
            </div>
            {item.supported_by.length > 0 && (
              <p className="differential-why">
                <span className="muted">Supported by</span> {item.supported_by.join(', ')}
              </p>
            )}
            <p className="differential-source muted">
              Known from {item.sources.join(', ').replace(/_/g, ' ')}
            </p>
          </li>
        ))}
      </ol>
      <p className="differential-note muted">
        These shares are a posterior over the conditions in this knowledge base only, not over every
        condition that exists. A condition no source describes cannot appear here however likely it
        is.
      </p>
    </div>
  );
}
