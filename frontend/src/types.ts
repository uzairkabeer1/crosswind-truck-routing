/** Risk levels, in the order the API reports them. */
export type RiskLevel = 0 | 1 | 2 | 3 | 4;

export type LatLon = [number, number];

export interface Place {
  label: string;
  lat: number;
  lon: number;
  /** Country name from the place search; empty when unknown. */
  country?: string;
}

export interface Checkpoint {
  mile: number;
  position: LatLon;
  eta: string;
  wind_mph: number;
  gust_mph: number;
  rain_in_hr: number;
  snow_in_hr: number;
  temp_f: number;
  level: RiskLevel;
  wind_level: RiskLevel;
  rain_level: RiskLevel;
  snow_level: RiskLevel;
  drivers: Array<"wind" | "rain" | "snow">;
  load_adjusted: boolean;
  segment_miles: number;
  shape_start: number;
  shape_end: number;
}

export interface RouteSummary {
  /** Miles at each risk level, indexed by RiskLevel. */
  miles_by_level: number[];
  average_risk: number;
  max_level: RiskLevel;
}

export interface RouteOption {
  id: string;
  name: string;
  via: string;
  rank: number;
  recommended: boolean;
  distance_mi: number;
  duration_s: number;
  arrival: string;
  summary: RouteSummary;
  shape: LatLon[];
  checkpoints: Checkpoint[];
  /** Truck position at each heatmap hour; null before departure and after arrival. */
  hourly_positions: Array<LatLon | null>;
}

export type HeatmapLayer = "risk" | "wind" | "rain" | "snow";

export interface HeatmapGrid {
  bounds: [LatLon, LatLon];
  rows: number;
  cols: number;
  /** Row-major indices of the cells that carry data (row 0 = north). */
  cells: number[];
  hours: string[];
  /** layers[layer][hour][cell] */
  layers: Record<HeatmapLayer, number[][]>;
}

export interface Plan {
  departure: string;
  load_lb: number;
  interval_mi: number;
  routes: RouteOption[];
  recommendation: {
    route_id: string;
    reasons: string[];
    advisory: string | null;
    advisory_level: RiskLevel | null;
  };
  heatmap: HeatmapGrid;
  notices: string[];
}

export interface TripInput {
  origin: Place;
  destination: Place;
  departure: string;
  load_lb: number;
  interval_mi: number;
}

/** A checkpoint the user asked to see on the map. */
export interface MapFocus {
  routeId: string;
  index: number;
  /** Last checkpoint of a stretch; omitted when a single checkpoint is focused. */
  endIndex?: number;
  /** Changes on every request so the same checkpoint can be focused twice. */
  nonce: number;
}
