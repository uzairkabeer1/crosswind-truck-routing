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
