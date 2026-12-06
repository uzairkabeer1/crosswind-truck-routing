"""Trip planning use case: routes -> checkpoints -> weather -> risk -> recommendation."""
from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from planner.errors import ForecastWindowError, NoRoadLinkError, NoRouteError
from planner.services import geo, heatmap, recommendation, risk, routing, weather
from planner.services.checkpoints import Checkpoint, build_checkpoints
from planner.services.geo import LatLon
from planner.services.routing import Route

# The forecast runs 16 days. A trip needs its own drive time plus the 48-hour heatmap after departure.
MAX_DEPARTURE_DAYS_AHEAD = 12
PAST_DEPARTURE_GRACE = timedelta(hours=1)
# Distinct forecast lookups allowed for checkpoints per plan (free-tier rate limit).
CHECKPOINT_FORECAST_BUDGET = 180
LONG_DRIVE_HOURS = 11  # US hours-of-service daily driving limit
_ROUTE_IDS = "ABC"


@dataclass(frozen=True)
class TripRequest:
    origin: LatLon
    destination: LatLon
    departure: datetime  # timezone-aware
    load_lb: float
    interval_mi: int
    # Country names from the place search. Optional: only used to word messages.
    origin_country: str = ""
    destination_country: str = ""


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _round_point(point: LatLon) -> list[float]:
    return [round(point[0], 5), round(point[1], 5)]


def _display_geometry(route: Route) -> tuple[list[LatLon], list[float]]:
    """Route shape thinned for the map, with the running miles of each kept vertex."""
    tolerance = max(0.01, min(0.1, route.distance_mi * 0.00005))
    kept = geo.simplify_indices(route.coords, tolerance)
    return [route.coords[i] for i in kept], [route.cum_miles[i] for i in kept]


def _nearest_index(values: list[float], target: float) -> int:
    """Index of the value closest to ``target`` in a sorted list."""
    i = bisect_left(values, target)
    if i == 0:
        return 0
    if i == len(values):
        return len(values) - 1
    return i if values[i] - target < target - values[i - 1] else i - 1


def _assess_checkpoints(
    checkpoints: list[Checkpoint], forecasts: dict, resolution: float, trip: TripRequest
) -> None:
    for checkpoint in checkpoints:
        eta = trip.departure.timestamp() + checkpoint.drive_seconds
        series = forecasts[weather.weather_key(checkpoint.position, resolution)]
        checkpoint.conditions = weather.conditions_at(series, eta)
        checkpoint.assessment = risk.assess(
            checkpoint.conditions.wind_mph,
            checkpoint.conditions.rain_in_hr,
            checkpoint.conditions.snow_in_hr,
            trip.load_lb,
        )


def _serialize_checkpoint(checkpoint: Checkpoint, trip: TripRequest, shape_miles: list[float]):
    conditions, assessment = checkpoint.conditions, checkpoint.assessment
    return {
        "mile": round(checkpoint.mile, 1),
        "position": _round_point(checkpoint.position),
        "eta": _iso(trip.departure + timedelta(seconds=checkpoint.drive_seconds)),
        "wind_mph": round(conditions.wind_mph, 1),
        "gust_mph": round(conditions.gust_mph, 1),
        "rain_in_hr": round(conditions.rain_in_hr, 2),
        "snow_in_hr": round(conditions.snow_in_hr, 2),
        "temp_f": round(conditions.temp_f),
        "level": int(assessment.level),
        "wind_level": int(assessment.wind),
        "rain_level": int(assessment.rain),
        "snow_level": int(assessment.snow),
        "drivers": assessment.drivers,
        "load_adjusted": assessment.load_adjusted,
        "segment_miles": round(checkpoint.segment_miles, 1),
        # Slice of the route shape this checkpoint stands for (inclusive indices).
        "shape_start": _nearest_index(shape_miles, checkpoint.segment_start_mi),
        "shape_end": _nearest_index(shape_miles, checkpoint.segment_end_mi),
    }


def _hourly_positions(route: Route, departure: datetime, base: datetime) -> list:
    """Where the truck is at each heatmap hour; ``None`` before departure / after arrival."""
    positions = []
    for hour in range(heatmap.HEATMAP_HOURS + 1):
        elapsed = (base + timedelta(hours=hour) - departure).total_seconds()
        if elapsed < 0 or elapsed > route.duration_s:
            positions.append(None)
        else:
            positions.append(_round_point(route.position_at_second(elapsed)))
    return positions


def _serialize_heatmap(grid: heatmap.Grid, forecasts: dict, base: datetime, load_lb: float):
    hours = [int(base.timestamp()) + hour * 3600 for hour in range(heatmap.HEATMAP_HOURS + 1)]
    layers: dict[str, list[list[float]]] = {"risk": [], "wind": [], "rain": [], "snow": []}
    series = [forecasts[weather.weather_key(center)] for center in grid.centers]
    for timestamp in hours:
        frame = [weather.conditions_at(cell, timestamp) for cell in series]
        layers["wind"].append([round(c.wind_mph, 1) for c in frame])
        layers["rain"].append([round(c.rain_in_hr, 2) for c in frame])
        layers["snow"].append([round(c.snow_in_hr, 2) for c in frame])
        layers["risk"].append(
            [int(risk.assess(c.wind_mph, c.rain_in_hr, c.snow_in_hr, load_lb).level) for c in frame]
        )
    return {
        "bounds": [[round(grid.south, 5), round(grid.west, 5)], [round(grid.north, 5), round(grid.east, 5)]],
        "rows": grid.rows,
        "cols": grid.cols,
        "cells": grid.cells,
        "hours": [_iso(datetime.fromtimestamp(ts, timezone.utc)) for ts in hours],
        "layers": layers,
    }


