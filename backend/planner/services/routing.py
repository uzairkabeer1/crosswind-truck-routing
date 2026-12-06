"""Three distinct route options between two places.

Two public OpenStreetMap routing engines are used:

* **Valhalla** (truck profile) for trips up to its distance limit. It honours
  truck restrictions and truck speeds.
* **OSRM** for longer trips, which the public Valhalla server refuses. OSRM has
  no truck profile, so its drive times are capped at a truck's highway speed.

Neither engine always returns three alternatives, so when one comes back short
we look for more options ourselves: first with different road preferences
(where the engine supports them), then by steering the trip through a point
offset sideways from the fastest route. A candidate is kept only if it is
meaningfully different from the routes we already have and is not an
unreasonable detour.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from django.conf import settings
from django.core.cache import cache

from planner.errors import NoRoadLinkError, NoRouteError, RemotePlaceError, UpstreamError
from planner.services import geo
from planner.services.geo import LatLon
from planner.services.http import ProviderRejected, request_json

logger = logging.getLogger(__name__)

ROUTE_COUNT = 3
MIN_TRIP_MILES = 1.0
# A router may move a point to the nearest road. Further than this and the place is not on the network.
MAX_SNAP_MILES = 30.0
# Moved this far, the point has been carried across an ocean to another road network.
OCEAN_SNAP_MILES = 500.0
VALHALLA_MAX_TRIP_MILES = 850.0  # server limit is 1,500 km of straight-line distance
TRUCK_MAX_SPEED_MPH = 65.0

_CACHE_SECONDS = 30 * 60
_MAX_DETOUR_FACTOR = 1.6  # candidates slower than this x fastest are discarded
_MAX_SHARED_FRACTION = 0.8  # candidates sharing more road than this are duplicates
_DIRECTIONS = {"North", "South", "East", "West"}
_METERS_PER_MILE = 1609.344


@dataclass
class Route:
    """A drivable route with running distance and drive time at every vertex."""

    coords: list[LatLon]
    cum_miles: list[float]
    cum_seconds: list[float]
    via: str = ""
    # Mile markers where one road/instruction ends and the next begins.
    step_miles: list[float] = field(default_factory=list)

    @property
    def distance_mi(self) -> float:
        return self.cum_miles[-1]

    @property
    def duration_s(self) -> float:
        return self.cum_seconds[-1]

    def position_at_mile(self, mile: float) -> LatLon:
        return geo.point_at(self.coords, self.cum_miles, mile)

    def position_at_second(self, second: float) -> LatLon:
        return geo.point_at(self.coords, self.cum_seconds, second)

    def seconds_at_mile(self, mile: float) -> float:
        return geo.interpolate(self.cum_miles, self.cum_seconds, mile)

    def sample(self, count: int) -> list[LatLon]:
        step = self.distance_mi / max(1, count - 1)
        return [self.position_at_mile(i * step) for i in range(count)]


def _monotonic(values: list[float]) -> list[float]:
    """Remove float noise so time never runs backwards along a route."""
    for i in range(1, len(values)):
        if values[i] < values[i - 1]:
            values[i] = values[i - 1]
    return values


def _join_roads(names: list[str], limit: int = 2) -> str:
    unique = list(dict.fromkeys(name for name in names if name))
    return " & ".join(unique[:limit])


# --- Valhalla (truck profile) ---------------------------------------------------


class ValhallaEngine:
    name = "valhalla"
    is_truck_profile = True
    preference_variants = ({"use_highways": 0.0}, {"use_tolls": 0.0}, {"shortest": True})

    def routes(
        self,
        points: list[LatLon],
        alternates: int = 0,
        preferences: dict | None = None,
    ) -> list[Route]:
        locations = [{"lat": lat, "lon": lon, "type": "break"} for lat, lon in points]
        for location in locations[1:-1]:
            # Pass through intermediate points without stopping or turning around.
            location["type"] = "through"
        body = {
            "locations": locations,
            "costing": "truck",
            "units": "miles",
            "alternates": alternates,
            "directions_type": "maneuvers",
        }
        if preferences:
            body["costing_options"] = {"truck": preferences}
        try:
            payload = request_json(
                "routing", "POST", f"{settings.VALHALLA_URL}/route", json=body, timeout=60
            )
        except ProviderRejected as exc:
            raise self._explain(exc) from exc
        trips = [payload["trip"], *(alt["trip"] for alt in payload.get("alternates", []))]
        return [self._parse(trip) for trip in trips]

    @staticmethod
    def _explain(exc: ProviderRejected) -> NoRouteError:
        code = exc.payload.get("error_code")
        if code in (170, 171):
            return NoRouteError(
                "We couldn't find a truck-accessible road near one of these places. "
                "Try a more specific address or a nearby town."
            )
        if code == 154:
            return NoRouteError("These places are too far apart to route in one trip.")
        return NoRouteError(
            "No drivable truck route connects these two places. "
            "Check that both are reachable by road."
        )

    @staticmethod
    def _road_name(maneuver: dict) -> str | None:
        """First street name without its travel direction ("I 65 South" -> "I 65")."""
        names = maneuver.get("street_names") or []
        if not names:
            return None
        words = names[0].split()
        if len(words) > 1 and words[-1] in _DIRECTIONS:
            words.pop()
        return " ".join(words)

    def _parse(self, trip: dict) -> Route:
        coords: list[LatLon] = []
        seconds: list[float] = []
        step_miles: list[float] = []
        miles_by_road: dict[str, float] = {}

        for leg in trip["legs"]:
            points = geo.decode_polyline(leg["shape"])
            miles = geo.cumulative_miles(points)
            leg_seconds = [0.0] * len(points)
            mile_offset = step_miles[-1] if step_miles else 0.0
            for maneuver in leg["maneuvers"]:
                begin, end = maneuver["begin_shape_index"], maneuver["end_shape_index"]
                span = miles[end] - miles[begin]
                # Spread the maneuver's drive time over its vertices by distance.
                for i in range(begin + 1, end + 1):
                    share = (miles[i] - miles[begin]) / span if span else 1.0
                    leg_seconds[i] = leg_seconds[begin] + maneuver["time"] * share
                step_miles.append(mile_offset + miles[end])
                road = self._road_name(maneuver)
                if road:
                    miles_by_road[road] = miles_by_road.get(road, 0.0) + span

            time_offset = seconds[-1] if seconds else 0.0
            skip = 1 if coords else 0  # consecutive legs share their joining point
            coords.extend(points[skip:])
            seconds.extend(time_offset + s for s in leg_seconds[skip:])

        if len(coords) < 2:
            raise UpstreamError("The routing service returned an empty route.")
        main_roads = sorted(miles_by_road, key=miles_by_road.get, reverse=True)
        return Route(
            coords,
            geo.cumulative_miles(coords),
            _monotonic(seconds),
            via=_join_roads(main_roads),
            step_miles=step_miles,
        )


# --- OSRM (long-haul fallback) ---------------------------------------------------


class OsrmEngine:
    name = "osrm"
    is_truck_profile = False
    preference_variants: tuple[dict, ...] = ()

    def routes(
        self,
        points: list[LatLon],
        alternates: int = 0,
        preferences: dict | None = None,
    ) -> list[Route]:
        path = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
        params = {
            "alternatives": alternates or "false",
            "overview": "full",
            "geometries": "polyline6",
            "annotations": "duration,distance",
            "steps": "true",
            "continue_straight": "true",
        }
        try:
            payload = request_json(
                "routing",
                "GET",
                f"{settings.OSRM_URL}/route/v1/driving/{path}",
                params=params,
                timeout=60,
            )
        except ProviderRejected as exc:
            # OSRM covers every public road, so "no route" means the places are not joined by land.
            raise NoRoadLinkError() from exc
        return [self._parse(route) for route in payload.get("routes", [])]

    @staticmethod
    def _parse(route: dict) -> Route:
        coords = geo.decode_polyline(route["geometry"])
        durations = [d for leg in route["legs"] for d in leg["annotation"]["duration"]]
        distances = [d for leg in route["legs"] for d in leg["annotation"]["distance"]]
        if len(coords) < 2 or len(durations) != len(coords) - 1:
            raise UpstreamError("The routing service returned an unusable route.")

        seconds = [0.0]
        for duration, meters in zip(durations, distances):
            # OSRM times are for cars; a loaded truck does not cruise above ~65 mph.
            truck_floor = meters / _METERS_PER_MILE / TRUCK_MAX_SPEED_MPH * 3600
            seconds.append(seconds[-1] + max(duration, truck_floor))

        step_miles, total = [], 0.0
        for leg in route["legs"]:
            for step in leg["steps"]:
                total += step["distance"] / _METERS_PER_MILE
                step_miles.append(total)
        roads = [name.strip() for leg in route["legs"] for name in leg.get("summary", "").split(",")]
        return Route(
            coords, geo.cumulative_miles(coords), seconds, via=_join_roads(roads), step_miles=step_miles
        )


# --- Picking distinct options ------------------------------------------------------


def _shared_fraction(candidate: Route, existing: Route) -> float:
    """Fraction of ``candidate`` that runs along ``existing`` (0 = disjoint, 1 = same)."""
    reference = existing.sample(300)
    tolerance = max(1.0, existing.distance_mi / 300)
    probes = candidate.sample(60)
    near = sum(
        1 for p in probes if any(geo.haversine_miles(p, r) <= tolerance for r in reference)
    )
    return near / len(probes)


def _is_distinct(candidate: Route, accepted: list[Route]) -> bool:
    fastest = min(route.duration_s for route in accepted)
    if candidate.duration_s > fastest * _MAX_DETOUR_FACTOR + 600:
        return False
    return all(
        _shared_fraction(candidate, route) < _MAX_SHARED_FRACTION
        and _shared_fraction(route, candidate) < _MAX_SHARED_FRACTION
        for route in accepted
    )


def _add_distinct(accepted: list[Route], candidates: list[Route]) -> None:
    for candidate in sorted(candidates, key=lambda route: route.duration_s):
        if len(accepted) >= ROUTE_COUNT:
            return
        if _is_distinct(candidate, accepted):
            accepted.append(candidate)


def _attempt(engine, points: list[LatLon], preferences: dict | None = None) -> list[Route]:
    """Best-effort request used while hunting for extra options."""
    try:
        return engine.routes(points, preferences=preferences)
    except (NoRouteError, UpstreamError) as exc:
        logger.info("Alternative route candidate failed: %s", exc)
        return []


def _via_points(route: Route, origin: LatLon, destination: LatLon) -> list[LatLon]:
    """Points offset sideways from the route, used to force a different corridor."""
    straight = geo.haversine_miles(origin, destination)
    offset = max(3.0, min(250.0, straight * 0.15))
    heading = geo.bearing_degrees(origin, destination)
    points = []
    for fraction in (0.5, 0.33, 0.67):
        anchor = route.position_at_mile(route.distance_mi * fraction)
        for side in (90, -90):
            points.append(geo.destination_point(anchor, heading + side, offset))
    return points


def _route_through(engine, origin: LatLon, via: LatLon, destination: LatLon) -> list[Route]:
    """Route through the corridor around ``via`` without a visible detour to it.

    An arbitrary point usually sits on a minor road, so routing through it adds
    a spur off the highway. We therefore route through it once as a draft, find
    the longest road the draft uses on its approach to the point, and route
    again through the middle of that road - a point the truck drives straight
    past.
    """
    draft = _attempt(engine, [origin, via, destination])
    if not draft:
        return []
    route = draft[0]
    nearest = min(range(len(route.coords)), key=lambda i: geo.haversine_miles(route.coords[i], via))
    via_mile = route.cum_miles[nearest]

    best_start, best_length = 0.0, 0.0
    previous = 0.0
    for boundary in route.step_miles:
        start, previous = previous, boundary
        if start >= via_mile * 0.4 and boundary <= via_mile and boundary - start > best_length:
            best_start, best_length = start, boundary - start
    if best_length < 2.0:
        return draft
    anchor = route.position_at_mile(best_start + best_length / 2)
    return _attempt(engine, [origin, anchor, destination]) or draft


def _check_ends(route: Route, origin: LatLon, destination: LatLon) -> None:
    """Reject a route that does not really start and end where the user asked.

    A router answers every request by moving each point to the nearest road it
    can use. Ask for California to Iran and it "starts" the route in Portugal,
    the nearest road that connects to Iran. A move that large means no road joins
    the two places. A smaller one means the point is on land but far from any road.
    """
    for end, asked, used in (
        ("origin", origin, route.coords[0]),
        ("destination", destination, route.coords[-1]),
    ):
        moved = geo.haversine_miles(asked, used)
        if moved >= OCEAN_SNAP_MILES:
            raise NoRoadLinkError(end)
        if moved > MAX_SNAP_MILES:
            # Still the same landmass: wilderness, or the centre point of a large region.
            raise RemotePlaceError(end, moved)


def _explain_failure(engine, origin: LatLon, destination: LatLon) -> None:
    """Raise NoRoadLinkError if the truck router failed because water separates the places.

    The truck router only says that it found nothing. The general router always
    answers, and where it puts the two ends shows whether a road link exists.
    """
    if isinstance(engine, OsrmEngine):
        return
    try:
        probe = OsrmEngine().routes([origin, destination])
    except UpstreamError:
        return
    if probe:
        _check_ends(probe[0], origin, destination)


def find_routes(origin: LatLon, destination: LatLon) -> tuple[list[Route], bool]:
    """Up to three distinct routes, fastest first, and whether truck routing was used."""
    straight = geo.haversine_miles(origin, destination)
    if straight < MIN_TRIP_MILES:
        raise NoRouteError(
            "Origin and destination are practically the same place. Pick two different locations."
        )

    cache_key = "routes:" + ":".join(f"{value:.4f}" for value in (*origin, *destination))
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    engine = ValhallaEngine() if straight <= VALHALLA_MAX_TRIP_MILES else OsrmEngine()
    ends = [origin, destination]
    try:
        routes = engine.routes(ends, alternates=ROUTE_COUNT - 1)[:ROUTE_COUNT]
    except NoRouteError:
        _explain_failure(engine, origin, destination)
        raise
    if not routes:
        raise NoRouteError("No drivable route connects these two places.")
    _check_ends(routes[0], origin, destination)

    if len(routes) < ROUTE_COUNT and engine.preference_variants:
        with ThreadPoolExecutor(max_workers=3) as pool:
            batches = pool.map(lambda prefs: _attempt(engine, ends, prefs), engine.preference_variants)
            _add_distinct(routes, [route for batch in batches for route in batch])

    if len(routes) < ROUTE_COUNT:
        vias = _via_points(routes[0], origin, destination)
        # Try the two mid-route offsets first; only widen the search if they fail.
        for batch_start in range(0, len(vias), 2):
            pair = vias[batch_start : batch_start + 2]
            with ThreadPoolExecutor(max_workers=2) as pool:
                batches = pool.map(lambda via: _route_through(engine, origin, via, destination), pair)
                _add_distinct(routes, [route for batch in batches for route in batch])
            if len(routes) >= ROUTE_COUNT:
                break

    routes.sort(key=lambda route: route.duration_s)
    result = (routes, engine.is_truck_profile)
    cache.set(cache_key, result, _CACHE_SECONDS)
    return result
