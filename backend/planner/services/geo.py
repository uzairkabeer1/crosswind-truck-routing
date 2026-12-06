"""Small, dependency-free geodesy helpers. Distances are statute miles."""
import math
from bisect import bisect_left
from collections.abc import Sequence

EARTH_RADIUS_MI = 3958.7613
MAX_MERCATOR_LAT = 85.0

LatLon = tuple[float, float]


def haversine_miles(a: LatLon, b: LatLon) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(h)))


def bearing_degrees(a: LatLon, b: LatLon) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def destination_point(origin: LatLon, bearing_deg: float, miles: float) -> LatLon:
    """Point reached by travelling ``miles`` from ``origin`` on ``bearing_deg``."""
    lat1, lon1 = math.radians(origin[0]), math.radians(origin[1])
    brg, d = math.radians(bearing_deg), miles / EARTH_RADIUS_MI
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(brg))
    lon2 = lon1 + math.atan2(
        math.sin(brg) * math.sin(d) * math.cos(lat1),
        math.cos(d) - math.sin(lat1) * math.sin(lat2),
    )
    return math.degrees(lat2), (math.degrees(lon2) + 540) % 360 - 180


def cumulative_miles(coords: Sequence[LatLon]) -> list[float]:
    total, out = 0.0, [0.0]
    for prev, cur in zip(coords, coords[1:]):
        total += haversine_miles(prev, cur)
        out.append(total)
    return out


def interpolate(xs: Sequence[float], ys: Sequence[float], x: float) -> float:
    """Piecewise-linear lookup of ``y`` at ``x``; ``xs`` must be non-decreasing."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect_left(xs, x)
    x0, x1 = xs[i - 1], xs[i]
    if x1 == x0:
        return ys[i]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - x0) / (x1 - x0)


def point_at(coords: Sequence[LatLon], cum: Sequence[float], x: float) -> LatLon:
    """Position along a polyline at running value ``x`` of ``cum`` (miles or seconds)."""
    if x <= cum[0]:
        return coords[0]
    if x >= cum[-1]:
        return coords[-1]
    i = bisect_left(cum, x)
    span = cum[i] - cum[i - 1]
    t = 0.0 if span == 0 else (x - cum[i - 1]) / span
    (lat0, lon0), (lat1, lon1) = coords[i - 1], coords[i]
    return lat0 + (lat1 - lat0) * t, lon0 + (lon1 - lon0) * t


def decode_polyline(encoded: str, precision: int = 6) -> list[LatLon]:
    """Decode a Google-style encoded polyline (Valhalla uses 6 decimals)."""
    factor = 10**precision
    coords: list[LatLon] = []
    index = lat = lon = 0
    length = len(encoded)
    while index < length:
        for is_lon in (False, True):
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if is_lon:
                lon += delta
            else:
                lat += delta
        coords.append((lat / factor, lon / factor))
    return coords


def simplify_indices(coords: Sequence[LatLon], tolerance_mi: float) -> list[int]:
    """Douglas-Peucker simplification; returns the indices of the points to keep."""
    n = len(coords)
    if n <= 2:
        return list(range(n))

    # Project to a local flat plane (miles) - accurate enough for a tolerance check.
    cos_lat = math.cos(math.radians(sum(c[0] for c in coords) / n))
    k = math.pi / 180 * EARTH_RADIUS_MI
    xs = [c[1] * k * cos_lat for c in coords]
    ys = [c[0] * k for c in coords]

    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start < 2:
            continue
        x0, y0, dx, dy = xs[start], ys[start], xs[end] - xs[start], ys[end] - ys[start]
        seg_len_sq = dx * dx + dy * dy
        worst, worst_index = -1.0, -1
        for i in range(start + 1, end):
            px, py = xs[i] - x0, ys[i] - y0
            if seg_len_sq == 0:
                dist_sq = px * px + py * py
            else:
                t = max(0.0, min(1.0, (px * dx + py * dy) / seg_len_sq))
                ex, ey = px - t * dx, py - t * dy
                dist_sq = ex * ex + ey * ey
            if dist_sq > worst:
                worst, worst_index = dist_sq, i
        if worst > tolerance_mi * tolerance_mi:
            keep[worst_index] = True
            stack.append((start, worst_index))
            stack.append((worst_index, end))
    return [i for i, kept in enumerate(keep) if kept]


def mercator_y(lat: float) -> float:
    lat = max(-MAX_MERCATOR_LAT, min(MAX_MERCATOR_LAT, lat))
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def inverse_mercator_y(y: float) -> float:
    return math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2)
