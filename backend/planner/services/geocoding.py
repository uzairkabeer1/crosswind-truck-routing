"""Place search (autocomplete) backed by Photon, an OpenStreetMap geocoder."""
from django.conf import settings
from django.core.cache import cache

from planner.errors import UpstreamError
from planner.services.http import ProviderRejected, request_json

_CACHE_SECONDS = 24 * 60 * 60
_MAX_RESULTS = 6


def _label(props: dict) -> str:
    """Human-readable, de-duplicated "Name, City, State, Country" label."""
    street = props.get("street")
    if street and props.get("housenumber"):
        street = f"{props['housenumber']} {street}"
    parts = [props.get("name"), street, props.get("city"), props.get("state"), props.get("country")]
    seen: list[str] = []
    for part in parts:
        if part and part not in seen:
            seen.append(part)
    return ", ".join(seen)


def search_places(query: str) -> list[dict]:
    query = " ".join(query.split())
    cache_key = f"geocode:{query.lower()}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        payload = request_json(
            "place search",
            "GET",
            f"{settings.PHOTON_URL}/api/",
            params={"q": query, "limit": _MAX_RESULTS, "lang": "en"},
            timeout=10,
        )
    except ProviderRejected as exc:
        raise UpstreamError("Place search is unavailable right now. Please try again.") from exc

    results: list[dict] = []
    for feature in payload.get("features", []):
        coordinates = (feature.get("geometry") or {}).get("coordinates") or []
        label = _label(feature.get("properties") or {})
        if len(coordinates) < 2 or not label:
            continue
        result = {"label": label, "lat": round(coordinates[1], 6), "lon": round(coordinates[0], 6)}
        if all(existing["label"] != label for existing in results):
            results.append(result)

    cache.set(cache_key, results, _CACHE_SECONDS)
    return results
