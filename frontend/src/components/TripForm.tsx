import { useState } from "react";

import { timeZoneName, toLocalInputValue } from "../format";
import type { Place, TripInput } from "../types";
import { PlaceInput } from "./PlaceInput";

const INTERVALS = [10, 25, 50];
const MAX_LOAD_LB = 200_000;
const MAX_DAYS_AHEAD = 10;
const EXAMPLE: { origin: Place; destination: Place } = {
  origin: { label: "Denver, Colorado, United States", lat: 39.7392, lon: -104.9903, country: "United States" },
  destination: { label: "Salt Lake City, Utah, United States", lat: 40.7608, lon: -111.891, country: "United States" },
};

interface Props {
  busy: boolean;
  onSubmit: (trip: TripInput) => void;
}

type Errors = Partial<Record<"origin" | "destination" | "departure" | "load", string>>;

function nextHalfHour(): Date {
  const date = new Date(Date.now() + 30 * 60_000);
  date.setMinutes(date.getMinutes() < 30 ? 30 : 60, 0, 0);
  return date;
}

/** Which of the spec's load rules apply to this weight, in plain words. */
function loadHint(load: number): string {
  if (!Number.isFinite(load) || load < 0) return "Total weight of the load, in pounds.";
  if (load > 40_000) return "Over 40,000 lb: 35-44 mph wind counts as Severe, 45 mph and up as No Travel.";
  if (load > 30_000) return "Over 30,000 lb: 45 mph wind and up counts as No Travel.";
  return "At this weight only 55 mph wind and up forces No Travel.";
}

export function TripForm({ busy, onSubmit }: Props) {
  const [origin, setOrigin] = useState<Place | null>(null);
  const [destination, setDestination] = useState<Place | null>(null);
  const [departure, setDeparture] = useState(() => toLocalInputValue(nextHalfHour()));
  const [load, setLoad] = useState("40000");
  const [interval, setInterval] = useState(25);
  const [errors, setErrors] = useState<Errors>({});
  // Bumped whenever the places are set from outside, so the inputs pick up the new text.
  const [placesKey, setPlacesKey] = useState(0);

  const clearError = (key: keyof Errors) => setErrors((current) => ({ ...current, [key]: undefined }));

  const swap = () => {
    setOrigin(destination);
    setDestination(origin);
    setPlacesKey((key) => key + 1);
    setErrors((current) => ({ ...current, origin: undefined, destination: undefined }));
  };

  const fillExample = () => {
    setOrigin(EXAMPLE.origin);
    setDestination(EXAMPLE.destination);
    setPlacesKey((key) => key + 1);
    setErrors({});
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const next: Errors = {};
    if (!origin) next.origin = "Choose a starting point from the list.";
    if (!destination) next.destination = "Choose a destination from the list.";
    if (origin && destination && origin.lat === destination.lat && origin.lon === destination.lon) {
      next.destination = "Destination must differ from the origin.";
    }

    const when = new Date(departure);
    if (!departure || Number.isNaN(when.getTime())) {
      next.departure = "Enter a departure date and time.";
    } else if (when.getTime() < Date.now() - 5 * 60_000) {
      next.departure = "Departure can't be in the past.";
    } else if (when.getTime() > Date.now() + MAX_DAYS_AHEAD * 86_400_000) {
      next.departure = `Forecasts reach ${MAX_DAYS_AHEAD} days ahead. Pick an earlier time.`;
    }

    const weight = Number(load);
    if (load.trim() === "" || !Number.isFinite(weight)) next.load = "Enter the load weight in pounds.";
    else if (weight < 0) next.load = "Load weight can't be negative.";
    else if (weight > MAX_LOAD_LB) next.load = `Enter at most ${MAX_LOAD_LB.toLocaleString()} lb.`;

    setErrors(next);
    if (Object.values(next).some(Boolean) || !origin || !destination) return;
    onSubmit({ origin, destination, departure: when.toISOString(), load_lb: weight, interval_mi: interval });
  };

  const now = new Date();
  const weight = Number(load);

  return (
    <form className="trip" onSubmit={handleSubmit} noValidate>
      <div className="trip__places">
        <div className="trip__rail" aria-hidden="true">
          <i className="trip__dot" />
          <i className="trip__line" />
          <i className="trip__flag" />
        </div>
        <div className="trip__inputs">
          <PlaceInput
            key={`origin-${placesKey}`}
            label="From"
            placeholder="City or address"
            value={origin}
            onChange={(place) => {
              setOrigin(place);
              clearError("origin");
            }}
            error={errors.origin}
            disabled={busy}
          />
          <PlaceInput
            key={`destination-${placesKey}`}
            label="To"
            placeholder="City or address"
            value={destination}
            onChange={(place) => {
              setDestination(place);
              clearError("destination");
            }}
            error={errors.destination}
            disabled={busy}
          />
        </div>
        <button type="button" className="trip__swap" onClick={swap} disabled={busy} aria-label="Swap origin and destination">
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M5 2v11M5 13l-3-3M5 13l3-3M11 14V3M11 3L8 6M11 3l3 3" />
          </svg>
        </button>
      </div>

      <div className="trip__row">
        <div className={`field${errors.departure ? " has-error" : ""}`}>
          <label htmlFor="departure">Departs ({timeZoneName()})</label>
          <input
            id="departure"
            type="datetime-local"
            value={departure}
            min={toLocalInputValue(now)}
            max={toLocalInputValue(new Date(now.getTime() + MAX_DAYS_AHEAD * 86_400_000))}
            disabled={busy}
            aria-invalid={Boolean(errors.departure)}
            aria-describedby={errors.departure ? "departure-error" : undefined}
            onChange={(event) => {
              setDeparture(event.target.value);
              clearError("departure");
            }}
          />
          {errors.departure && (
            <p id="departure-error" className="field__error" role="alert">
              {errors.departure}
            </p>
          )}
        </div>

        <div className={`field field--load${errors.load ? " has-error" : ""}`}>
          <label htmlFor="load">Load (lb)</label>
          <input
            id="load"
            type="number"
            inputMode="numeric"
            min={0}
            max={MAX_LOAD_LB}
            step={500}
            value={load}
            disabled={busy}
            aria-invalid={Boolean(errors.load)}
            aria-describedby={errors.load ? "load-error" : "load-hint"}
            onChange={(event) => {
              setLoad(event.target.value);
              clearError("load");
            }}
          />
        </div>
      </div>
      {errors.load ? (
        <p id="load-error" className="field__error" role="alert">
          {errors.load}
        </p>
      ) : (
        <p id="load-hint" className="trip__hint">
          {loadHint(load.trim() === "" ? NaN : weight)}
        </p>
      )}

      <div className="trip__row trip__row--end">
        <fieldset className="segmented" disabled={busy}>
          <legend>Check weather every</legend>
          <div className="segmented__options">
            {INTERVALS.map((miles) => (
              <label key={miles} className={miles === interval ? "is-on" : undefined}>
                <input
                  type="radio"
                  name="interval"
                  value={miles}
                  checked={miles === interval}
                  onChange={() => setInterval(miles)}
                />
                {miles} mi
              </label>
            ))}
          </div>
        </fieldset>
        <button type="button" className="link" onClick={fillExample} disabled={busy}>
          Use example trip
        </button>
      </div>

      <button type="submit" className="go" disabled={busy}>
        <span>{busy ? "Planning..." : "Plan routes"}</span>
        <svg viewBox="0 0 20 12" aria-hidden="true">
          <path d="M0 6h18M13 1l5 5-5 5" />
        </svg>
      </button>
    </form>
  );
}
