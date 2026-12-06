import { useMemo } from "react";

import { formatWeekdayTime } from "../format";
import { LAYER_BANDS, LAYER_LABELS, RISK_COLORS, RISK_LEVELS } from "../risk";
import type { HeatmapLayer } from "../types";

interface Props {
  hours: string[];
  hour: number;
  onHour: (hour: number) => void;
  playing: boolean;
  onPlaying: (playing: boolean) => void;
  layer: HeatmapLayer;
  onLayer: (layer: HeatmapLayer) => void;
  visible: boolean;
  onVisible: (visible: boolean) => void;
  /** Hours the selected route spends on the road, drawn as a bar under the track. */
  driveHours: number;
}

const LAYERS: HeatmapLayer[] = ["risk", "wind", "rain", "snow"];
const dayName = new Intl.DateTimeFormat(undefined, { weekday: "short" });

/** Forecast scrubber for the weather heatmap: 0-48 hours after departure. */
export function Timeline(props: Props) {
  const { hours, hour, onHour, playing, onPlaying, layer, onLayer, visible, onVisible, driveHours } = props;
  const last = hours.length - 1;

  // A label wherever a new day starts, so the 48 ticks read as a calendar.
  const days = useMemo(
    () =>
      hours
        .map((iso, index) => ({ date: new Date(iso), index }))
        .filter(({ date, index }) => index > 0 && index < last && date.getHours() === 0)
        .map(({ date, index }) => ({ label: dayName.format(date), left: (index / last) * 100 })),
    [hours, last],
  );

  // One line per forecast hour, a taller one every six hours.
  const ticks = useMemo(() => {
    let minor = "";
    let major = "";
    for (let step = 0; step <= last; step++) {
      if (step % 6 === 0) major += `M${step} 0V10`;
      else minor += `M${step} 5V10`;
    }
    return { minor, major };
  }, [last]);

  return (
    <section className={`dock${visible ? "" : " is-off"}`} aria-label="Weather forecast timeline">
      <div className="dock__bar">
        <button
          type="button"
          className="dock__play"
          onClick={() => onPlaying(!playing)}
          disabled={!visible}
          aria-label={playing ? "Pause forecast" : "Play forecast"}
        >
          <svg viewBox="0 0 12 12" aria-hidden="true">
            {playing ? <path d="M2 1h3v10H2zM7 1h3v10H7z" /> : <path d="M2.5 1l8 5-8 5z" />}
          </svg>
        </button>
        <p className="dock__now" aria-live="off">
          <b>{formatWeekdayTime(hours[hour])}</b>
          <span>{hour === 0 ? "departure hour" : `+${hour} h`}</span>
        </p>

        <div className="dock__layers" role="radiogroup" aria-label="Heatmap layer">
          {LAYERS.map((option) => (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={option === layer}
              className={option === layer ? "is-on" : undefined}
              disabled={!visible}
              onClick={() => onLayer(option)}
            >
              {LAYER_LABELS[option]}
            </button>
          ))}
        </div>
        <label className="dock__toggle">
          <input type="checkbox" checked={visible} onChange={(event) => onVisible(event.target.checked)} />
          <i aria-hidden="true" />
          Heatmap
        </label>
      </div>

      <div className="dock__track">
        <div className="dock__ticks" aria-hidden="true">
          <svg viewBox={`0 0 ${last} 10`} preserveAspectRatio="none">
            <path className="dock__minor" d={ticks.minor} />
            <path d={ticks.major} />
          </svg>
          <i className="dock__drive" style={{ width: `${Math.min(1, driveHours / last) * 100}%` }} />
          <i className="dock__fill" style={{ transform: `scaleX(${hour / last})` }} />
          {days.map((day) => (
            <span key={day.left} style={{ left: `${day.left}%` }}>
              {day.label}
            </span>
          ))}
        </div>
        <input
          type="range"
          min={0}
          max={last}
          step={1}
          value={hour}
          disabled={!visible}
          aria-label="Forecast hour after departure"
          aria-valuetext={`${formatWeekdayTime(hours[hour])}, ${hour} hours after departure`}
          onChange={(event) => onHour(Number(event.target.value))}
        />
      </div>

      <ul className="dock__legend">
        {RISK_LEVELS.map((level) => (
          <li key={level}>
            <i style={{ background: RISK_COLORS[level] }} />
            {LAYER_BANDS[layer][level]}
          </li>
        ))}
        <li className="dock__drive-key">
          <i /> truck on the road
        </li>
      </ul>
    </section>
  );
}
