from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


def _change_stage(stage_code):
    """Bo'lim o'zgartirish uchun action factory."""
    from apps.core.models import Stage

    def action(modeladmin, request, queryset):
        try:
            stage = Stage.objects.get(code=stage_code, is_active=True)
        except Stage.DoesNotExist:
            modeladmin.message_user(request, f"{stage_code} bo'limi topilmadi.", level="error")
            return
        count = queryset.update(stage=stage)
        modeladmin.message_user(request, f"{count} ta operator {stage.name} ga o'tkazildi.")

    action.short_description = f"Bo'limni {stage_code} ga o'zgartirish"
    action.__name__ = f"change_stage_{stage_code.lower()}"
    return action



@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = [
        "telegram_username", "full_name", "phone_number",
        "role", "stage", "is_approved", "is_active",
    ]
    list_filter = ["role", "stage", "is_approved", "is_active"]
    list_editable = ["role", "stage", "is_approved"]
    search_fields = ["telegram_username", "full_name", "phone_number"]
    fieldsets = BaseUserAdmin.fieldsets + (  # type: ignore[operator]
        ("Rol va bo'lim", {"fields": (
            "role", "stage", "is_approved",
            "telegram_id", "telegram_username", "full_name", "phone_number",
        )}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (  # type: ignore[operator]
        ("Rol va bo'lim", {"fields": ("role", "stage")}),
    )
    actions = ["approve_users", "unapprove_users"]

    def get_actions(self, request):
        actions = super().get_actions(request)
        from apps.core.models import Stage
        try:
            for stage in Stage.objects.filter(is_active=True).order_by("order", "name"):
                fn = _change_stage(stage.code)
                actions[fn.__name__] = (fn, fn.__name__, fn.short_description)
        except Exception:
            pass
        return actions

    @admin.action(description="✅ Tanlangan operatorlarni tasdiqlash")
    def approve_users(self, request, queryset):
        count = queryset.update(is_approved=True)
        self.message_user(request, f"{count} ta operator tasdiqlandi.")

    @admin.action(description="❌ Tanlangan operatorlarni bloklash")
    def unapprove_users(self, request, queryset):
        count = queryset.update(is_approved=False)
        self.message_user(request, f"{count} ta operator blok qilindi.")

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
