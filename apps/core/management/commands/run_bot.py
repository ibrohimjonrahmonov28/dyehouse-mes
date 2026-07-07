"""
python manage.py run_bot

Telegram botni polling rejimida ishga tushiradi.
Django fully set up bo'lgandan keyin bot ishga tushadi —
shuning uchun ORM to'g'ridan-to'g'ri bot handlerlarda ishlatsa bo'ladi.
"""

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Telegram botni ishga tushirish"

    def handle(self, *args, **options):
        token = getattr(settings, "TELEGRAM_BOT_TOKEN", "")
        if not token:
            self.stderr.write(self.style.ERROR(
                "TELEGRAM_BOT_TOKEN topilmadi. .env faylini tekshiring."
            ))
            return

        self.stdout.write(self.style.SUCCESS("Bot ishga tushmoqda..."))

        from apps.bot.main import run_polling
        run_polling(token)
