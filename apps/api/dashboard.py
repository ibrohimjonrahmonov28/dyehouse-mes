from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.services.analytics_service import AnalyticsService


class DashboardView(APIView):
    """
    GET /api/v1/dashboard/

    Returns the current production floor snapshot:
      - summary: aggregate batch counts across all statuses
      - stages:  per-stage breakdown of IN_TRANSIT and IN_STAGE batches
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response(
            {
                "as_of": timezone.now(),
                "summary": AnalyticsService.overall_summary(),
                "stages": AnalyticsService.stage_summary(),
            }
        )


class BottleneckView(APIView):
    """
    GET /api/v1/dashboard/bottleneck/?days=30

    Returns average wait time (IN_TRANSIT) and processing time (IN_STAGE)
    per stage over the last N days. Sorted worst-bottleneck first.

    Query params:
      days  — lookback window, default 30, max 365
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        try:
            days = int(request.query_params.get("days", 30))
        except ValueError:
            days = 30
        days = max(1, min(days, 365))  # clamp to [1, 365]

        data = AnalyticsService.dwell_time_by_stage(days=days)
        return Response(data)
