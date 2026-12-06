"""Weather checkpoints along a route.

A checkpoint is placed at the origin, every ``interval`` miles, and at the
destination. Each one stands for the stretch of road around it - from halfway
to the previous checkpoint to halfway to the next - so that "miles at risk"
adds up exactly to the length of the route.
"""
from dataclasses import dataclass

from planner.services.geo import LatLon
from planner.services.risk import Assessment
from planner.services.routing import Route
from planner.services.weather import Conditions

SAMPLING_INTERVALS_MI = (10, 25, 50)


@dataclass
class Checkpoint:
    mile: float
    position: LatLon
    drive_seconds: float  # time since departure when the truck gets here
    segment_start_mi: float
    segment_end_mi: float
    conditions: Conditions | None = None
    assessment: Assessment | None = None

    @property
    def segment_miles(self) -> float:
        return self.segment_end_mi - self.segment_start_mi


def checkpoint_miles(distance_mi: float, interval_mi: float) -> list[float]:
    """Mile markers to sample: 0, every interval, and the end of the route."""
    miles = []
    step = 0
    # Skip an interval point that would sit right on top of the destination.
    while step * interval_mi < distance_mi - min(1.0, interval_mi * 0.1):
        miles.append(float(step * interval_mi))
        step += 1
    miles.append(distance_mi)
    return miles


def build_checkpoints(route: Route, interval_mi: float) -> list[Checkpoint]:
    miles = checkpoint_miles(route.distance_mi, interval_mi)
    checkpoints = []
    for i, mile in enumerate(miles):
        start = 0.0 if i == 0 else (miles[i - 1] + mile) / 2
        end = route.distance_mi if i == len(miles) - 1 else (mile + miles[i + 1]) / 2
        checkpoints.append(
            Checkpoint(
                mile=mile,
                position=route.position_at_mile(mile),
                drive_seconds=route.seconds_at_mile(mile),
                segment_start_mi=start,
                segment_end_mi=end,
            )
        )
    return checkpoints
