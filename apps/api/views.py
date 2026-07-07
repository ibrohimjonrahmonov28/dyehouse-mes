"""
API views — DRF ViewSets.

StageViewSet: read-only for all authenticated users.
BatchViewSet: full CRUD-like access, but state changes only via @action endpoints.

Permission matrix:
  Action              | Admin | Operator | Viewer
  --------------------|-------|----------|-------
  list/retrieve       |  ✓    |    ✓     |   ✓
  create              |  ✓    |    ✗     |   ✗
  send/accept/...     |  ✓    |    ✓     |   ✗
  history             |  ✓    |    ✓     |   ✓
"""

from rest_framework import serializers as drf_serializers
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.core.models import Batch, Stage
from apps.services.batch_service import BatchService
from apps.services.exceptions import BatchAlreadyProcessedError, BatchTransitionError

from .permissions import IsAdminRole, IsOperatorOrAdmin
from .serializers import (
    AcceptInputSerializer,
    BatchCreateSerializer,
    BatchDetailSerializer,
    BatchListSerializer,
    BatchTransitionSerializer,
    CompleteStageInputSerializer,
    FinishInputSerializer,
    RejectInputSerializer,
    ReturnInputSerializer,
    SendInputSerializer,
    StageSerializer,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TRANSITION_ERRORS = (BatchTransitionError, BatchAlreadyProcessedError)


def _transition_error_response(exc: Exception) -> Response:
    """Turn a service-layer transition error into a 409 Conflict response."""
    return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)


# ---------------------------------------------------------------------------
# StageViewSet
# ---------------------------------------------------------------------------


class StageViewSet(viewsets.ReadOnlyModelViewSet):
    """List and retrieve production stages. Active-only by default."""

    serializer_class = StageSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):  # type: ignore[override]
        qs = Stage.objects.all()
        # ?active=true filters to active stages only (useful for send/return dropdowns)
        active = self.request.query_params.get("active")
        if active and active.lower() == "true":
            qs = qs.filter(is_active=True)
        return qs.order_by("name")


# ---------------------------------------------------------------------------
# BatchViewSet
# ---------------------------------------------------------------------------


