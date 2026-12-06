"""Domain errors and their translation into API responses.

Every failure the user can hit is mapped to a short, actionable message in a
``{"detail": ...}`` body so the frontend never has to show a raw stack trace.
"""
import logging

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


class PlannerError(Exception):
    """Base class for errors that are safe to show to the user."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NoRouteError(PlannerError):
    """The routing provider could not connect the two places by road."""

    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY


class NoRoadLinkError(NoRouteError):
    """No road joins the two places: water lies between them."""

    def __init__(self, unreachable: str | None = None):
        start = (
            f"No road reaches the {unreachable} from the other end of this trip"
            if unreachable
            else "No road joins these two places"
        )
        super().__init__(
            f"{start}, so a truck cannot drive it. The load would have to go part of the way by "
            "sea or air, which this planner does not cover. Pick two places joined by road."
        )
        self.unreachable = unreachable


class RemotePlaceError(NoRouteError):
    """One end of the trip is on land but nowhere near a road (a country's centre point, say)."""

    def __init__(self, end: str, miles: float):
        super().__init__(
            f"The {end} is about {miles:.0f} miles from the nearest road a truck can use. "
            "Pick a town or a street address there."
        )


class ForecastWindowError(PlannerError):
    """The trip extends past the period the weather forecast covers."""

    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY


class UpstreamError(PlannerError):
    """A third-party provider failed or returned something unusable."""

    status_code = status.HTTP_502_BAD_GATEWAY


class UpstreamBusyError(UpstreamError):
    """A third-party provider is rate limiting us."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE


def exception_handler(exc, context):
    if isinstance(exc, PlannerError):
        return Response({"detail": exc.message}, status=exc.status_code)

    response = drf_exception_handler(exc, context)
    if response is not None:
        return response

    logger.exception("Unhandled error in %s", context.get("view"))
    return Response(
        {"detail": "Something went wrong on our side. Please try again."},
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
