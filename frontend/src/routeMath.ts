import { formatWeekdayTime } from "./format";
import { RISK_LABELS } from "./risk";
import type { Checkpoint, RiskLevel, RouteOption } from "./types";

/** A run of consecutive checkpoints that share one risk level. */
export interface Stretch {
  level: RiskLevel;
  firstIndex: number;
  lastIndex: number;
  startMile: number;
  endMile: number;
  startEta: string;
  endEta: string;
  peakWind: number;
  peakGust: number;
  peakRain: number;
  peakSnow: number;
  drivers: Array<"wind" | "rain" | "snow">;
  loadAdjusted: boolean;
}

/** Mile at which each checkpoint's own piece of road ends. */
export function segmentEnds(route: RouteOption): number[] {
  const ends: number[] = [];
  let mile = 0;
  for (const checkpoint of route.checkpoints) {
    mile += checkpoint.segment_miles;
    ends.push(mile);
  }
  return ends;
}

/** Index of the checkpoint that owns the given mile. */
export function indexAtMile(ends: number[], mile: number): number {
  let low = 0;
  let high = ends.length - 1;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (ends[middle] < mile) low = middle + 1;
    else high = middle;
  }
  return low;
}

export function buildStretches(route: RouteOption): Stretch[] {
  const stretches: Stretch[] = [];
  let mile = 0;
  route.checkpoints.forEach((checkpoint, index) => {
    const last = stretches[stretches.length - 1];
    const end = mile + checkpoint.segment_miles;
    if (last && last.level === checkpoint.level) {
      last.lastIndex = index;
      last.endMile = end;
      last.endEta = checkpoint.eta;
      last.peakWind = Math.max(last.peakWind, checkpoint.wind_mph);
      last.peakGust = Math.max(last.peakGust, checkpoint.gust_mph);
      last.peakRain = Math.max(last.peakRain, checkpoint.rain_in_hr);
      last.peakSnow = Math.max(last.peakSnow, checkpoint.snow_in_hr);
      last.loadAdjusted ||= checkpoint.load_adjusted;
      for (const driver of checkpoint.drivers) {
        if (!last.drivers.includes(driver)) last.drivers.push(driver);
      }
    } else {
      stretches.push({
        level: checkpoint.level,
        firstIndex: index,
        lastIndex: index,
        startMile: mile,
        endMile: end,
        startEta: checkpoint.eta,
        endEta: checkpoint.eta,
        peakWind: checkpoint.wind_mph,
        peakGust: checkpoint.gust_mph,
        peakRain: checkpoint.rain_in_hr,
        peakSnow: checkpoint.snow_in_hr,
        drivers: [...checkpoint.drivers],
        loadAdjusted: checkpoint.load_adjusted,
      });
    }
    mile = end;
  });
  return stretches;
}

export const formatRate = (inches: number) => (inches < 0.005 ? "0" : inches.toFixed(2));

/** One-line reading of a checkpoint, used by every hover readout. */
export function describeCheckpoint(checkpoint: Checkpoint): string {
  const parts = [
    `Mile ${Math.round(checkpoint.mile)}`,
    formatWeekdayTime(checkpoint.eta),
    `wind ${Math.round(checkpoint.wind_mph)}, gusts ${Math.round(checkpoint.gust_mph)} mph`,
  ];
  if (checkpoint.rain_in_hr >= 0.005) parts.push(`rain ${formatRate(checkpoint.rain_in_hr)} in/hr`);
  if (checkpoint.snow_in_hr >= 0.005) parts.push(`snow ${formatRate(checkpoint.snow_in_hr)} in/hr`);
  parts.push(RISK_LABELS[checkpoint.level]);
  return parts.join(", ");
}
