import { RISK_COLORS, RISK_LABELS, RISK_TEXT_COLORS } from "../risk";
import type { RiskLevel } from "../types";

const SHIELD_PATH = "M4 2.6Q14 6 24 2.6Q26.6 10.5 24.6 17Q22.2 24.4 14 27Q5.8 24.4 3.4 17Q1.4 10.5 4 2.6Z";

/** Markup for a route shield; shared by the React component and the map's markers. */
export function shieldMarkup(letter: string, filled: boolean): string {
  const safe = letter.replace(/[^A-Za-z0-9]/g, "").slice(0, 2);
  return (
    `<svg class="shield${filled ? " shield--filled" : ""}" viewBox="0 0 28 29" aria-hidden="true">` +
    `<path d="${SHIELD_PATH}"/><text x="14" y="19.5" text-anchor="middle">${safe}</text></svg>`
  );
}

/** Highway-shield badge that identifies a route everywhere it appears. */
export function Shield({ letter, filled = false }: { letter: string; filled?: boolean }) {
  return (
    <svg className={`shield${filled ? " shield--filled" : ""}`} viewBox="0 0 28 29" aria-hidden="true">
      <path d={SHIELD_PATH} />
      <text x="14" y="19.5" textAnchor="middle">
        {letter}
      </text>
    </svg>
  );
}

export function RiskTag({ level }: { level: RiskLevel }) {
  return (
    <span className="risk-tag" style={{ background: RISK_COLORS[level], color: RISK_TEXT_COLORS[level] }}>
      {RISK_LABELS[level]}
    </span>
  );
}
