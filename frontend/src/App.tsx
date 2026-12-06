import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, planTrip } from "./api";
import { RouteDetail } from "./components/RouteDetail";
import { RouteLanes } from "./components/RouteLanes";
import { Shield } from "./components/Shield";
import { Timeline } from "./components/Timeline";
import { TripForm } from "./components/TripForm";
import { formatDateTime, formatWeekdayTime, isCompactLayout, timeZoneName } from "./format";
import { MapView } from "./map/MapView";
import type { MapHandle } from "./map/MapView";
import { RISK_COLORS } from "./risk";
import type { HeatmapLayer, MapFocus, Plan, TripInput } from "./types";

const FRAME_MS = 300;
const LOADING_STEPS = ["Finding truck routes", "Placing checkpoints", "Reading the forecast at each ETA", "Scoring risk"];

type Status = "idle" | "loading" | "error";

const shortPlace = (label: string) => label.split(",")[0];

export function App() {
  const [trip, setTrip] = useState<TripInput | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [status, setStatus] = useState<Status>("idle");
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hour, setHour] = useState(0);
  const [layer, setLayer] = useState<HeatmapLayer>("risk");
  const [heatmapVisible, setHeatmapVisible] = useState(true);
  const [playing, setPlaying] = useState(false);
  const [focus, setFocus] = useState<MapFocus | null>(null);
  const map = useRef<MapHandle>(null);
  const pending = useRef<AbortController | null>(null);
  // On a phone the form folds into a one-line summary once a plan is showing.
  const [editing, setEditing] = useState(true);
  const results = useRef<HTMLDivElement>(null);

  const submit = useCallback(async (next: TripInput) => {
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setTrip(next);
    setPlan(null);
    setSelectedId(null);
    setFocus(null);
    setPlaying(false);
    setHour(0);
    setStatus("loading");
    try {
      const result = await planTrip(next, controller.signal);
      if (controller.signal.aborted) return;
      setPlan(result);
      setSelectedId(result.recommendation.route_id);
      setStatus("idle");
      setEditing(false);
      if (isCompactLayout()) window.scrollTo({ top: 0 });
    } catch (failure) {
      if (controller.signal.aborted) return;
      setError(failure instanceof ApiError ? failure.message : "Something went wrong. Please try again.");
      setStatus("error");
      setEditing(true);
    }
  }, []);

  useEffect(() => () => pending.current?.abort(), []);

  const frames = plan?.heatmap.hours.length ?? 0;
  // Play covers the drive itself (departure to the hour after arrival) and loops there.
  // The slider still reaches the full 48 hours by hand.
  const driveSeconds = plan?.routes.find((route) => route.id === selectedId)?.duration_s ?? 0;
  const playFrames = Math.min(frames, Math.ceil(driveSeconds / 3600) + 2);
  useEffect(() => {
    if (!playing || playFrames < 2) return;
    const timer = window.setInterval(
      () => setHour((current) => (current + 1 >= playFrames ? 0 : current + 1)),
      FRAME_MS,
    );
    return () => window.clearInterval(timer);
  }, [playing, playFrames]);

  const selectRoute = useCallback((routeId: string) => setSelectedId(routeId), []);
  const probe = useCallback((routeId: string, index: number | null) => map.current?.probe(routeId, index), []);
  const focusOn = useCallback((routeId: string, index: number, endIndex?: number) => {
    setSelectedId(routeId);
    setFocus({ routeId, index, endIndex, nonce: Date.now() });
  }, []);
  const toggleHeatmap = useCallback((visible: boolean) => {
    setHeatmapVisible(visible);
    if (!visible) setPlaying(false);
  }, []);

  const ranked = useMemo(() => (plan ? [...plan.routes].sort((a, b) => a.rank - b.rank) : []), [plan]);
  const selected = plan?.routes.find((route) => route.id === selectedId) ?? null;
  const best = plan?.routes.find((route) => route.id === plan.recommendation.route_id) ?? null;
  const advisoryLevel = plan?.recommendation.advisory_level ?? null;

  return (
    <div className="app">
      <aside className="panel">
        <div className={`panel__top${plan && trip && !editing ? " is-folded" : ""}`}>
          <header className="masthead">
            <h1>
              <svg viewBox="0 0 30 22" aria-hidden="true">
                <path d="M1 4h17M1 11h28M1 18h12" />
              </svg>
              Crosswind
            </h1>
            <p>Weather-aware truck routing</p>
          </header>
          {plan && trip && (
            <div className="tripbar">
              <p>
                <b>
                  {shortPlace(trip.origin.label)} <i>to</i> {shortPlace(trip.destination.label)}
                </b>
                <span>
                  {formatWeekdayTime(plan.departure)}, {Math.round(plan.load_lb).toLocaleString()} lb, every{" "}
                  {plan.interval_mi} mi
                </span>
              </p>
              <button type="button" onClick={() => setEditing(true)}>
                Edit trip
              </button>
            </div>
          )}
          <TripForm busy={status === "loading"} onSubmit={submit} />
        </div>

        <div className="panel__results" ref={results} aria-live="polite" aria-busy={status === "loading"}>
          {status === "loading" && trip && (
            <section className="loading">
              <p className="loading__trip">
                <b>{shortPlace(trip.origin.label)}</b>
                <span className="loading__road" aria-hidden="true">
                  <i />
                </span>
                <b>{shortPlace(trip.destination.label)}</b>
              </p>
              <ul className="loading__steps">
                {LOADING_STEPS.map((step, index) => (
                  <li key={step} style={{ animationDelay: `${index * 1.4}s` }}>
                    {step}
                  </li>
                ))}
              </ul>
              <p className="loading__note">Long trips take a few seconds: every checkpoint gets its own forecast.</p>
            </section>
          )}

          {status === "error" && (
            <section className="failure" role="alert">
              <h2>Couldn't plan this trip</h2>
              <p>{error}</p>
            </section>
          )}

          {status === "idle" && !plan && (
            <section className="intro">
              <p>
                Enter a trip to compare up to three truck routes. Each is checked against the wind, rain and snow
                forecast for the hour the truck will actually be there.
              </p>
              <ul className="intro__scale" aria-label="Risk levels">
                {["Low", "Moderate", "High", "Severe", "No Travel"].map((name, level) => (
                  <li key={name}>
                    <i style={{ background: RISK_COLORS[level] }} />
                    {name}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {plan && best && selected && (
            <>
              <section className="verdict">
                <h2>
                  <span>{advisoryLevel !== null && advisoryLevel >= 3 ? "Least risky:" : "Take"}</span>
                  <Shield letter={best.id} filled />
                  {best.name}
                </h2>
                <p className="verdict__why">{plan.recommendation.reasons.join(" ")}</p>
                {plan.recommendation.advisory && (
                  <p
                    className="verdict__advisory"
                    style={{ "--tone": RISK_COLORS[advisoryLevel ?? 2] } as React.CSSProperties}
                  >
                    {plan.recommendation.advisory}
                  </p>
                )}
                <p className="verdict__meta">
                  Leaves {formatDateTime(plan.departure)} {timeZoneName()}, {Math.round(plan.load_lb).toLocaleString()}{" "}
                  lb, weather checked every {plan.interval_mi} mi
                </p>
              </section>

              <section className="block">
                <h3>
                  Routes <small>ranked by risk, drawn to one mile scale</small>
                </h3>
                <RouteLanes routes={ranked} selectedId={selected.id} onSelect={selectRoute} onProbe={probe} />
              </section>

              <section className="block">
                <h3>
                  The drive on {selected.name} <small>select a stretch to see it on the map</small>
                </h3>
                <RouteDetail route={selected} loadLb={plan.load_lb} onProbe={probe} onFocus={focusOn} />
              </section>

              {plan.notices.length > 0 && (
                <section className="block notices">
                  <h3>Notes</h3>
                  <ul>
                    {plan.notices.map((notice) => (
                      <li key={notice}>{notice}</li>
                    ))}
                  </ul>
                </section>
              )}
            </>
          )}
        </div>
      </aside>

      <main className={`stage${status === "loading" ? " is-busy" : ""}`}>
        <MapView
          ref={map}
          plan={plan}
          originLabel={trip?.origin.label ?? ""}
          destinationLabel={trip?.destination.label ?? ""}
          selectedId={selectedId}
          onSelect={selectRoute}
          hour={hour}
          layer={layer}
          heatmapVisible={heatmapVisible}
          focus={focus}
        />
        {plan && selected && (
          <Timeline
            hours={plan.heatmap.hours}
            hour={hour}
            onHour={setHour}
            playing={playing}
            onPlaying={setPlaying}
            layer={layer}
            onLayer={setLayer}
            visible={heatmapVisible}
            onVisible={toggleHeatmap}
            driveHours={selected.duration_s / 3600}
          />
        )}
      </main>
    </div>
  );
}
