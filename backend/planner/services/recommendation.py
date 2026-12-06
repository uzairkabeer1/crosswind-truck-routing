"""Route scoring and recommendation.

Routes are ranked by the brief's preferences, applied in order:

    1. fewest Severe miles
    2. fewest High miles
    3. lowest average risk
    4. shortest travel time

"No Travel" is worse than Severe, so No Travel miles are compared before
anything else - a route that is impassable for 20 miles must never beat one
that is merely Severe for 30. Values are rounded before comparing (0.1 mi,
0.01 risk, 1 minute) so that meaningless differences fall through to the next
criterion; that is how travel time gets a real say when the weather is similar.
"""
from dataclasses import dataclass

from planner.services.checkpoints import Checkpoint
from planner.services.risk import RiskLevel


@dataclass(frozen=True)
class RouteSummary:
    miles_by_level: dict[RiskLevel, float]
    average_risk: float  # distance-weighted mean of the 0-4 risk level
    max_level: RiskLevel


@dataclass(frozen=True)
class Candidate:
    """What the ranking needs to know about a route."""

    name: str
    duration_s: float
    summary: RouteSummary

    @property
    def sort_key(self) -> tuple:
        miles = self.summary.miles_by_level
        return (
            round(miles[RiskLevel.NO_TRAVEL], 1),
            round(miles[RiskLevel.SEVERE], 1),
            round(miles[RiskLevel.HIGH], 1),
            round(self.summary.average_risk, 2),
            round(self.duration_s / 60),
        )


@dataclass(frozen=True)
class Recommendation:
    order: list[int]  # indices into the candidate list, best first
    reasons: list[str]
    advisory: str | None
    advisory_level: RiskLevel | None


def summarize(checkpoints: list[Checkpoint]) -> RouteSummary:
    miles_by_level = {level: 0.0 for level in RiskLevel}
    weighted = total = 0.0
    for checkpoint in checkpoints:
        level = checkpoint.assessment.level
        miles_by_level[level] += checkpoint.segment_miles
        weighted += level * checkpoint.segment_miles
        total += checkpoint.segment_miles
    return RouteSummary(
        miles_by_level=miles_by_level,
        average_risk=weighted / total if total else 0.0,
        max_level=max(checkpoint.assessment.level for checkpoint in checkpoints),
    )


def _format_duration(minutes: float) -> str:
    hours, mins = divmod(round(minutes), 60)
    if hours and mins:
        return f"{hours} h {mins} min"
    return f"{hours} h" if hours else f"{mins} min"


def _deciding_reason(best: Candidate, runner_up: Candidate) -> str:
    """Explain the first criterion on which the winner beats the next-best route."""
    labels = ("No Travel", "Severe", "High")
    for i, (mine, theirs) in enumerate(zip(best.sort_key, runner_up.sort_key)):
        if mine == theirs:
            continue
        if i < 3:
            if mine == 0:
                return f"Avoids the {theirs:g} mi of {labels[i]} conditions on {runner_up.name}."
            return f"Fewest {labels[i]} miles: {mine:g} mi vs {theirs:g} mi on {runner_up.name}."
        if i == 3:
            return f"Lowest average risk: {mine:.2f} vs {theirs:.2f} on {runner_up.name} (0-4 scale)."
        return (
            f"Weather exposure matches {runner_up.name}, and it is "
            f"{_format_duration(theirs - mine)} faster."
        )
    return f"Identical weather exposure and travel time to {runner_up.name}."


def _advisory(best: Candidate) -> tuple[str | None, RiskLevel | None]:
    miles = best.summary.miles_by_level
    if miles[RiskLevel.NO_TRAVEL] > 0:
        return (
            "Every route crosses No Travel conditions at this departure time. "
            "Do not dispatch - delay the trip until the weather clears.",
            RiskLevel.NO_TRAVEL,
        )
    if miles[RiskLevel.SEVERE] > 0:
        return (
            "Even the best route crosses Severe conditions. Consider a different departure time.",
            RiskLevel.SEVERE,
        )
    return None, None


def recommend(candidates: list[Candidate]) -> Recommendation:
    order = sorted(range(len(candidates)), key=lambda i: candidates[i].sort_key)
    best = candidates[order[0]]
    reasons: list[str] = []

    if len(order) > 1:
        reasons.append(_deciding_reason(best, candidates[order[1]]))
        fastest = min(candidates, key=lambda candidate: candidate.duration_s)
        extra_minutes = round((best.duration_s - fastest.duration_s) / 60)
        if extra_minutes >= 1:
            reasons.append(
                f"Costs {_format_duration(extra_minutes)} more than the fastest option "
                f"({fastest.name}) in exchange for safer weather."
            )
        elif fastest is best and best.sort_key[:4] != candidates[order[1]].sort_key[:4]:
            reasons.append("It is also the fastest option.")
    else:
        reasons.append("It is the only drivable truck route between these places.")

    advisory, advisory_level = _advisory(best)
    return Recommendation(order, reasons, advisory, advisory_level)
