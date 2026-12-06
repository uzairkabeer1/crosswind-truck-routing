import type { HeatmapLayer, RiskLevel } from "./types";

export const RISK_LEVELS: RiskLevel[] = [0, 1, 2, 3, 4];

export const RISK_LABELS = ["Low", "Moderate", "High", "Severe", "No Travel"] as const;

/** One colour per level, used everywhere a risk is shown (map, cards, table, heatmap). */
// Low is deliberately quiet: only weather that needs attention gets a loud colour.
export const RISK_COLORS = ["#2f7d68", "#e9a800", "#f26a1b", "#d92332", "#7a1fa0"] as const;

/** Text colour that stays readable on top of each risk colour. */
export const RISK_TEXT_COLORS = ["#fff", "#2b1f00", "#fff", "#fff", "#fff"] as const;

export const LAYER_LABELS: Record<HeatmapLayer, string> = {
  risk: "Risk",
  wind: "Wind",
  rain: "Rain",
  snow: "Snow",
};

/**
 * Lower bound of Moderate, High, Severe and No Travel for each measured layer,
 * mirroring the backend's rule table (which stays the source of truth for risk).
 */
export const LAYER_THRESHOLDS: Record<Exclude<HeatmapLayer, "risk">, number[]> = {
  wind: [25, 35, 45, 55],
  rain: [0.1, 0.25, 0.5, 1.0],
  snow: [0.5, 1.0, 2.0, 3.0],
};

/** Legend text for each level of a layer. */
export const LAYER_BANDS: Record<HeatmapLayer, string[]> = {
  risk: [...RISK_LABELS],
  wind: ["< 25 mph", "25-34", "35-44", "45-54", "≥ 55 mph"],
  rain: ["< 0.10 in/hr", "0.10-0.25", "0.25-0.50", "0.50-1.00", "> 1.00"],
  snow: ["< 0.5 in/hr", "0.5-1.0", "1.0-2.0", "2.0-3.0", "> 3.0"],
};

/**
 * Position of a value on a continuous 0-5 scale where band `n` spans [n, n+1).
 * Lets every heatmap layer share one colour ramp.
 */
export function bandPosition(layer: HeatmapLayer, value: number): number {
  if (layer === "risk") return value + 0.5;
  const bounds = LAYER_THRESHOLDS[layer];
  if (value < bounds[0]) return Math.max(0, value) / bounds[0];
  for (let i = 1; i < bounds.length; i++) {
    if (value < bounds[i]) {
      return i + (value - bounds[i - 1]) / (bounds[i] - bounds[i - 1]);
    }
  }
  return 4.5;
}
