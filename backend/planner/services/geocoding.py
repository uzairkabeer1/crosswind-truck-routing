"""Place search (autocomplete) backed by Photon, an OpenStreetMap geocoder."""
from django.conf import settings
from django.core.cache import cache

from planner.errors import UpstreamError
from planner.services.http import ProviderRejected, request_json

_CACHE_SECONDS = 24 * 60 * 60
_MAX_RESULTS = 6
# A country or state resolves to its centre point, often wilderness. A trip needs a real place.
_TOO_BROAD = {"country", "state"}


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


def search_places(query: str) -> dict:
    """Matches for the query, or the name of the country or state it matched instead."""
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

    features = payload.get("features", [])
    top = (features[0].get("properties") or {}) if features else {}
    if top.get("type") in _TOO_BROAD:
        # Offering lookalike towns under a country name would only mislead.
        answer = {"results": [], "too_broad": top.get("name") or query}
        cache.set(cache_key, answer, _CACHE_SECONDS)
        return answer

    results: list[dict] = []
    for feature in features:
        coordinates = (feature.get("geometry") or {}).get("coordinates") or []
        props = feature.get("properties") or {}
        label = _label(props)
        if len(coordinates) < 2 or not label or props.get("type") in _TOO_BROAD:
            continue
        result = {
            "label": label,
            "lat": round(coordinates[1], 6),
            "lon": round(coordinates[0], 6),
            "country": props.get("country") or "",
        }
        if all(existing["label"] != label for existing in results):
            results.append(result)

    answer = {"results": results, "too_broad": None}
    cache.set(cache_key, answer, _CACHE_SECONDS)
    return answer
