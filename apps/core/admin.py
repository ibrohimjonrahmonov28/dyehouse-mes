from django.contrib import admin

from .models import Batch, BatchTransition, Qozon, QozonSession, Stage


@admin.register(Stage)
class StageAdmin(admin.ModelAdmin):
    list_display = ["order", "code", "name", "is_active"]
    list_display_links = ["code", "name"]
    list_editable = ["order", "is_active"]
    ordering = ["order", "name"]


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = [
        "code", "customer", "color_code", "fabric_type",
        "weight_kg", "status", "current_stage", "created_at",
    ]
    list_filter = ["status", "current_stage"]
    search_fields = ["code", "customer", "color_code"]
    readonly_fields = ["created_at", "created_by", "status", "current_stage"]
    list_select_related = ["current_stage", "created_by"]
    date_hierarchy = "created_at"

    def save_model(self, request, obj, form, change):  # type: ignore[override]
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Qozon)
class QozonAdmin(admin.ModelAdmin):
    list_display = ["name", "capacity_kg", "is_active"]
    list_editable = ["is_active"]
    ordering = ["capacity_kg", "name"]


@admin.register(QozonSession)
class QozonSessionAdmin(admin.ModelAdmin):
    list_display = ["batch", "qozon", "queue_since", "vat_since"]
    list_select_related = ["batch", "qozon"]
    readonly_fields = ["batch", "queue_since"]


@admin.register(BatchTransition)
class BatchTransitionAdmin(admin.ModelAdmin):
    """Read-only audit log — no add/delete permitted."""

    list_display = ["batch", "action", "from_stage", "to_stage", "actor", "timestamp"]
    list_filter = ["action"]
    search_fields = ["batch__code", "notes"]
    list_select_related = ["batch", "from_stage", "to_stage", "actor"]
    readonly_fields = [
        "batch", "action", "from_stage", "to_stage",
        "actor", "timestamp", "measurements", "notes",
    ]
    date_hierarchy = "timestamp"

    def has_add_permission(self, request) -> bool:  # type: ignore[override]
        return False

    def has_change_permission(self, request, obj=None) -> bool:  # type: ignore[override]
        return False

    def has_delete_permission(self, request, obj=None) -> bool:  # type: ignore[override]
        return False
