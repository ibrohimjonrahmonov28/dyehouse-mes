"""
Role-based permission classes.

Three roles, two permission levels needed by the API:
  IsAdminRole       — only admin can perform this action (e.g. create batch)
  IsOperatorOrAdmin — operators and admins can act (all transitions)
  (IsAuthenticated) — any logged-in user can view (read-only actions)

Design note: we check role, not is_staff/is_superuser.
Django's is_staff is for admin-site access; our role field drives API access.
"""

from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


class IsAdminRole(BasePermission):
    """Only users with role='admin' are allowed."""

    message = "Bu amal faqat admin uchun ruxsat etilgan."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_admin_role  # type: ignore[union-attr]
        )


class IsOperatorOrAdmin(BasePermission):
    """Operators and admins — everyone who can touch batches on the floor."""

    message = "Bu amal operator yoki admin uchun ruxsat etilgan."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in ("admin", "operator")  # type: ignore[union-attr]
        )
