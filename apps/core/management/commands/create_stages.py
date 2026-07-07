"""
Management command: python manage.py create_stages

Creates the seven standard production stages on first deploy.
Idempotent — safe to run multiple times (uses get_or_create).
"""

from django.core.management.base import BaseCommand

from apps.core.models import Stage

STAGES = [
    ("OCHMA", "Ochma (qabul)"),
    ("BOYASH", "Boyash"),
    ("YUVISH", "Yuvish"),
    ("PECHAT", "Pechat"),
    ("RAM", "RAM (stenter)"),
    ("SANFOR", "Sanfor"),
    ("QC", "Sifat nazorati (QC)"),
    ("UPAKOVKA", "Qadoqlash"),
]


class Command(BaseCommand):
    help = "Create initial production stages (idempotent)"

    def handle(self, *args, **options) -> None:
        created_count = 0
        for code, name in STAGES:
            _, created = Stage.objects.get_or_create(
                code=code, defaults={"name": name, "is_active": True}
            )
            symbol = "+" if created else "·"
            self.stdout.write(f"  {symbol} {code:10} {name}")
            if created:
                created_count += 1

        if created_count:
            self.stdout.write(self.style.SUCCESS(f"\n{created_count} ta yangi bo'lim yaratildi."))
        else:
            self.stdout.write(self.style.WARNING("\nBarcha bo'limlar allaqachon mavjud."))