class BatchViewSet(viewsets.ModelViewSet):
    """
    CRUD + state-transition actions for batches.

    PUT/PATCH/DELETE are disabled — batch base data is edited via Django admin,
    and state changes go through the explicit action endpoints below.
    """

    http_method_names = ["get", "post", "head", "options"]  # no PUT/PATCH/DELETE

    def get_queryset(self):  # type: ignore[override]
        qs = Batch.objects.select_related("current_stage", "created_by")

        # Simple query-param filtering — no django-filter dependency needed at this scale
        if (status_param := self.request.query_params.get("status")):
            qs = qs.filter(status=status_param)
        if (stage_param := self.request.query_params.get("stage")):
            qs = qs.filter(current_stage__code=stage_param.upper())
        if (customer_param := self.request.query_params.get("customer")):
            qs = qs.filter(customer__icontains=customer_param)

        return qs.order_by("-created_at")

    def get_serializer_class(self):  # type: ignore[override]
        if self.action == "create":
            return BatchCreateSerializer
        if self.action == "retrieve":
            return BatchDetailSerializer
        return BatchListSerializer

    def get_permissions(self):  # type: ignore[override]
        if self.action == "create":
            return [IsAuthenticated(), IsAdminRole()]
        if self.action in ("send", "accept", "complete_stage", "return_batch", "finish", "reject"):
            return [IsAuthenticated(), IsOperatorOrAdmin()]
        # list, retrieve, history — any authenticated user
        return [IsAuthenticated()]

    def perform_create(self, serializer: drf_serializers.BaseSerializer) -> None:
        serializer.save(created_by=self.request.user)

    # ------------------------------------------------------------------
    # Transition actions
    # ------------------------------------------------------------------

    @action(detail=True, methods=["post"])
    def send(self, request: Request, pk: str | None = None) -> Response:
        """Send batch to a stage. Batch must be PENDING or IN_STAGE."""
        batch = self.get_object()
        inp = SendInputSerializer(data=request.data)
        inp.is_valid(raise_exception=True)
        try:
            transition = BatchService.send_to_stage(
                batch,
                inp.validated_data["to_stage"],
                request.user,  # type: ignore[arg-type]
                notes=inp.validated_data["notes"],
            )
        except _TRANSITION_ERRORS as exc:
            return _transition_error_response(exc)
        return Response(BatchTransitionSerializer(transition).data)

    @action(detail=True, methods=["post"])
    def accept(self, request: Request, pk: str | None = None) -> Response:
        """Accept batch at current stage. Batch must be IN_TRANSIT."""
        batch = self.get_object()
        inp = AcceptInputSerializer(data=request.data)
        inp.is_valid(raise_exception=True)
        try:
            transition = BatchService.accept_at_stage(
                batch,
                request.user,  # type: ignore[arg-type]
                notes=inp.validated_data["notes"],
            )
        except _TRANSITION_ERRORS as exc:
            return _transition_error_response(exc)
        return Response(BatchTransitionSerializer(transition).data)

    @action(detail=True, methods=["post"], url_path="complete-stage")
    def complete_stage(self, request: Request, pk: str | None = None) -> Response:
        """Mark work at current stage as done. Batch goes back to PENDING.

        Optionally record output measurements (weight, width, etc.).
        """
        batch = self.get_object()
        inp = CompleteStageInputSerializer(data=request.data)
        inp.is_valid(raise_exception=True)
        try:
            transition = BatchService.complete_at_stage(
                batch,
                request.user,  # type: ignore[arg-type]
                measurements=inp.validated_data["measurements"],
                notes=inp.validated_data["notes"],
            )
        except _TRANSITION_ERRORS as exc:
            return _transition_error_response(exc)
        return Response(BatchTransitionSerializer(transition).data)

    @action(detail=True, methods=["post"], url_path="return")
    def return_batch(self, request: Request, pk: str | None = None) -> Response:
        """Return batch to any stage (e.g. colour wrong → back to BOYASH)."""
        batch = self.get_object()
        inp = ReturnInputSerializer(data=request.data)
        inp.is_valid(raise_exception=True)
        try:
            transition = BatchService.return_to_previous(
                batch,
                inp.validated_data["to_stage"],
                request.user,  # type: ignore[arg-type]
                reason=inp.validated_data["reason"],
            )
        except _TRANSITION_ERRORS as exc:
            return _transition_error_response(exc)
        return Response(BatchTransitionSerializer(transition).data)

    @action(detail=True, methods=["post"])
    def finish(self, request: Request, pk: str | None = None) -> Response:
        """Finalize a batch — all stages complete. Status → COMPLETED."""
        batch = self.get_object()
        inp = FinishInputSerializer(data=request.data)
        inp.is_valid(raise_exception=True)
        try:
            transition = BatchService.mark_completed(
                batch,
                request.user,  # type: ignore[arg-type]
                measurements=inp.validated_data["measurements"],
                notes=inp.validated_data["notes"],
            )
        except _TRANSITION_ERRORS as exc:
            return _transition_error_response(exc)
        return Response(BatchTransitionSerializer(transition).data)

    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        """Mark batch as rejected (brak)."""
        batch = self.get_object()
        inp = RejectInputSerializer(data=request.data)
        inp.is_valid(raise_exception=True)
        try:
            transition = BatchService.reject(
                batch,
                request.user,  # type: ignore[arg-type]
                reason=inp.validated_data["reason"],
            )
        except _TRANSITION_ERRORS as exc:
            return _transition_error_response(exc)
        return Response(BatchTransitionSerializer(transition).data)

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------

    @action(detail=True, methods=["get"])
    def history(self, request: Request, pk: str | None = None) -> Response:
        """Full audit log for a batch, oldest-first."""
        batch = self.get_object()
        transitions = (
            batch.transitions
            .select_related("from_stage", "to_stage", "actor")
            .order_by("timestamp")  # chronological for timeline view
        )
        return Response(BatchTransitionSerializer(transitions, many=True).data)
