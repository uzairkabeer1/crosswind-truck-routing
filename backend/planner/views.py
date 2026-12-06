from rest_framework.response import Response
from rest_framework.views import APIView

from planner.serializers import GeocodeQuerySerializer, PlanRequestSerializer
from planner.services.geocoding import search_places
from planner.services.plan import build_plan


class HealthView(APIView):
    def get(self, request):
        return Response({"status": "ok"})


class GeocodeView(APIView):
    """GET /api/geocode/?q=chicago -> place suggestions for the autocomplete."""

    throttle_scope = "geocode"

    def get(self, request):
        serializer = GeocodeQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        return Response({"results": search_places(serializer.validated_data["q"])})


class PlanView(APIView):
    """POST /api/plan/ -> scored route options, recommendation and weather heatmap."""

    throttle_scope = "plan"

    def post(self, request):
        serializer = PlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(build_plan(serializer.to_trip()))
