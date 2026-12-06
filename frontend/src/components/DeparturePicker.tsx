import { useEffect, useId, useMemo, useRef, useState } from "react";

import { toLocalInputValue } from "../format";

interface Props {
  /** Local date and time as "YYYY-MM-DDTHH:mm". */
  value: string;
  onChange: (value: string) => void;
  /** How many days after today can be picked. The forecast sets this limit. */
  daysAhead: number;
  label: string;
  error?: string;
  disabled?: boolean;
}

const weekday = new Intl.DateTimeFormat(undefined, { weekday: "short" });
const monthDay = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const clock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const monthTitle = new Intl.DateTimeFormat(undefined, { month: "long", year: "numeric" });
const fullDate = new Intl.DateTimeFormat(undefined, { weekday: "long", month: "long", day: "numeric" });
// Sunday first, to match Date.getDay(). 4 Jan 1970 was a Sunday.
const WEEKDAYS = Array.from({ length: 7 }, (_, i) => weekday.format(new Date(1970, 0, 4 + i)));
const USES_12_HOUR = clock.resolvedOptions().hour12 ?? false;
const MINUTES = [0, 15, 30, 45];

const startOfDay = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate());
const sameDay = (a: Date, b: Date) => startOfDay(a).getTime() === startOfDay(b).getTime();
const pad = (value: number) => String(value).padStart(2, "0");

function dayName(date: Date, today: Date): string {
  const offset = Math.round((startOfDay(date).getTime() - startOfDay(today).getTime()) / 86_400_000);
  if (offset === 0) return "Today";
  if (offset === 1) return "Tomorrow";
  return `${weekday.format(date)}, ${monthDay.format(date)}`;
}

/**
 * Departure date and time. A month calendar in which only the days that have a
 * weather forecast can be picked; the rest are shown but switched off.
 */
