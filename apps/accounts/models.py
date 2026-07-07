from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """
    Custom user model with a role field.

    Extending AbstractUser (not AbstractBaseUser) keeps all the built-in
    Django auth machinery (admin, permissions, groups) working out of the box.

    The role field drives API-level permissions — see apps.api.permissions.

    Telegram integration fields:
      telegram_id       — Telegram user ID (unique). Null for admin-created users.
      telegram_username — @username (optional, Telegram allows no username).
      full_name         — Ism-familiya, bot ro'yxatda kiritiladi.
      phone_number      — Telegram orqali yuborilgan telefon raqam.
      is_approved       — Superadmin tomonidan tasdiqlangan. False = kutish holati.
    """

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin (Django panel)"
        SUPERADMIN = "superadmin", "Superadmin (Web)"
        OPERATOR = "operator", "Operator (Bot)"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.OPERATOR,
        db_index=True,
    )

    # Biriktirilgan bo'lim — faqat operator uchun.
    stage = models.ForeignKey(
        "core.Stage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_users",
        verbose_name="Biriktirilgan bo'lim",
    )

    # --- Telegram ---
    telegram_id = models.BigIntegerField(
        unique=True,
        null=True,
        blank=True,
        verbose_name="Telegram ID",
        db_index=True,
    )
    telegram_username = models.CharField(
        max_length=64,
        blank=True,
        verbose_name="Telegram username",
    )
    full_name = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Ism-familiya",
    )
    phone_number = models.CharField(
        max_length=20,
        blank=True,
        verbose_name="Telefon raqam",
    )
    is_approved = models.BooleanField(
        default=False,
        verbose_name="Tasdiqlangan",
        db_index=True,
    )

    class Meta:
        verbose_name = "Foydalanuvchi"
        verbose_name_plural = "Foydalanuvchilar"

    def __str__(self) -> str:
        name = self.full_name or self.get_full_name() or self.username
        return f"{name} ({self.role})"

    @property
    def is_admin_role(self) -> bool:
        return self.role == self.Role.ADMIN

    @property
    def is_superadmin_role(self) -> bool:
        return self.role == self.Role.SUPERADMIN

    @property
    def is_operator_role(self) -> bool:
        return self.role == self.Role.OPERATOR

    @property
    def can_manage_web(self) -> bool:
        """Web dashboardda ishlash huquqi — admin yoki superadmin."""
        return self.role in (self.Role.ADMIN, self.Role.SUPERADMIN)

    @property
    def is_pending(self) -> bool:
        """Telegram orqali ro'yxatdan o'tgan lekin hali tasdiqlanmagan."""
        return self.telegram_id is not None and not self.is_approved
