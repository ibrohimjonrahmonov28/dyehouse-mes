from django.contrib.auth import get_user_model
from django.db import models

User = get_user_model()


class Stage(models.Model):
    """
    Production stage (bo'lim): BOYASH, YUVISH, PECHAT, RAM, SANFOR, QC, UPAKOVKA.

    Stages are managed by admin — operators can't create/delete them.
    is_active=False hides a stage from send-to dropdowns without deleting history.
    """

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    order = models.PositiveSmallIntegerField(default=0, verbose_name="Tartib")
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Bo'lim"
        verbose_name_plural = "Bo'limlar"
        ordering = ["order", "name"]

    def __str__(self) -> str:
        return self.name


class Batch(models.Model):
    """
    A production batch (partiya) — the central tracked object.

    Lifecycle:
        PENDING → (send) → IN_TRANSIT → (accept) → IN_STAGE
                                                       ↓
                                             (complete_at_stage)
                                                       ↓
                                                   PENDING  ← can loop
                                                       ↓
                                             (mark_completed)
                                                       ↓
                                                   COMPLETED

    Any non-COMPLETED batch can be REJECTED at any time.
    Any IN_STAGE/IN_TRANSIT batch can be RETURNED to a different stage.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Kutmoqda"
        IN_TRANSIT = "in_transit", "Qabul kutilmoqda"
        IN_STAGE = "in_stage", "Bo'limda"
        COMPLETED = "completed", "Tugatilgan"
        REJECTED = "rejected", "Brak"

    class ZakazTuri(models.TextChoices):
        HA = "ha", "Ha"
        NAMUNA = "namuna", "Namuna"
        DOP = "dop", "Dop"

    code = models.CharField(max_length=30, unique=True)
    artikul = models.CharField(max_length=100, blank=True, verbose_name="Artikul")
    customer = models.CharField(max_length=200)
    color_code = models.CharField(max_length=20, blank=True)
    fabric_type = models.CharField(max_length=100, blank=True)
    weight_kg = models.DecimalField(max_digits=8, decimal_places=2)
    rasm = models.ImageField(
        upload_to="batches/rasmlari/%Y/%m/",
        null=True,
        blank=True,
        verbose_name="Partiya rasmi",
    )

    # --- Mato xususiyatlari ---
    en_sm = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Eni (sm)")
    gramaj = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Gramaj (g/m²)")
    rolik_soni = models.PositiveSmallIntegerField(default=1, verbose_name="Rolik soni")
    rang_tuni = models.CharField(max_length=10, blank=True, verbose_name="Rang tuni (TO'Q/AÇIQ)")

    # --- Ip xususiyatlari ---
    pus_fein = models.CharField(max_length=30, blank=True, verbose_name="Pus/Fein")
    lot = models.CharField(max_length=50, blank=True, verbose_name="Lot")
    ip_turu = models.CharField(max_length=100, blank=True, verbose_name="Ip turi")
    ip_takribi = models.CharField(max_length=100, blank=True, verbose_name="Ip takribi (%)")
    ip_uzunluk = models.CharField(max_length=30, blank=True, verbose_name="Ip uzunluk")

    zakaz_turi = models.CharField(
        max_length=10,
        choices=ZakazTuri.choices,
        default=ZakazTuri.HA,
        verbose_name="Zakaz turi",
    )

    # --- Jarayon ---
    jarayon = models.CharField(max_length=200, blank=True, verbose_name="Jarayon")
    diqqat = models.TextField(blank=True, verbose_name="Diqqat / Eslatma")

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    # Points to the stage where the batch currently is (or was last processed).
    # null when batch is freshly created and hasn't been sent anywhere yet.
    current_stage = models.ForeignKey(
        Stage,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="current_batches",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="created_batches",
    )

    class Meta:
        verbose_name = "Partiya"
        verbose_name_plural = "Partiyalar"
        indexes = [
            # Most common dashboard query: filter by status + stage
            models.Index(fields=["status", "current_stage"]),
            # Default list ordering
            models.Index(fields=["-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.code} ({self.customer})"


class Qozon(models.Model):
    """Boyash bo'limidagi qozon (vat)."""
    name = models.CharField(max_length=50, verbose_name="Nomi")
    capacity_kg = models.PositiveIntegerField(verbose_name="Sig'imi (kg)")
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Qozon"
        verbose_name_plural = "Qozonlar"
        ordering = ["-capacity_kg", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.capacity_kg} kg)"


class QozonSession(models.Model):
    """
    Partiyaning boyash qozonidagi holati.
    Partiya BOYASH bo'limiga qabul qilinganda yaratiladi.
    qozon=None → navbatda (qozon oldida)
    qozon=...  → qozonda ishlayapti (qozon ichida)
    """

    batch = models.OneToOneField(
        "Batch",
        on_delete=models.CASCADE,
        related_name="qozon_session",
    )
    qozon = models.ForeignKey(
        Qozon,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sessions",
    )
    queue_since = models.DateTimeField(auto_now_add=True, verbose_name="Navbatga kirgan vaqt")
    vat_since = models.DateTimeField(null=True, blank=True, verbose_name="Qozonga kirgan vaqt")

    class Meta:
        verbose_name = "Qozon sessiyasi"
        verbose_name_plural = "Qozon sessiyalari"

    def __str__(self) -> str:
        state = f"qozon: {self.qozon}" if self.qozon else "navbatda"
        return f"{self.batch.code} — {state}"

    @property
    def in_vat(self) -> bool:
        return self.qozon is not None

    def queue_duration_minutes(self) -> int:
        from django.utils import timezone
        start = self.queue_since
        end = self.vat_since or timezone.now()
        return int((end - start).total_seconds() // 60)

    def vat_duration_minutes(self) -> int:
        if not self.vat_since:
            return 0
        from django.utils import timezone
        return int((timezone.now() - self.vat_since).total_seconds() // 60)


class BatchTransition(models.Model):
    """
    Immutable audit log — one row per state change.

    Never update or delete rows. The full history of a batch is reconstructed
    by reading its transitions in chronological order.

    measurements: free-form JSON for stage output data.
    Example: {"output_weight_kg": 143.5, "width_cm": 90, "grams_per_m2": 153}
    """

    class Action(models.TextChoices):
        SEND = "send", "Jo'natildi"
        ACCEPT = "accept", "Qabul qilindi"
        COMPLETE = "complete", "Tugatildi"
        RETURN = "return", "Qaytarildi"
        REJECT = "reject", "Brak"

    batch = models.ForeignKey(
        Batch,
        on_delete=models.CASCADE,
        related_name="transitions",
    )
    action = models.CharField(max_length=15, choices=Action.choices)
    from_stage = models.ForeignKey(
        Stage,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",  # no reverse accessor needed — query via batch
    )
    to_stage = models.ForeignKey(
        Stage,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    # Stage output measurements recorded when completing work
    measurements = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "O'tish"
        verbose_name_plural = "O'tishlar"
        indexes = [
            models.Index(fields=["batch", "timestamp"]),
            models.Index(fields=["action", "-timestamp"]),
        ]
        ordering = ["-timestamp"]

    def __str__(self) -> str:
        return f"{self.batch.code} — {self.action} @ {self.timestamp:%Y-%m-%d %H:%M}"
