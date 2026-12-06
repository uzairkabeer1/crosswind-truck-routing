import { useEffect, useId, useRef, useState } from "react";

import { searchPlaces } from "../api";
import type { Place } from "../types";

const MIN_QUERY_LENGTH = 3;
const DEBOUNCE_MS = 250;

interface Props {
  label: string;
  placeholder: string;
  value: Place | null;
  onChange: (place: Place | null) => void;
  error?: string;
  disabled?: boolean;
}

type SearchState = "idle" | "loading" | "done" | "error";

/** Accessible place autocomplete (ARIA combobox) backed by the geocoding API. */
export function PlaceInput({ label, placeholder, value, onChange, error, disabled }: Props) {
  const id = useId();
  const [text, setText] = useState(value?.label ?? "");
  const [results, setResults] = useState<Place[]>([]);
  const [tooBroad, setTooBroad] = useState<string | null>(null);
  const [state, setState] = useState<SearchState>("idle");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const lastSearched = useRef("");
  // Set when the user leaves the field before the search returns: take the top match then.
  const pickFirstResult = useRef(false);

  // Keep the text in sync when the place is set from outside (swap, example trip).
  useEffect(() => {
    if (!value) return;
    setText(value.label);
    lastSearched.current = value.label;
  }, [value]);

  useEffect(() => {
    const query = text.trim();
    if (value || query.length < MIN_QUERY_LENGTH) {
      setResults([]);
      setState("idle");
      return;
    }
    if (query === lastSearched.current) return;

    const controller = new AbortController();
    setState("loading");
    const timer = window.setTimeout(async () => {
      try {
        const { results: places, too_broad } = await searchPlaces(query, controller.signal);
        lastSearched.current = query;
        setResults(places);
        setTooBroad(too_broad);
        setActive(0);
        setState("done");
        if (pickFirstResult.current && places.length > 0) choose(places[0]);
      } catch {
        if (!controller.signal.aborted) setState("error");
      }
    }, DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [text, value]);

  const choose = (place: Place) => {
    onChange(place);
    setText(place.label);
    setOpen(false);
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (!open || results.length === 0) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((i) => (i + 1) % results.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => (i - 1 + results.length) % results.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(results[active]);
    }
  };

  // Leaving the field with suggestions showing picks the top match, so typing
  // "Denver" and tabbing on just works.
  const handleBlur = () => {
    if (!value && open && state === "done" && results.length > 0) choose(results[active]);
    pickFirstResult.current = !value && state === "loading";
    setOpen(false);
  };

  const query = text.trim();
  const showList = open && !value && query.length >= MIN_QUERY_LENGTH && state !== "idle";
  const listId = `${id}-list`;

  return (
    <div className={`field${error ? " has-error" : ""}`}>
      <label htmlFor={id}>{label}</label>
      <div className="combo">
        <input
          id={id}
          type="text"
          role="combobox"
          aria-expanded={showList}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={showList && results.length ? `${id}-opt-${active}` : undefined}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? `${id}-error` : undefined}
          autoComplete="off"
          spellCheck={false}
          placeholder={placeholder}
          value={text}
          disabled={disabled}
          onChange={(event) => {
            setText(event.target.value);
            setOpen(true);
            pickFirstResult.current = false;
            if (value) onChange(null);
          }}
          onFocus={() => {
            setOpen(true);
            pickFirstResult.current = false;
          }}
          onBlur={handleBlur}
          onKeyDown={handleKeyDown}
        />
        {value && <span className="combo__check" aria-hidden="true">✓</span>}
        {state === "loading" && !value && <span className="spinner spinner--small" aria-hidden="true" />}

        {showList && (
          <ul id={listId} role="listbox" className="combo__list">
            {state === "loading" && results.length === 0 && <li className="combo__note">Searching...</li>}
            {state === "error" && <li className="combo__note">Search is unavailable. Try again.</li>}
            {state === "done" && tooBroad && (
              <li className="combo__note">{tooBroad} is a whole country or state. Type a city or street address in it.</li>
            )}
            {state === "done" && results.length === 0 && !tooBroad && (
              <li className="combo__note">No places found for "{query}". Try a city or street address.</li>
            )}
            {results.map((place, index) => (
              <li
                key={`${place.lat},${place.lon}`}
                id={`${id}-opt-${index}`}
                role="option"
                aria-selected={index === active}
                className={index === active ? "is-active" : undefined}
                // mousedown fires before the input's blur, so the click isn't lost.
                onMouseDown={(event) => {
                  event.preventDefault();
                  choose(place);
                }}
                onMouseEnter={() => setActive(index)}
              >
                {place.label}
              </li>
            ))}
          </ul>
        )}
      </div>
      {error && (
        <p id={`${id}-error`} className="field__error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
