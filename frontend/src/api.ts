import type { Place, Plan, TripInput } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE ?? "/api";

/** An error whose message is safe to show to the user as-is. */
export class ApiError extends Error {}

function firstMessage(value: unknown): string | null {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    for (const item of value) {
      const message = firstMessage(item);
      if (message) return message;
    }
    return null;
  }
  if (value && typeof value === "object") return firstMessage(Object.values(value));
  return null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("Can't reach the server. Check your connection and try again.");
  }

  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // Non-JSON body (e.g. a proxy error page) - handled by the status check below.
  }

  if (!response.ok) {
    if (response.status === 429) {
      throw new ApiError("Too many requests. Please wait a moment and try again.");
    }
    throw new ApiError(firstMessage(body) ?? "Something went wrong. Please try again.");
  }
  return body as T;
}

export interface PlaceSearch {
  results: Place[];
  /** Set when the query named a whole country or state, which is too vague to route to. */
  too_broad: string | null;
}

export function searchPlaces(query: string, signal?: AbortSignal): Promise<PlaceSearch> {
  return request<PlaceSearch>(`/geocode/?q=${encodeURIComponent(query)}`, { signal });
}

export function planTrip(trip: TripInput, signal?: AbortSignal): Promise<Plan> {
  return request<Plan>("/plan/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      origin: { lat: trip.origin.lat, lon: trip.origin.lon, country: trip.origin.country ?? "" },
      destination: {
        lat: trip.destination.lat,
        lon: trip.destination.lon,
        country: trip.destination.country ?? "",
      },
      departure: trip.departure,
      load_lb: trip.load_lb,
      interval_mi: trip.interval_mi,
    }),
    signal,
  });
}
