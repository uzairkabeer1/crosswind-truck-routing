import { memo, useMemo, useState } from "react";

import { formatWeekdayTime } from "../format";
import { LAYER_THRESHOLDS, RISK_COLORS, RISK_LABELS, bandPosition } from "../risk";
import { buildStretches, describeCheckpoint, formatRate, indexAtMile, segmentEnds } from "../routeMath";
import type { Stretch } from "../routeMath";
import type { RouteOption } from "../types";
import { RiskTag } from "./Shield";

interface Props {
  route: RouteOption;
  loadLb: number;
  onProbe: (routeId: string, index: number | null) => void;
  /** Zooms the map to a checkpoint, or to a run of them. */
  onFocus: (routeId: string, index: number, endIndex?: number) => void;
}

const DRIVER_WORDS = { wind: "wind", rain: "rain", snow: "snow" } as const;

function stretchReading(stretch: Stretch): string {
  const parts = [`wind to ${Math.round(stretch.peakWind)} mph, gusts ${Math.round(stretch.peakGust)}`];
  if (stretch.peakRain >= 0.005) parts.push(`rain to ${formatRate(stretch.peakRain)} in/hr`);
  if (stretch.peakSnow >= 0.005) parts.push(`snow to ${formatRate(stretch.peakSnow)} in/hr`);
  return parts.join(", ");
}