export function DeparturePicker({ value, onChange, daysAhead, label, error, disabled }: Props) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  const selected = useMemo(() => {
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? new Date() : parsed;
  }, [value]);

  // Recomputed each time the panel opens, so "Today" is right after midnight too.
  const { today, lastDay } = useMemo(() => {
    const now = new Date();
    const last = startOfDay(now);
    last.setDate(last.getDate() + daysAhead);
    return { today: now, lastDay: last };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [daysAhead, open]);

  // First day of the month on show. Opens on the month of the chosen date.
  const [month, setMonth] = useState(() => new Date(selected.getFullYear(), selected.getMonth(), 1));
  useEffect(() => {
    if (open) setMonth(new Date(selected.getFullYear(), selected.getMonth(), 1));
    // Only when the panel opens: paging months must not snap back.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const cells = useMemo(() => {
    const count = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
    const blanks: Array<Date | null> = Array.from({ length: month.getDay() }, () => null);
    const dates = Array.from({ length: count }, (_, i) => new Date(month.getFullYear(), month.getMonth(), i + 1));
    return blanks.concat(dates);
  }, [month]);

  const hasForecast = (day: Date) => day >= startOfDay(today) && day <= lastDay;
  const pageMonth = (step: number) => setMonth(new Date(month.getFullYear(), month.getMonth() + step, 1));

  useEffect(() => {
    if (!open) return;
    const closeOnOutside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      trigger.current?.focus();
    };
    document.addEventListener("pointerdown", closeOnOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [open]);

  const set = (change: (date: Date) => void) => {
    const next = new Date(selected);
    change(next);
    onChange(toLocalInputValue(next));
  };

  const pickDay = (day: Date) => set((date) => date.setFullYear(day.getFullYear(), day.getMonth(), day.getDate()));

  const hours = selected.getHours();
  const isPm = hours >= 12;
  const hourOptions = USES_12_HOUR
    ? Array.from({ length: 12 }, (_, i) => ({ value: i, text: String(i === 0 ? 12 : i) }))
    : Array.from({ length: 24 }, (_, i) => ({ value: i, text: pad(i) }));
  const minuteOptions = MINUTES.includes(selected.getMinutes())
    ? MINUTES
    : [...MINUTES, selected.getMinutes()].sort((a, b) => a - b);

  return (
    <div className={`field when${error ? " has-error" : ""}`} ref={root}>
      <label id={`${id}-label`} htmlFor={`${id}-trigger`}>
        {label}
      </label>
      <button
        ref={trigger}
        id={`${id}-trigger`}
        type="button"
        className="when__trigger"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? `${id}-error` : undefined}
        disabled={disabled}
        onClick={() => setOpen((current) => !current)}
      >
        <span>
          {dayName(selected, today)} <i>at</i> {clock.format(selected)}
        </span>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M2 4.5h12v9.5H2zM2 7.5h12M5 2v3.5M11 2v3.5" />
        </svg>
      </button>

      {open && (
        <div className="when__panel" role="dialog" aria-labelledby={`${id}-label`}>
          <div className="when__month">
            <button type="button" onClick={() => pageMonth(-1)} aria-label="Previous month">
              <svg viewBox="0 0 8 12" aria-hidden="true">
                <path d="M6.5 1l-5 5 5 5" />
              </svg>
            </button>
            <b aria-live="polite">{monthTitle.format(month)}</b>
            <button type="button" onClick={() => pageMonth(1)} aria-label="Next month">
              <svg viewBox="0 0 8 12" aria-hidden="true">
                <path d="M1.5 1l5 5-5 5" />
              </svg>
            </button>
            <button
              type="button"
              className="link"
              onClick={() => {
                onChange(toLocalInputValue(new Date()));
                setOpen(false);
                trigger.current?.focus();
              }}
            >
              Leave now
            </button>
          </div>
          <div className="when__week" aria-hidden="true">
            {WEEKDAYS.map((name) => (
              <span key={name}>{name}</span>
            ))}
          </div>
          <div className="when__days">
            {cells.map((day, index) =>
              day === null ? (
                <span key={`blank-${index}`} />
              ) : (
                <button
                  key={day.getTime()}
                  type="button"
                  className={
                    (sameDay(day, selected) ? "is-on" : "") + (sameDay(day, today) ? " is-today" : "") || undefined
                  }
                  aria-pressed={sameDay(day, selected)}
                  aria-label={fullDate.format(day) + (hasForecast(day) ? "" : ", no forecast")}
                  title={hasForecast(day) ? undefined : day < today ? "In the past" : "No weather forecast this far ahead"}
                  disabled={!hasForecast(day)}
                  onClick={() => pickDay(day)}
                >
                  {day.getDate()}
                </button>
              ),
            )}
          </div>
          <p className="when__limit">
            Weather is only forecast up to {monthDay.format(lastDay)}, so later dates can't be planned yet.
          </p>

          <div className="when__head">
            <span>Time</span>
          </div>
          <div className="when__time">
            <select
              aria-label="Hour"
              value={USES_12_HOUR ? hours % 12 : hours}
              onChange={(event) => {
                const hour = Number(event.target.value);
                set((date) => date.setHours(USES_12_HOUR && isPm ? hour + 12 : hour));
              }}
            >
              {hourOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.text}
                </option>
              ))}
            </select>
            <b aria-hidden="true">:</b>
            <select
              aria-label="Minute"
              value={selected.getMinutes()}
              onChange={(event) => set((date) => date.setMinutes(Number(event.target.value)))}
            >
              {minuteOptions.map((minute) => (
                <option key={minute} value={minute}>
                  {pad(minute)}
                </option>
              ))}
            </select>
            {USES_12_HOUR && (
              <div className="when__ampm" role="group" aria-label="AM or PM">
                {(["AM", "PM"] as const).map((half) => {
                  const active = (half === "PM") === isPm;
                  return (
                    <button
                      key={half}
                      type="button"
                      className={active ? "is-on" : undefined}
                      aria-pressed={active}
                      onClick={() => !active && set((date) => date.setHours((hours + 12) % 24))}
                    >
                      {half}
                    </button>
                  );
                })}
              </div>
            )}
            <button
              type="button"
              className="when__done"
              onClick={() => {
                setOpen(false);
                trigger.current?.focus();
              }}
            >
              Done
            </button>
          </div>
        </div>
      )}

      {error && (
        <p id={`${id}-error`} className="field__error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
