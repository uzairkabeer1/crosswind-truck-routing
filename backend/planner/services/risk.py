"""Weather risk classification - the rules from the assessment brief.

    Condition   Low          Moderate    High        Severe      No Travel
    Wind        <25 mph      25-34       35-44       45-54       >=55 mph
    Rain        <0.10 in/hr  0.10-0.25   0.25-0.50   0.50-1.00   >1.00
    Snow        <0.5 in/hr   0.5-1.0     1.0-2.0     2.0-3.0     >3.0

    Load rules
      * >=55 mph                 -> No Travel for any load
      * 45-54 mph and >30,000 lb -> No Travel
      * 35-44 mph and >40,000 lb -> Severe

The table's bands share their end values (0.25 closes Moderate and opens
High). Because No Travel is strictly ``> 1.00`` for rain and ``> 3.0`` for
snow, every shared rain/snow boundary is read the same way: the value itself
belongs to the lower band. Wind bands are whole-mph ranges, so each one starts
at its lower bound (34.9 mph is still Moderate, 35.0 is High).

A checkpoint's overall risk is the worst of its wind, rain and snow levels.
"""
from dataclasses import dataclass
from enum import IntEnum


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return _LABELS[self]


_LABELS = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}

# Lower bounds (inclusive) of Moderate, High, Severe, No Travel.
WIND_BOUNDS_MPH = (25.0, 35.0, 45.0, 55.0)
# Upper bounds (inclusive) of Moderate, High, Severe; Moderate starts at the first value.
RAIN_BOUNDS_IN_HR = (0.10, 0.25, 0.50, 1.00)
SNOW_BOUNDS_IN_HR = (0.5, 1.0, 2.0, 3.0)

HEAVY_LOAD_LB = 40_000
MEDIUM_LOAD_LB = 30_000


@dataclass(frozen=True)
class Assessment:
    level: RiskLevel
    wind: RiskLevel
    rain: RiskLevel
    snow: RiskLevel
    load_adjusted: bool

    @property
    def drivers(self) -> list[str]:
        """Which conditions are responsible for the overall level."""
        if self.level is RiskLevel.LOW:
            return []
        parts = (("wind", self.wind), ("rain", self.rain), ("snow", self.snow))
        return [name for name, level in parts if level == self.level]


def wind_level(wind_mph: float, load_lb: float = 0) -> tuple[RiskLevel, bool]:
    """Wind risk and whether the load rules raised it above the base table."""
    moderate, high, severe, no_travel = WIND_BOUNDS_MPH
    if wind_mph >= no_travel:
        return RiskLevel.NO_TRAVEL, False
    if wind_mph >= severe:
        if load_lb > MEDIUM_LOAD_LB:
            return RiskLevel.NO_TRAVEL, True
        return RiskLevel.SEVERE, False
    if wind_mph >= high:
        if load_lb > HEAVY_LOAD_LB:
            return RiskLevel.SEVERE, True
        return RiskLevel.HIGH, False
    if wind_mph >= moderate:
        return RiskLevel.MODERATE, False
    return RiskLevel.LOW, False


def _precipitation_level(rate: float, bounds: tuple[float, float, float, float]) -> RiskLevel:
    moderate_from, moderate_to, high_to, severe_to = bounds
    if rate > severe_to:
        return RiskLevel.NO_TRAVEL
    if rate > high_to:
        return RiskLevel.SEVERE
    if rate > moderate_to:
        return RiskLevel.HIGH
    if rate >= moderate_from:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def rain_level(rain_in_hr: float) -> RiskLevel:
    return _precipitation_level(rain_in_hr, RAIN_BOUNDS_IN_HR)


def snow_level(snow_in_hr: float) -> RiskLevel:
    return _precipitation_level(snow_in_hr, SNOW_BOUNDS_IN_HR)


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> Assessment:
    wind, load_adjusted = wind_level(wind_mph, load_lb)
    rain, snow = rain_level(rain_in_hr), snow_level(snow_in_hr)
    return Assessment(
        level=max(wind, rain, snow), wind=wind, rain=rain, snow=snow, load_adjusted=load_adjusted
    )
