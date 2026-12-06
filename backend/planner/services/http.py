"""Thin wrapper around ``requests`` with retries and uniform error handling."""
import logging
import time

import requests
from django.conf import settings

from planner.errors import UpstreamBusyError, UpstreamError

logger = logging.getLogger(__name__)

_session = requests.Session()
DEFAULT_RETRY_DELAYS_S = (1.0, 3.0)  # two retries, then give up
_TRANSIENT_STATUS = {429, 500, 502, 503, 504}


class ProviderRejected(Exception):
    """The provider answered with a 4xx that describes a problem with the request."""

    def __init__(self, status_code: int, payload: dict):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.payload = payload


def request_json(
    provider: str,
    method: str,
    url: str,
    *,
    timeout: float = 30,
    retry_delays: tuple[float, ...] = DEFAULT_RETRY_DELAYS_S,
    **kwargs,
):
    """Call a JSON API, retrying transient failures.

    Raises ``ProviderRejected`` for non-transient 4xx responses (the caller knows
    how to explain those) and ``UpstreamError`` for everything else.
    """
    headers = {"User-Agent": settings.HTTP_USER_AGENT, **kwargs.pop("headers", {})}
    last_status: int | None = None

    for attempt in range(len(retry_delays) + 1):
        if attempt:
            time.sleep(retry_delays[attempt - 1])
        try:
            response = _session.request(method, url, timeout=timeout, headers=headers, **kwargs)
        except requests.RequestException as exc:
            logger.warning("%s request failed (attempt %d): %s", provider, attempt + 1, exc)
            last_status = None
            continue

        last_status = response.status_code
        if response.status_code in _TRANSIENT_STATUS:
            logger.warning("%s returned HTTP %d (attempt %d)", provider, last_status, attempt + 1)
            continue

        try:
            payload = response.json()
        except ValueError as exc:
            raise UpstreamError(f"The {provider} service returned an unreadable response.") from exc

        if response.status_code >= 400:
            raise ProviderRejected(response.status_code, payload if isinstance(payload, dict) else {})
        return payload

    if last_status == 429:
        raise UpstreamBusyError(
            f"The {provider} service is busy right now. Please wait a minute and try again."
        )
    raise UpstreamError(f"The {provider} service is not responding. Please try again shortly.")