/** Everything about the selected route: the drive as stretches, the wind profile, every checkpoint. */
export const RouteDetail = memo(function RouteDetail({ route, loadLb, onProbe, onFocus }: Props) {
  const stretches = useMemo(() => buildStretches(route), [route]);

  return (
    <>
      <ol className="stretches">
        {stretches.map((stretch) => (
          <li key={stretch.firstIndex}>
            <button
              type="button"
              className="stretch"
              style={{ "--tone": RISK_COLORS[stretch.level] } as React.CSSProperties}
              onClick={() => onFocus(route.id, stretch.firstIndex, stretch.lastIndex)}
              title="Show this stretch on the map"
            >
              <span className="stretch__miles">
                {Math.round(stretch.startMile)}-{Math.round(stretch.endMile)}
                <small>mi</small>
              </span>
              <span className="stretch__body">
                <span className="stretch__top">
                  <RiskTag level={stretch.level} />
                  <span>
                    {formatWeekdayTime(stretch.startEta)}
                    {stretch.lastIndex > stretch.firstIndex && ` to ${formatWeekdayTime(stretch.endEta)}`}
                  </span>
                </span>
                <span className="stretch__reading">{stretchReading(stretch)}</span>
                {stretch.level > 0 && stretch.drivers.length > 0 && (
                  <span className="stretch__why">
                    Driven by {stretch.drivers.map((driver) => DRIVER_WORDS[driver]).join(" and ")}
                    {stretch.loadAdjusted && `, raised by the ${Math.round(loadLb).toLocaleString()} lb load`}
                  </span>
                )}
              </span>
            </button>
          </li>
        ))}
      </ol>

      <WindChart route={route} onProbe={onProbe} onFocus={onFocus} />

      <details className="log">
        <summary>
          All {route.checkpoints.length} checkpoints
          <svg viewBox="0 0 12 8" aria-hidden="true">
            <path d="M1 1.5l5 5 5-5" />
          </svg>
        </summary>
        <div className="log__scroll">
          <table>
            <thead>
              <tr>
                <th>Mile</th>
                <th>ETA</th>
                <th>Wind / gust</th>
                <th>Rain</th>
                <th>Snow</th>
                <th>Temp</th>
                <th>Risk</th>
              </tr>
            </thead>
            <tbody>
              {route.checkpoints.map((checkpoint, index) => (
                <tr
                  key={index}
                  tabIndex={0}
                  onClick={() => onFocus(route.id, index)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      onFocus(route.id, index);
                    }
                  }}
                  onPointerEnter={() => onProbe(route.id, index)}
                  onPointerLeave={() => onProbe(route.id, null)}
                >
                  <td>{Math.round(checkpoint.mile)}</td>
                  <td>{formatWeekdayTime(checkpoint.eta)}</td>
                  <td>
                    {Math.round(checkpoint.wind_mph)} / {Math.round(checkpoint.gust_mph)}
                  </td>
                  <td>{formatRate(checkpoint.rain_in_hr)}</td>
                  <td>{formatRate(checkpoint.snow_in_hr)}</td>
                  <td>{Math.round(checkpoint.temp_f)}°</td>
                  <td>
                    <i className="log__dot" style={{ background: RISK_COLORS[checkpoint.level] }} />
                    {RISK_LABELS[checkpoint.level]}
                    {checkpoint.load_adjusted && <abbr title="Raised by the load-weight rule">*</abbr>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="log__note">Wind in mph, rain and snow in inches per hour, temperature in °F.</p>
      </details>
    </>
  );
});

const CHART_W = 400;
const CHART_H = 96;
const PRECIP_H = 14;

/** Sustained wind and gusts along the route against the risk thresholds, with rain and snow underneath. */
function WindChart({ route, onProbe, onFocus }: Pick<Props, "route" | "onProbe" | "onFocus">) {
  const [probe, setProbe] = useState<number | null>(null);
  const ends = useMemo(() => segmentEnds(route), [route]);

  const chart = useMemo(() => {
    const points = route.checkpoints;
    const total = ends[ends.length - 1] || 1;
    const peak = Math.max(30, ...points.map((point) => Math.max(point.wind_mph, point.gust_mph)));
    const top = Math.ceil((peak * 1.12) / 10) * 10;
    const x = (mile: number) => (mile / total) * CHART_W;
    const y = (mph: number) => CHART_H - (mph / top) * CHART_H;
    const line = (key: "wind_mph" | "gust_mph") =>
      points.map((point, i) => `${i ? "L" : "M"}${x(point.mile).toFixed(1)} ${y(point[key]).toFixed(1)}`).join("");
    const wind = line("wind_mph");
    const area = `${wind}L${x(points[points.length - 1].mile).toFixed(1)} ${CHART_H}L${x(points[0].mile).toFixed(1)} ${CHART_H}Z`;
    const thresholds = LAYER_THRESHOLDS.wind
      .map((mph, i) => ({ mph, level: i + 1, top: (y(mph) / CHART_H) * 100 }))
      .filter((threshold) => threshold.mph < top);
    const bars = (layer: "rain" | "snow", key: "rain_in_hr" | "snow_in_hr") =>
      points.map((point, i) => {
        const start = i === 0 ? 0 : ends[i - 1];
        const height = point[key] < 0.005 ? 0 : Math.max(2, (bandPosition(layer, point[key]) / 5) * PRECIP_H);
        return { x: x(start), width: Math.max(0.5, x(ends[i]) - x(start)), height };
      });
    return { total, top, wind, gust: line("gust_mph"), area, thresholds, rain: bars("rain", "rain_in_hr"), snow: bars("snow", "snow_in_hr") };
  }, [route, ends]);

  const indexFromEvent = (event: React.PointerEvent<HTMLDivElement> | React.MouseEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const fraction = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    return indexAtMile(ends, fraction * chart.total);
  };

  const active = probe === null ? null : route.checkpoints[probe];

  return (
    <figure className="chart">
      <figcaption>
        <span>
          <i className="chart__key chart__key--wind" /> Wind
        </span>
        <span>
          <i className="chart__key chart__key--gust" /> Gusts
        </span>
        <span className="chart__unit">mph along the route</span>
      </figcaption>

      <div
        className="chart__plot"
        onPointerMove={(event) => {
          const index = indexFromEvent(event);
          if (index !== probe) {
            setProbe(index);
            onProbe(route.id, index);
          }
        }}
        onPointerLeave={() => {
          setProbe(null);
          onProbe(route.id, null);
        }}
        onClick={(event) => onFocus(route.id, indexFromEvent(event))}
      >
        <div className="chart__wind">
          <svg viewBox={`0 0 ${CHART_W} ${CHART_H}`} preserveAspectRatio="none" aria-hidden="true">
            <path className="chart__area" d={chart.area} />
            <path className="chart__gust" d={chart.gust} />
            <path className="chart__line" d={chart.wind} />
          </svg>
          {chart.thresholds.map((threshold) => (
            <span
              key={threshold.mph}
              className="chart__threshold"
              style={{ top: `${threshold.top}%`, "--tone": RISK_COLORS[threshold.level] } as React.CSSProperties}
            >
              {threshold.mph} {RISK_LABELS[threshold.level]}
            </span>
          ))}
        </div>
        {(["rain", "snow"] as const).map((kind) => (
          <div key={kind} className={`chart__precip chart__precip--${kind}`}>
            <span>{kind}</span>
            <svg viewBox={`0 0 ${CHART_W} ${PRECIP_H}`} preserveAspectRatio="none" aria-hidden="true">
              {chart[kind].map(
                (bar, i) =>
                  bar.height > 0 && (
                    <rect key={i} x={bar.x} y={PRECIP_H - bar.height} width={bar.width} height={bar.height} />
                  ),
              )}
            </svg>
          </div>
        ))}
        {active && <span className="chart__cursor" style={{ left: `${(active.mile / chart.total) * 100}%` }} />}
      </div>

      <div className="chart__axis">
        <span>0 mi</span>
        <span>{Math.round(chart.total)} mi</span>
      </div>
      <p className="chart__readout">
        {active ? describeCheckpoint(active) : "Slide over the chart to read a checkpoint. Select one to find it on the map."}
      </p>
    </figure>
  );
}