def validate_departure(departure: datetime, now: datetime) -> None:
    if departure < now - PAST_DEPARTURE_GRACE:
        raise ForecastWindowError("The departure time is in the past. Pick a current or future time.")
    if departure > now + timedelta(days=MAX_DEPARTURE_DAYS_AHEAD):
        raise ForecastWindowError(
            f"Weather forecasts only reach {MAX_DEPARTURE_DAYS_AHEAD} days ahead. "
            "Pick an earlier departure."
        )


def _crosses_border(trip: TripRequest) -> bool:
    return bool(
        trip.origin_country
        and trip.destination_country
        and trip.origin_country.casefold() != trip.destination_country.casefold()
    )


def _find_routes(trip: TripRequest):
    try:
        return routing.find_routes(trip.origin, trip.destination)
    except NoRoadLinkError as exc:
        if not _crosses_border(trip):
            raise
        raise NoRouteError(
            f"There is no road between {trip.origin_country} and {trip.destination_country}, so a "
            "truck cannot drive this trip. The load would have to cross by sea or air, which this "
            "planner does not cover. Pick two places joined by road."
        ) from exc


def build_plan(trip: TripRequest, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    validate_departure(trip.departure, now)

    routes, truck_profile = _find_routes(trip)
    base = weather.floor_hour(trip.departure.astimezone(timezone.utc))
    last_arrival = trip.departure + timedelta(seconds=max(route.duration_s for route in routes))
    forecast_end = max(
        base + timedelta(hours=heatmap.HEATMAP_HOURS),
        weather.ceil_hour(last_arrival.astimezone(timezone.utc)),
    )
    if forecast_end > weather.forecast_horizon(now):
        raise ForecastWindowError(
            "This trip would end after the weather forecast runs out. Pick an earlier departure."
        )

    checkpoints = [build_checkpoints(route, trip.interval_mi) for route in routes]
    grid = heatmap.build_grid(routes)
    positions = [cp.position for route_cps in checkpoints for cp in route_cps]
    resolution = weather.choose_resolution(positions, CHECKPOINT_FORECAST_BUDGET)
    keys = [weather.weather_key(position, resolution) for position in positions]
    keys += [weather.weather_key(center) for center in grid.centers]
    forecasts = weather.fetch_hourly(keys, base, forecast_end)

    for route_checkpoints in checkpoints:
        _assess_checkpoints(route_checkpoints, forecasts, resolution, trip)
    summaries = [recommendation.summarize(route_cps) for route_cps in checkpoints]
    names = [f"Route {_ROUTE_IDS[i]}" for i in range(len(routes))]
    verdict = recommendation.recommend(
        [
            recommendation.Candidate(name, route.duration_s, summary)
            for name, route, summary in zip(names, routes, summaries)
        ]
    )
    rank_of = {route_index: rank for rank, route_index in enumerate(verdict.order, start=1)}

    serialized_routes = []
    for i, (route, route_cps, summary) in enumerate(zip(routes, checkpoints, summaries)):
        shape, shape_miles = _display_geometry(route)
        serialized_routes.append(
            {
                "id": _ROUTE_IDS[i],
                "name": names[i],
                "via": route.via,
                "rank": rank_of[i],
                "recommended": rank_of[i] == 1,
                "distance_mi": round(route.distance_mi, 1),
                "duration_s": round(route.duration_s),
                "arrival": _iso(trip.departure + timedelta(seconds=route.duration_s)),
                "summary": {
                    "miles_by_level": [
                        round(summary.miles_by_level[level], 1) for level in risk.RiskLevel
                    ],
                    "average_risk": round(summary.average_risk, 2),
                    "max_level": int(summary.max_level),
                },
                "shape": [_round_point(point) for point in shape],
                "checkpoints": [_serialize_checkpoint(cp, trip, shape_miles) for cp in route_cps],
                "hourly_positions": _hourly_positions(route, trip.departure, base),
            }
        )

    notices = []
    if _crosses_border(trip):
        notices.append(
            f"This trip leaves {trip.origin_country} and ends in {trip.destination_country}. "
            "Border waits, customs and permits are not included in the drive times."
        )
    if not truck_profile:
        notices.append(
            f"This trip is over {routing.VALHALLA_MAX_TRIP_MILES:.0f} miles, beyond the truck router's "
            f"range. Routes use general road data with speeds capped at "
            f"{routing.TRUCK_MAX_SPEED_MPH:.0f} mph - check truck restrictions before dispatch."
        )
    if max(route.duration_s for route in routes) > LONG_DRIVE_HOURS * 3600:
        notices.append(
            "ETAs assume continuous driving. Rest breaks are not modelled, so later "
            "checkpoints will be reached later than shown."
        )
    if len(routes) < routing.ROUTE_COUNT:
        found = "one distinct truck route exists" if len(routes) == 1 else "two distinct truck routes exist"
        notices.append(f"Only {found} between these places, so fewer than three options are shown.")

    return {
        "departure": _iso(trip.departure),
        "load_lb": trip.load_lb,
        "interval_mi": trip.interval_mi,
        "routes": serialized_routes,
        "recommendation": {
            "route_id": _ROUTE_IDS[verdict.order[0]],
            "reasons": verdict.reasons,
            "advisory": verdict.advisory,
            "advisory_level": None if verdict.advisory_level is None else int(verdict.advisory_level),
        },
        "heatmap": _serialize_heatmap(grid, forecasts, base, trip.load_lb),
        "notices": notices,
    }
