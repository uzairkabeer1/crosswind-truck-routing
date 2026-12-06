import { memo, useMemo, useState } from "react";

import { formatDuration, formatMiles, formatWeekdayTime } from "../format";
import { RISK_COLORS, RISK_LABELS, RISK_LEVELS } from "../risk";
import { buildStretches, describeCheckpoint, indexAtMile, segmentEnds } from "../routeMath";
import type { RouteOption } from "../types";
import { Shield } from "./Shield";

interface Props {
  routes: RouteOption[]; // ranked, best first
  selectedId: string;
  onSelect: (routeId: string) => void;
  /** Shows (or, with null, hides) a checkpoint on the map while the pointer scrubs a lane. */
  onProbe: (routeId: string, index: number | null) => void;
}

/**
 * The routes as parallel lanes drawn to one mile scale, so length and the
 * position of rough weather can be compared at a glance.
 */
export const RouteLanes = memo(function RouteLanes({ routes, selectedId, onSelect, onProbe }: Props) {
  const longest = Math.max(...routes.map((route) => route.distance_mi));
  const fastest = Math.min(...routes.map((route) => route.duration_s));
  return (
    <ol className="lanes">
      {routes.map((route) => (
        <Lane
          key={route.id}
          route={route}
          scale={route.distance_mi / longest}
          extraSeconds={route.duration_s - fastest}
          selected={route.id === selectedId}
          onSelect={onSelect}
          onProbe={onProbe}
        />
      ))}
    </ol>
  );
});

interface LaneProps {
  route: RouteOption;
  scale: number;
  extraSeconds: number;
  selected: boolean;
  onSelect: (routeId: string) => void;
  onProbe: (routeId: string, index: number | null) => void;
}

const Lane = memo(function Lane({ route, scale, extraSeconds, selected, onSelect, onProbe }: LaneProps) {
  const stretches = useMemo(() => buildStretches(route), [route]);
  const ends = useMemo(() => segmentEnds(route), [route]);
  const [probe, setProbe] = useState<number | null>(null);

  const handleMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const fraction = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    const index = indexAtMile(ends, fraction * ends[ends.length - 1]);
    if (index !== probe) {
      setProbe(index);
      onProbe(route.id, index);
    }
  };
  const handleLeave = () => {
    setProbe(null);
    onProbe(route.id, null);
  };

  const total = ends[ends.length - 1] || 1;
  const miles = route.summary.miles_by_level;

  return (
    <li className={`lane${selected ? " is-selected" : ""}`}>
      <button type="button" className="lane__head" aria-pressed={selected} onClick={() => onSelect(route.id)}>
        <Shield letter={route.id} filled={selected} />
        <span className="lane__title">
          <b>
            {route.name}
            {route.recommended && <em>Recommended</em>}
          </b>
          <small>{route.via ? `via ${route.via}` : " "}</small>
        </span>
        <span className="lane__time">
          <b>{formatDuration(route.duration_s)}</b>
          <small>
            {formatMiles(route.distance_mi)}
            {extraSeconds >= 60 ? `, +${formatDuration(extraSeconds)}` : ", fastest"}
          </small>
        </span>
      </button>

      <div
        className="lane__ribbon"
        style={{ width: `${scale * 100}%` }}
        onPointerMove={handleMove}
        onPointerLeave={handleLeave}
        onClick={() => onSelect(route.id)}
      >
        {stretches.map((stretch) => (
          <i
            key={stretch.firstIndex}
            style={{
              flexGrow: stretch.endMile - stretch.startMile,
              background: RISK_COLORS[stretch.level],
            }}
          />
        ))}
        {probe !== null && (
          <span className="lane__cursor" style={{ left: `${(route.checkpoints[probe].mile / total) * 100}%` }} />
        )}
      </div>

      <p className="lane__foot">
        {probe !== null ? (
          describeCheckpoint(route.checkpoints[probe])
        ) : (
          <>
            {RISK_LEVELS.filter((level) => miles[level] >= 0.05).map((level) => (
              <span key={level} className="lane__share">
                <i style={{ background: RISK_COLORS[level] }} />
                {formatMiles(miles[level])} {RISK_LABELS[level]}
              </span>
            ))}
            <span className="lane__arrive">arrives {formatWeekdayTime(route.arrival)}</span>
          </>
        )}
      </p>
    </li>
  );
});
