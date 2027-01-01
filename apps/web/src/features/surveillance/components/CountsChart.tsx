import { useId, useMemo, useState } from 'react';
import type { CountPoint, Interval } from '../types';

/**
 * The series, as bars, with the two things a surveillance chart must not blur.
 *
 * A withheld count is drawn as a hatched full-height column, not as a missing bar: "nobody came"
 * and "we are not saying" look identical once a zero-height bar stands for both, and telling them
 * apart is the whole point of publishing the reason beside the blank.
 *
 * An alarm is a marker above the bar *and* a label in the tooltip and the table view, never the
 * colour alone.
 */

const HEIGHT = 200;
const TOP = 16;
const BOTTOM = 28;
const LEFT = 36;
const RIGHT = 8;
const GAP = 2;

export interface ChartPoint extends CountPoint {
  /** A detector alarmed on this bucket. */
  alarm: boolean;
}

function ticks(top: number): number[] {
  const step = Math.max(1, Math.ceil(top / 4));
  const out: number[] = [];
  for (let value = 0; value <= top; value += step) out.push(value);
  return out;
}

function label(starting: string, interval: Interval): string {
  const day = new Date(`${starting}T00:00:00`);
  const text = day.toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
  return interval === 'week' ? `week of ${text}` : text;
}

export function CountsChart({
  points,
  interval,
  syndrome,
}: {
  points: ChartPoint[];
  interval: Interval;
  syndrome: string;
}) {
  const hatch = useId().replace(/:/g, '');
  const [hovered, setHovered] = useState<number | null>(null);

  const { top, width, band } = useMemo(() => {
    const highest = points.reduce((most, point) => Math.max(most, point.total.value ?? 0), 0);
    const step = Math.max(14, Math.min(28, Math.round(760 / Math.max(points.length, 1))));
    return {
      top: Math.max(highest, 1),
      band: step,
      width: LEFT + RIGHT + step * Math.max(points.length, 1),
    };
  }, [points]);

  if (points.length === 0) return <p className="muted">No days in this range.</p>;

  const plot = HEIGHT - TOP - BOTTOM;
  const scale = (value: number) => plot - (value / top) * plot;
  const peak = points.reduce(
    (best, point, index) =>
      (point.total.value ?? -1) > (points[best]?.total.value ?? -1) ? index : best,
    0,
  );
  const withheld = points.filter((point) => point.total.value === null).length;
  const alarms = points.filter((point) => point.alarm).length;
  const shown = hovered === null ? null : points[hovered];

  return (
    <div className="viz">
      {/*
        A group rather than an image, because each column can be focused for its own value.
        Children of `role="img"` are presentational, so a focusable column inside one is invalid
        markup that a screen reader may simply not reach — the accessibility audit reports it as
        `nested-interactive`. A labelled group is announced on entry the same way, and what it
        contains stays navigable.
      */}
      <svg
        viewBox={`0 0 ${width} ${HEIGHT}`}
        className="viz-plot"
        role="group"
        aria-label={`${syndrome}: ${points.length} ${interval === 'week' ? 'weeks' : 'days'}, ${withheld} counts withheld, ${alarms} with an alarm. Each column can be focused for its value, and the table below has every number.`}
      >
        <defs>
          <pattern
            id={hatch}
            width="6"
            height="6"
            patternTransform="rotate(45)"
            patternUnits="userSpaceOnUse"
          >
            <rect width="6" height="6" className="viz-withheld-ground" />
            <line x1="0" y1="0" x2="0" y2="6" className="viz-withheld-line" />
          </pattern>
        </defs>

        <g transform={`translate(${LEFT},${TOP})`}>
          {ticks(top).map((value) => (
            <g key={value}>
              <line
                x1="0"
                x2={width - LEFT - RIGHT}
                y1={scale(value)}
                y2={scale(value)}
                className="viz-grid"
              />
              <text x="-6" y={scale(value)} dy="0.32em" textAnchor="end" className="viz-tick">
                {value}
              </text>
            </g>
          ))}

          {points.map((point, index) => {
            const x = index * band;
            const value = point.total.value;
            const bar = value === null ? null : plot - scale(value);
            return (
              <g key={point.starting}>
                {value === null ? (
                  <rect
                    x={x + GAP / 2}
                    y={0}
                    width={band - GAP}
                    height={plot}
                    fill={`url(#${hatch})`}
                    aria-hidden="true"
                  />
                ) : (
                  <rect
                    x={x + GAP / 2}
                    y={scale(value)}
                    width={band - GAP}
                    height={Math.max(bar ?? 0, value > 0 ? 2 : 0)}
                    rx="4"
                    className="viz-bar"
                    aria-hidden="true"
                  />
                )}
                {point.alarm && (
                  <polygon
                    points={`${x + band / 2},${Math.max(scale(value ?? 0) - 12, 0)} ${x + band / 2 - 5},${Math.max(scale(value ?? 0) - 3, 9)} ${x + band / 2 + 5},${Math.max(scale(value ?? 0) - 3, 9)}`}
                    className="viz-alarm"
                    aria-hidden="true"
                  />
                )}
                <rect
                  x={x}
                  y={0}
                  width={band}
                  height={plot}
                  className="viz-hit"
                  tabIndex={0}
                  role="button"
                  aria-label={`${label(point.starting, interval)}: ${
                    value === null ? (point.total.withheld ?? 'withheld') : value
                  }${point.alarm ? ', a detector alarmed' : ''}`}
                  onMouseEnter={() => setHovered(index)}
                  onMouseLeave={() => setHovered(null)}
                  onFocus={() => setHovered(index)}
                  onBlur={() => setHovered(null)}
                />
              </g>
            );
          })}

          {points[peak]?.total.value ? (
            <text
              x={peak * band + band / 2}
              y={scale(points[peak].total.value ?? 0) - (points[peak].alarm ? 16 : 4)}
              textAnchor="middle"
              className="viz-peak"
            >
              {points[peak].total.value}
            </text>
          ) : null}

          <line x1="0" x2={width - LEFT - RIGHT} y1={plot} y2={plot} className="viz-axis" />
          <text x="0" y={plot + 18} className="viz-tick">
            {label(points[0].starting, interval)}
          </text>
          <text x={width - LEFT - RIGHT} y={plot + 18} textAnchor="end" className="viz-tick">
            {label(points[points.length - 1].starting, interval)}
          </text>
        </g>
      </svg>

      <p className="viz-readout" aria-live="polite">
        {shown ? (
          <>
            <strong>{label(shown.starting, interval)}</strong>{' '}
            {shown.total.value === null ? (
              <span className="viz-note">{shown.total.withheld}</span>
            ) : (
              <>
                {shown.total.value} presentation{shown.total.value === 1 ? '' : 's'}
              </>
            )}
            {shown.alarm && <span className="viz-note"> · a detector alarmed on this day</span>}
          </>
        ) : (
          <span className="muted">Hover or tab through the bars to read a day.</span>
        )}
      </p>

      <ul className="viz-key">
        <li>
          <span className="viz-swatch viz-swatch--bar" aria-hidden="true" /> Presentations counted
        </li>
        <li>
          <span className="viz-swatch viz-swatch--withheld" aria-hidden="true" /> Withheld — fewer
          than the publishable minimum, which is not the same as none
        </li>
        <li>
          <span className="viz-swatch viz-swatch--alarm" aria-hidden="true" /> A detector alarmed
        </li>
      </ul>
    </div>
  );
}
