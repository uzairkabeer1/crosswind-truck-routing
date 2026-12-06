"""Hourly forecasts from Open-Meteo for many points at once.

Units are requested directly in the brief's units: wind in mph, rain and snow
in inches per hour.
"""
import logging
from bisect import bisect_left
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.core.cache import cache

from planner.errors import UpstreamBusyError, UpstreamError
from planner.services import geo
from planner.services.geo import LatLon
from planner.services.http import ProviderRejected, request_json

logger = logging.getLogger(__name__)

FORECAST_DAYS = 16  # how far ahead Open-Meteo forecasts
EXACT_RESOLUTION = 0.01  # degrees, ~0.7 mi: far finer than any forecast model
_RESOLUTIONS = (EXACT_RESOLUTION, 0.05, 0.1, 0.2, 0.25, 0.5, 1.0)
_CHUNK_SIZE = 100
# The free tier allows ~600 locations a minute, so a rate-limited call is worth waiting for.
_RETRY_DELAYS_S = (3.0, 8.0, 20.0)  # locations per request
_CACHE_SECONDS = 30 * 60
_HOURLY_FIELDS = (
    "wind_speed_10m",
    "wind_gusts_10m",
    "rain",
    "showers",
    "snowfall",
    "temperature_2m",
)


@dataclass(frozen=True)
class Hourly:
    """Forecast series for one point. ``times`` are unix seconds, one per hour."""

    times: tuple[int, ...]
    wind_mph: tuple[float, ...]
    gust_mph: tuple[float, ...]
    rain_in: tuple[float, ...]  # rain + showers that fell in the hour ending at ``times[i]``
    snow_in: tuple[float, ...]  # snowfall in the hour ending at ``times[i]``
    temp_f: tuple[float, ...]


@dataclass(frozen=True)
class Conditions:
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float
    temp_f: float


def weather_key(point: LatLon, resolution: float = EXACT_RESOLUTION) -> LatLon:
    """Forecast lookup key: the point snapped to a ``resolution``-degree grid."""
    return (
        round(round(point[0] / resolution) * resolution, 2),
        round(round(point[1] / resolution) * resolution, 2),
    )


def choose_resolution(points: Iterable[LatLon], budget: int) -> float:
    """Finest lookup grid that keeps the number of distinct forecasts within ``budget``.

    Normal trips get an individual forecast for every checkpoint. Only very long
    trips sampled very densely fall back to a coarser grid, which is still no
    coarser than the 0.25 degree global models behind multi-day forecasts until
    the trip is thousands of miles long.
    """
    points = list(points)
    for resolution in _RESOLUTIONS:
        if len({weather_key(point, resolution) for point in points}) <= budget:
            return resolution
    return _RESOLUTIONS[-1]


def forecast_horizon(now: datetime) -> datetime:
    """Last instant covered by the forecast."""
    midnight = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight + timedelta(days=FORECAST_DAYS) - timedelta(hours=1)


def conditions_at(series: Hourly, timestamp: float) -> Conditions:
    """Weather the truck meets when it is at this point at ``timestamp``.

    Wind and temperature are instantaneous values, interpolated between the two
    surrounding hours. Rain and snow are hourly totals, so we take the total of
    the clock hour the timestamp falls in - which is already a rate in in/hr.
    """
    times = series.times
    hour_index = min(len(times) - 1, bisect_left(times, timestamp))
    before = max(0, hour_index - 1) if times[hour_index] > timestamp else hour_index
    return Conditions(
        wind_mph=geo.interpolate(times, series.wind_mph, timestamp),
        gust_mph=max(series.gust_mph[before], series.gust_mph[hour_index]),
        rain_in_hr=series.rain_in[hour_index],
        snow_in_hr=series.snow_in[hour_index],
        temp_f=geo.interpolate(times, series.temp_f, timestamp),
    )


def _parse_location(entry: dict) -> Hourly:
    hourly = entry.get("hourly") or {}
    columns = [hourly.get(field) for field in ("time", *_HOURLY_FIELDS)]
    if any(not column for column in columns) or any(
        value is None for column in columns for value in column
    ):
        raise UpstreamError(
            "The weather forecast is incomplete for part of this trip. Please try again shortly."
        )
    times, wind, gust, rain, showers, snow, temp = columns
    return Hourly(
        times=tuple(times),
        wind_mph=tuple(wind),
        gust_mph=tuple(gust),
        rain_in=tuple(r + s for r, s in zip(rain, showers)),
        snow_in=tuple(snow),
        temp_f=tuple(temp),
    )


def _fetch_chunk(points: list[LatLon], start_date: str, end_date: str) -> list[Hourly]:
    params = {
        "latitude": ",".join(f"{lat:.2f}" for lat, _ in points),
        "longitude": ",".join(f"{lon:.2f}" for _, lon in points),
        "hourly": ",".join(_HOURLY_FIELDS),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "temperature_unit": "fahrenheit",
        "timeformat": "unixtime",
        "timezone": "GMT",
        "start_date": start_date,
        "end_date": end_date,
    }
    if settings.OPEN_METEO_API_KEY:
        params["apikey"] = settings.OPEN_METEO_API_KEY
    try:
        payload = request_json(
            "weather",
            "GET",
            f"{settings.OPEN_METEO_URL}/v1/forecast",
            params=params,
            timeout=30,
            retry_delays=_RETRY_DELAYS_S,
        )
    except ProviderRejected as exc:
        reason = str(exc.payload.get("reason", ""))
        logger.warning("Open-Meteo rejected the request: %s", reason)
        if "limit" in reason.lower():
            raise UpstreamBusyError(
                "The weather service is busy right now. Please wait a minute and try again."
            ) from exc
        raise UpstreamError("The weather service could not provide a forecast for this trip.") from exc

    entries = payload if isinstance(payload, list) else [payload]
    if len(entries) != len(points):
        raise UpstreamError("The weather service returned an unexpected response.")
    return [_parse_location(entry) for entry in entries]


def fetch_hourly(keys: Iterable[LatLon], start: datetime, end: datetime) -> dict[LatLon, Hourly]:
    """Hourly forecasts covering ``start``..``end`` (UTC) for each lookup key.

    Whole UTC days are requested and each series is cached, so re-planning the
    same trip with another departure time that day, load or sampling interval
    costs few or no new lookups.
    """
    start_date, end_date = f"{start:%Y-%m-%d}", f"{end:%Y-%m-%d}"
    keys = sorted(set(keys))

    def cache_key(key: LatLon) -> str:
        return f"wx:{key[0]:.2f}:{key[1]:.2f}:{start_date}:{end_date}"

    cached = cache.get_many([cache_key(key) for key in keys])
    result = {key: cached[cache_key(key)] for key in keys if cache_key(key) in cached}
    missing = [key for key in keys if key not in result]
    if not missing:
        return result

    chunks = [missing[i : i + _CHUNK_SIZE] for i in range(0, len(missing), _CHUNK_SIZE)]
    with ThreadPoolExecutor(max_workers=min(4, len(chunks))) as pool:
        fetched = list(pool.map(lambda chunk: _fetch_chunk(chunk, start_date, end_date), chunks))

    fresh = {key: series for chunk, batch in zip(chunks, fetched) for key, series in zip(chunk, batch)}
    cache.set_many({cache_key(key): series for key, series in fresh.items()}, _CACHE_SECONDS)
    result.update(fresh)
    return result


def floor_hour(moment: datetime) -> datetime:
    return moment.replace(minute=0, second=0, microsecond=0)


def ceil_hour(moment: datetime) -> datetime:
    floored = floor_hour(moment)
    return floored if floored == moment else floored + timedelta(hours=1)

