"""
API serializers.

Three categories:
  1. Model serializers — read output (Stage, Batch list/detail, BatchTransition)
  2. Write serializer — Batch creation
  3. Action input serializers — each transition action has its own input schema

Action serializers are plain Serializer subclasses (not ModelSerializer) because
they don't map directly to a model — they're just validated input for a service call.
"""

from rest_framework import serializers

from apps.core.models import Batch, BatchTransition, Stage

# ---------------------------------------------------------------------------
# Stage
# ---------------------------------------------------------------------------


class StageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Stage
        fields = ["id", "code", "name", "is_active"]


# ---------------------------------------------------------------------------
# BatchTransition (audit log — read only)
# ---------------------------------------------------------------------------


class BatchTransitionSerializer(serializers.ModelSerializer):
    action_display = serializers.CharField(source="get_action_display", read_only=True)
    from_stage_name = serializers.CharField(
        source="from_stage.name", default=None, read_only=True
    )
    to_stage_name = serializers.CharField(
        source="to_stage.name", default=None, read_only=True
    )
    actor_username = serializers.CharField(source="actor.username", read_only=True)

    class Meta:
        model = BatchTransition
        fields = [
            "id",
            "action",
            "action_display",
            "from_stage",
            "from_stage_name",
            "to_stage",
            "to_stage_name",
            "actor",
            "actor_username",
            "timestamp",
            "measurements",
            "notes",
        ]


# ---------------------------------------------------------------------------
# Batch — list view (lighter payload for table/dashboard)
# ---------------------------------------------------------------------------


class BatchListSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    current_stage_code = serializers.CharField(
        source="current_stage.code", default=None, read_only=True
    )
    current_stage_name = serializers.CharField(
        source="current_stage.name", default=None, read_only=True
    )

    class Meta:
        model = Batch
        fields = [
            "id",
            "code",
            "customer",
            "color_code",
            "fabric_type",
            "weight_kg",
            "status",
            "status_display",
            "current_stage",
            "current_stage_code",
            "current_stage_name",
            "created_at",
        ]


# ---------------------------------------------------------------------------
# Batch — detail view (full info + nested stage)
# ---------------------------------------------------------------------------


class BatchDetailSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    current_stage = StageSerializer(read_only=True)
    created_by_username = serializers.CharField(
        source="created_by.username", read_only=True
    )

    class Meta:
        model = Batch
        fields = [
            "id",
            "code",
            "artikul",
            "customer",
            "color_code",
            "fabric_type",
            "weight_kg",
            "rasm",
            "en_sm",
            "gramaj",
            "rolik_soni",
            "pus_fein",
            "lot",
            "ip_turu",
            "ip_takribi",
            "ip_uzunluk",
            "jarayon",
            "diqqat",
            "status",
            "status_display",
            "current_stage",
            "created_by",
            "created_by_username",
            "created_at",
        ]


# ---------------------------------------------------------------------------
# Batch — create (admin only)
# ---------------------------------------------------------------------------


class BatchCreateSerializer(serializers.ModelSerializer):
    """Only the fields an admin fills in when creating a new batch.

    status and current_stage are managed by the service layer — not accepted here.
    created_by is set from request.user in the view's perform_create().
    """

    class Meta:
        model = Batch
        fields = [
            "code", "artikul", "customer", "color_code", "fabric_type", "weight_kg",
            "rasm", "en_sm", "gramaj", "rolik_soni",
            "pus_fein", "lot", "ip_turu", "ip_takribi", "ip_uzunluk",
            "jarayon", "diqqat",
        ]

    def to_representation(self, instance: Batch) -> dict:  # type: ignore[override]
        # After creation, return the full detail representation
        return BatchDetailSerializer(instance, context=self.context).data


# ---------------------------------------------------------------------------
# Action input serializers
# ---------------------------------------------------------------------------


class SendInputSerializer(serializers.Serializer):
    to_stage = serializers.PrimaryKeyRelatedField(
        queryset=Stage.objects.filter(is_active=True),
        help_text="ID of the stage to send to",
    )
    notes = serializers.CharField(required=False, default="", allow_blank=True)


class AcceptInputSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, default="", allow_blank=True)


class CompleteStageInputSerializer(serializers.Serializer):
    # Free-form JSON: {"output_weight_kg": 143.5, "width_cm": 90, "grams_per_m2": 153}
    measurements = serializers.JSONField(required=False, default=dict)
    notes = serializers.CharField(required=False, default="", allow_blank=True)


class ReturnInputSerializer(serializers.Serializer):
    to_stage = serializers.PrimaryKeyRelatedField(
        queryset=Stage.objects.filter(is_active=True),
        help_text="Stage to return the batch to",
    )
    reason = serializers.CharField(required=False, default="", allow_blank=True)


class FinishInputSerializer(serializers.Serializer):
    measurements = serializers.JSONField(required=False, default=dict)
    notes = serializers.CharField(required=False, default="", allow_blank=True)


class RejectInputSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, default="", allow_blank=True)
